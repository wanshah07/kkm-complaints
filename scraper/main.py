#!/usr/bin/env python3
"""
KKM Cosmetic Complaint System — Friday 23:30 MYT routine.

  scrape (Playwright) → dedupe against the sheet → NPRA review (rules + LLM) →
  screenshot → POST to the Apps Script webhook → run report in out/

Usage
  python main.py                       # full run
  python main.py --dry-run             # scrape + review, print payloads, no POST
  python main.py --brand "Eucerin" --platform Instagram
  python main.py --no-llm              # rules-only verdicts
  python main.py --review-only path.txt --brand X --platform Y --url Z   # review a pasted caption

Exit code is 0 when the run completed (even with per-target errors), 1 when nothing could run
(bad config, webhook unreachable, browser failure).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

try:  # .env next to this file is loaded when present (local / Windows runs); CI uses real env vars
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except ImportError:
    pass

import public_log
import reviewers
from evaluator import ReviewInput, review
from scraper import Scraper, canonical_url, date_allowed
from webfeeds import WEB_TYPE_LABEL, WebCollector, load_web_rows
from tiktok_links import TikTokLinks, link_meta, parse_links
from ig_hashtag import InstagramHashtag, clean_tags
from ad_keyword import ADVERTISER_TYPE, AdKeyword, clean_keywords
from uploader import AppsScriptClient, DriveUploader, attach_screenshot

def _myt():
    """
    Windows ships no IANA timezone database, so zoneinfo needs the `tzdata` package there.
    It is in requirements.txt; this fallback means a stale environment degrades to a fixed
    UTC+8 offset instead of killing the run. Malaysia has no daylight saving, so the offset
    is exact rather than an approximation.
    """
    try:
        return ZoneInfo("Asia/Kuala_Lumpur")
    except (ZoneInfoNotFoundError, KeyError):
        logging.getLogger("kkm.main").warning(
            "timezone database not available (pip install tzdata); using a fixed UTC+8 offset")
        return timezone(timedelta(hours=8), "MYT")


MYT = _myt()
HERE = os.path.dirname(os.path.abspath(__file__))

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("kkm.main")
public_log.install()      # this repository's run logs are public: see public_log.py


def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    if not cfg.get("brands"):
        raise SystemExit("config.yaml has no brands")
    if not cfg.get("platforms"):
        raise SystemExit("config.yaml has no platforms")
    return cfg


def build_record(post, verdict: dict, run_cfg: dict, drive: Optional[DriveUploader]) -> dict:
    now_my = datetime.now(MYT)
    vt = verdict.get("violation_type") or "Other"
    if verdict["verdict"] == "Risky":
        vt = f"Risky: {vt}"
    reason = verdict.get("violation_reason", "")
    claims = verdict.get("claims") or []
    failing = [c for c in claims if c.get("verdict") in ("Unacceptable", "Risky")]
    if failing:
        reason = (reason + "\n\n" if reason else "") + "Claims:\n" + "\n".join(
            f'- [{c.get("verdict")}] "{c.get("claim")}" — {c.get("reason")} ({c.get("reference")})' for c in failing[:8])
    remarks = f"reviewer={verdict.get('reviewer', '')}"
    if verdict.get("notes"):
        remarks += f"; {verdict['notes']}"
    if post.errors:
        remarks += "; scrape: " + "; ".join(post.errors)
    if getattr(post, "notes", None):
        remarks += "; note: " + "; ".join(post.notes)
    rec = {
        "date": (post.posted_at or now_my.strftime("%Y-%m-%d")),
        "brand": post.brand,
        "platform": post.platform,
        "post_url": post.url,
        "extracted_text": post.text,
        "violation_type": vt,
        "violation_reason": reason,
        "product_name": verdict.get("product_name", ""),
        "notification_number": "",
        "jenis_aduan": "Iklan Kosmetik",
        "complaint_description": verdict.get("complaint_description_bm", ""),
        "confidence": round(float(verdict.get("confidence", 0)), 2),
        "remarks": remarks,
        "source": "scraper",
    }
    fname = f"{post.brand}_{post.platform}_{now_my.strftime('%Y%m%d')}_{abs(hash(post.url)) % 10_000_000}.jpg".replace(" ", "_")
    attach_screenshot(rec, post.screenshot_path, run_cfg, drive, fname)
    return rec


_HANDLE_IN_URL = re.compile(r"(?:instagram\.com|threads\.net|facebook\.com)/@?([A-Za-z0-9_.\-]+)", re.I)


def sweep_order(brands: List[dict], known_urls, offset: int = 0,
                skip_unjudged: bool = False) -> Tuple[List[dict], int]:
    """
    Targets we have never judged a post from, first.

    The watchlist is longer than one run's budget, so a sweep is several runs. Until now every
    run walked the sheet from row 1, and the ledger only saved the *review* cost: the profile
    still had to be opened and its post grid read before we could tell the posts were already
    judged. Run 35370699150 reached 41 of 97 targets, run 35387245421 reached 45 - four
    targets of progress for 2h47m, because the first 2h20m went on re-walking what was done.

    The ledger already knows which handles we have judged a post from, so the handle is the
    cursor: rows with an unjudged handle go to the front, the rest keep their order behind
    them. Successive runs then drain the tail instead of restarting at the top, and no new
    state, sheet column or Apps Script change is needed.

    A target that yields nothing reviewable - private, wrong handle, every post out of the date
    window - never enters the ledger and so stays at the front. That is deliberate: it costs one
    profile open, and it is exactly the target we want to look at again in case it posts.
    """
    judged = set()
    for u in known_urls:
        m = _HANDLE_IN_URL.search(u or "")
        if m:
            judged.add(m.group(1).lower())

    def already_judged(b: dict) -> int:
        handles = [str(h).lstrip("@").lower()
                   for h in (b.get("handles") or {}).values() if h]
        # A row with no usable handle sorts as judged: plan() skips it anyway, and counting it
        # as fresh would overstate how much of the list is actually still to do.
        return 0 if any(h not in judged for h in handles) else 1

    # Stable, so the sheet's own order survives inside each group.
    ordered = sorted(brands, key=already_judged)
    fresh = sum(1 for b in brands if not already_judged(b))

    # ROTATE THE JUDGED TAIL, or the sweep stops converging (measured 23-24 Sep 2026).
    #
    # The unjudged-first cursor above drains only while unjudged rows still turn into judged
    # ones. A row that can never yield a reviewable post -- private account, wrong handle, no
    # content on that platform -- never enters the ledger, so it is unjudged for ever and sits
    # at the front of EVERY run. Ten such handles were doing exactly that: 20 of each run's
    # ~45 targets, 45% of the budget, on rows that cannot produce anything.
    #
    # While there was real work behind them that was only a tax. Once the unjudged count
    # flattened (27 -> 16 -> 13 -> 13) the ordering had nothing left to prioritise, so every
    # run walked the judged group from row 1 and died on the budget in the same place. Run 4
    # covered 25 handles of which 23 were run 3's, to reach 2 new ones, and 165 of 214 targets
    # had never been visited at all. Without this the tail is never reached, ever.
    #
    # The rotation is deterministic and needs no new state, no sheet column and no Apps Script
    # change (deploying one is manual and not ours to do): the caller passes an increasing
    # offset per run and successive runs start the judged group at different points. Unjudged
    # rows keep their priority, so a newly added handle is still picked up first.
    judged_from = fresh
    tail = ordered[judged_from:]
    if tail and offset:
        k = offset % len(tail)
        tail = tail[k:] + tail[:k]

    # DROP THE UNJUDGED GROUP ENTIRELY, when the caller asks for it (24 Sep 2026).
    #
    # The rotation above stops the dead rows BLOCKING the tail. It does not stop them costing
    # the tail. They are still walked first on every run, and they are the majority of it:
    # run 6 (35942154765) covered 20 handles, 13 of them these, to reach 7 judged ones. Two
    # thirds of a 160-minute budget on rows measured over five runs as unable to produce a
    # reviewable post - private to this account, a handle that is not the person's, or no
    # content inside the date window.
    #
    # This is deliberately NOT the default and deliberately NOT automatic. "Unjudged" is not
    # the same as "dead": a handle Wan adds to the Targets tab today is unjudged too, and it
    # is the one row we most want looked at. A rule that skipped rows after N barren runs
    # would need per-row state nobody can see and would quietly bury a new handle. So the
    # dispatcher decides, per run, and the discipline is: pass it while draining the judged
    # tail, drop it whenever handles have been added or a Targets row has been corrected.
    #
    # Offsets are unaffected. The flag removes a PREFIX, so every position in the judged tail
    # keeps the index it had - a run at offset 19 covers the same rows with or without it.
    #
    # The real fix is still Wan marking those rows Inactive in the Targets tab. This buys the
    # sweep its throughput back in the meantime; it does not decide anything on his behalf,
    # because the moment he stops passing the flag the rows are back.
    if skip_unjudged:
        return tail, fresh

    return ordered[:judged_from] + tail, fresh


def _run_label() -> str:
    """'#12 (id 37255…)' for the Links tab's Run column, from the Actions environment."""
    num, rid = os.environ.get("GITHUB_RUN_NUMBER", ""), os.environ.get("GITHUB_RUN_ID", "")
    return f"#{num}" if num else (rid or "local")


def _detach_screenshot(rec: dict, client, post, platform: str = "TikTok") -> None:
    """A held record has to fit in one sheet cell, so its screenshot is stored in Drive now and carried as a link."""
    b64 = rec.pop("screenshot_base64", "")
    mime = rec.pop("screenshot_mime", "image/jpeg")
    if not b64 or rec.get("screenshot_link"):
        return
    fname = f"{post.brand}_{platform}_{datetime.now(MYT).strftime('%Y%m%d')}_{abs(hash(post.url)) % 10_000_000}.jpg"
    link = client.upload_screenshot(b64, mime, fname.replace(" ", "_"))
    if link:
        rec["screenshot_link"] = link


def _park_for_check(client, post, verdict: dict, run_cfg: dict, drive, dry_run: bool) -> bool:
    """
    A post held back for a visual check used to live only in the run log (and, from then on, in nobody's
    attention). Wan, 11 Oct 2026: "for held post and to check by eye, do put different segment, so I can check
    and process further". It is parked in the Held tab with its whole record and screenshot, and the dashboard's
    To check segment offers Dismiss / File as cosmetic ad / Route to. Never fails a sweep. Returns False when the
    card could not be stored: the run log is public and names no post (26 Dec 2026), so the caller then keeps the
    post out of the reviewed ledger and the next run judges it again instead of losing it.
    """
    if client is None or dry_run:
        return True
    try:
        rec = build_record(post, verdict, run_cfg, drive)
        _detach_screenshot(rec, client, post, platform=post.platform)
        return bool((client.held_add([rec]) or {}).get("ok", True))
    except Exception as e:
        log.warning("could not park a held post for the To check segment: %s", e)
        return False


def link_outcomes(report: dict, link_map: Dict[str, str], links: List[str],
                  held: Optional[Dict[str, dict]] = None) -> List[dict]:
    """
    One Links-tab update per pasted link: what became of it. Read from the run's own report, matched on
    the post URL the link resolved to, so a short link and its canonical form are the same row.
    Status is 'done' when the run read the post and reached a verdict (or knew it already) and 'error'
    when it could not, because an error row is the one Wan can retry from the dashboard.
    """
    out: List[dict] = []
    run = _run_label()
    for link in links:
        u = link_map.get(link)
        status, result = "error", "not reached: the run stopped before this link"
        if u:
            pushed = [e for e in report.get("pushed", []) if e.get("url") == u]
            flagged = [e for e in report.get("flagged", []) if e.get("url") == u]
            failed = [e for e in report.get("reviewer_failed", []) if e.get("url") == u]
            skipped = [e for e in report.get("skipped", []) if e.get("url") == u]
            if held and u in held:
                e = [x for x in report.get("held", []) if x.get("url") == u][0]
                rec = held[u]
                what = e.get("product") or e.get("type") or ""
                status, result = "to decide", "%s (%s)%s: not filed. Add to the database, or dismiss." % (
                    e.get("verdict"), e.get("confidence"), (" - " + what) if what else "")
                blob = json.dumps(rec, ensure_ascii=False)
                if len(blob) > 45000:      # one sheet cell holds 50,000 characters; cut the longest text, never the JSON
                    rec = dict(rec, extracted_text=str(rec.get("extracted_text", ""))[:6000],
                               violation_reason=str(rec.get("violation_reason", ""))[:6000])
                    blob = json.dumps(rec, ensure_ascii=False)
                out.append({"link": link, "status": status, "run": run, "result": result[:300], "held": blob})
                continue
            if pushed:
                e = pushed[0]
                status, result = "done", "filed in Complaints: %s (%s)%s" % (
                    e.get("verdict"), e.get("confidence"), (", " + e["type"]) if e.get("type") else "")
            elif flagged:
                status, result = "done", "possible breach held back for a visual check, not filed"
            elif failed:
                status, result = "error", "the reviewer gave no verdict; press Retry"
            elif skipped:
                why = str(skipped[0].get("why") or "")
                low = why.lower()
                if "already in sheet" in low:
                    status, result = "done", "already reviewed earlier"
                elif low == "acceptable":
                    status, result = "done", "reviewed: acceptable, nothing to file"
                elif "outside" in low:
                    status, result = "done", why[:200]
                elif "below threshold" in low:
                    status, result = "done", "reviewed: " + why[:200]
                elif "unavailable" in low:
                    status, result = "error", "TikTok shows the video as unavailable (private, removed, or hidden from a logged-out viewer): not reviewed"
                elif any(w in low for w in ("login", "wall", "verif", "blocked", "session")):
                    status, result = "error", "TikTok login wall: the saved session may have expired"
                else:
                    status, result = "error", why[:200] or "not read"
            else:
                status, result = "error", "read, but no result recorded"
        out.append({"link": link, "status": status, "run": run, "result": result})
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="KKM cosmetic complaint scraper")
    ap.add_argument("--config", default=os.path.join(HERE, "config.yaml"))
    ap.add_argument("--out", default=os.path.join(HERE, "out"))
    # nargs="+": the workflow builds `eval python main.py $ARGS` and quotes --brand but not --platform,
    # so a platform with a space in it ('Watsons MY') arrived as two words and the run died on
    # "unrecognized arguments: MY" in 36 seconds (run 92, 5 Oct 2026). Words are joined back here.
    ap.add_argument("--brand", nargs="+", help="only this brand")
    ap.add_argument("--platform", nargs="+", help="only this platform")
    ap.add_argument("--dry-run", action="store_true", help="do not POST to the webhook")
    ap.add_argument("--no-llm", action="store_true", help="rules-only review")
    ap.add_argument("--only-type", choices=["brand", "person", "web"],
                    help="brand = the Targets rows whose Type is blank/Brand/own/Company; "
                         "person = doctors, KOLs, pharmacists and anyone else carrying the ads. "
                         "Lets a long watchlist be swept in batches that fit one run.")
    ap.add_argument("--compare", action="store_true",
                    help="put every post to both reviewers and print where they disagree; never pushes")
    ap.add_argument("--targets", choices=["auto", "sheet", "config"], default="auto",
                    help="where brands/handles come from: the sheet's Targets tab (needs webhook env), config.yaml, or auto (sheet if reachable)")
    ap.add_argument("--selftest", metavar="QUERY", nargs="?", const="",
                    help="check a deployed Apps Script from outside the browser: payload size, "
                         "field truncation and server-side search. Read-only, no browser, no writes.")
    ap.add_argument("--order", choices=["legacy", "oldest"], default="legacy",
                    help="oldest: visit the accounts never swept first, then the ones swept longest ago, read "
                         "from the TargetStatus tab the sweep itself writes. No offset to carry between runs, "
                         "and adding, pausing or removing a Targets row cannot shift the order. legacy: the "
                         "unjudged-first order rotated by --offset.")
    ap.add_argument("--max-open", type=int, default=None,
                    help="judge at most N unjudged posts per account in this run (the newest first); the rest "
                         "wait for the account's next visit. Overrides run.max_new_posts_per_visit; 0 = no cap.")
    ap.add_argument("--offset", type=int, default=0,
                    help="rotate the already-judged targets by N so successive runs cover "
                         "different slices of a watchlist longer than one run's budget")
    ap.add_argument("--skip-unjudged", action="store_true",
                    help="skip targets we have never judged a post from. They are walked first "
                         "on every run and are mostly rows that cannot produce one (private, "
                         "wrong handle, nothing in the date window). Do NOT pass this on a run "
                         "after handles have been added: a new handle is unjudged too")
    ap.add_argument("--hashtag", nargs="+", metavar="TAG",
                    help="review the posts Instagram lists under these hashtags (no #), from any account, instead of "
                         "walking Targets rows. Combine with --since (date window) and --focus (caption must mention "
                         "it); --max-open caps the posts opened per tag (default 40). Posts by an official account "
                         "whose handle contains --exclude-owner are never reviewed.")
    ap.add_argument("--malaysia", choices=["loose", "strict"], default="",
                    help="with --hashtag: keep only posts that look Malaysian. loose drops posts that show another "
                         "country (Indonesian words, Thai script, #skintificph, Rp prices) and keeps the unclear ones; "
                         "strict keeps only posts with a Malaysian signal (#...my, Malaysia, RM, Malaysian Malay). "
                         "Accounts already in the Targets tab are always kept. See scraper/malaysia.py.")
    ap.add_argument("--exclude-owner", nargs="+", metavar="WORD", default=[],
                    help="with --hashtag: skip posts whose account handle contains this word (the subject's own "
                         "official accounts, e.g. skintific)")
    ap.add_argument("--ad-keyword", nargs="+", metavar="WORD",
                    help="review the advertisements Meta's Ad Library lists for this keyword in Malaysia "
                         "(run.ad_library_country), from ANY advertiser, instead of walking Targets rows. No login. "
                         "--exclude-owner drops the subject's own official pages. Separate two phrases with a comma. "
                         "Wan, 4 Dec 2026: Skintific advertisements that are not from its official page.")
    ap.add_argument("--since", metavar="YYYY-MM-DD",
                    help="review only posts published on/after this date, for this run only (overrides "
                         "run.min_post_date in config.yaml; a post with no readable date is judged as before). "
                         "Wan, 24 Nov 2026: Skintific, this year only (--since 2026-01-01).")
    ap.add_argument("--focus", metavar="TEXT",
                    help="review only NEW posts whose caption/text contains TEXT (case-insensitive; e.g. 'skintific' "
                         "matches @skintific.my, #skintific and the plain word). Posts already in the sheet or the "
                         "reviewed ledger are skipped as always. A post that does not match is neither reviewed nor "
                         "ledgered, so a later normal run still judges it. Opening a post still costs time: this saves "
                         "the reviewer's calls, not the browser's.")
    ap.add_argument("--tiktok-links", action="store_true",
                    help="review the TikTok videos named in the TIKTOK_LINKS environment variable (one link per "
                         "line or space separated). A TikTok account's post list is not readable by a runner, "
                         "so the posts are named by link; each is read, reviewed and filed like any other.")
    ap.add_argument("--review-only", metavar="TEXTFILE", help="skip scraping; review this caption file")
    ap.add_argument("--url", default="manual://review", help="URL for --review-only")
    args = ap.parse_args(argv)
    if args.brand:
        args.brand = " ".join(args.brand)
    if args.platform:
        args.platform = " ".join(args.platform)

    started = datetime.now(MYT)
    cfg = load_config(args.config)
    run_cfg = cfg.setdefault("run", {})
    if args.max_open is not None:
        run_cfg["max_new_posts_per_visit"] = max(0, args.max_open)
    if args.since:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.since.strip()):
            ap.error("--since must be a date like 2026-01-01")
        run_cfg["min_post_date"] = args.since.strip()
    run_dir = os.path.join(args.out, started.strftime("%Y%m%d_%H%M%S"))
    os.makedirs(run_dir, exist_ok=True)
    report: Dict = {"started_myt": started.isoformat(), "targets": [], "pushed": [], "skipped": [],
                    "errors": [], "comparison": [], "flagged": [], "handle_checks": [],
                    "reviewer_failed": []}

    # --- selftest (no browser, read-only) ------------------------------------
    if args.selftest is not None:
        return selftest(args.selftest)

    # --- review-only mode (no browser, no webhook) ---------------------------
    if args.review_only:
        with open(args.review_only, "r", encoding="utf-8") as f:
            text = f.read()
        v = review(ReviewInput(brand=args.brand or "?", platform=args.platform or "?", url=args.url, text=text),
                   use_llm=not args.no_llm)
        print(json.dumps(v, ensure_ascii=False, indent=2))
        return 0

    if args.compare and not args.dry_run:
        # A comparison run is a measurement, not a sweep. Two reviewers disagreeing is the
        # expected outcome, and neither verdict has been adjudicated yet, so nothing it
        # produces may reach the sheet.
        log.info("--compare implies --dry-run; nothing will be pushed")
        args.dry_run = True

    # --- backend -----------------------------------------------------------------
    client: Optional[AppsScriptClient] = None
    known: set = set()
    if not args.dry_run:
        try:
            client = AppsScriptClient()
            ping = client.ping()
            log.info("webhook ok: %s", ping)
            known = {canonical_url(u) for u in client.known_urls()}
            log.info("%d known post URLs in the sheet", len(known))
            # Posts already judged and found compliant are not in the sheet, so without this
            # ledger every clean post is re-scraped and re-billed on every run, and a complaint
            # already actioned can come back around.
            seen = {canonical_url(u) for u in client.seen_urls()}
            new_to_us = len(seen - known)
            known |= seen
            log.info("%d previously reviewed post URLs in the ledger (%d of them not complaints)",
                     len(seen), new_to_us)
        except Exception as e:
            log.error("webhook unreachable: %s", e)
            _gh_error("Apps Script unreachable - nothing was scraped or filed", e)
            report["errors"].append(f"webhook: {e}")
            _write_report(run_dir, report)
            return 1
    if not args.no_llm and not args.compare:
        # The Admin panel's AI list; empty or unreadable = the keys saved in GitHub. A dry run reads it too.
        try:
            reviewers.load(client or AppsScriptClient())
            # The TikTok jobs end at 45 to 60 minutes, so they may wait less for a rate limit than a sweep.
            wait_min = float(run_cfg.get("review_wait_minutes", reviewers.WAIT_MINUTES))
            reviewers.set_wait(min(wait_min, 10) if args.tiktok_links else wait_min)
        except RuntimeError:                # no backend configured at all: a local dry run
            pass

    drive: Optional[DriveUploader] = None
    from scraper import env_str
    if env_str("SCREENSHOT_MODE", "apps_script").lower() == "drive_api":
        try:
            drive = DriveUploader()
        except Exception as e:
            log.warning("Drive uploader unavailable (%s); using payload upload", e)

    # --- targets: the sheet's Targets tab wins over config.yaml when reachable ---------
    brands = resolve_targets(cfg, args.targets, client, report)
    public_log.register_brands(brands)
    # Website rows (pharmacy chains, retailers, brand sites; Targets tab, 4 Oct 2026) carry no
    # Instagram/Facebook/Threads handle, only a Type. They must not enter the social sweep: with
    # no handle they sort as "judged", so 292 of them would join the rotated tail, change its
    # length and move every offset the chain has been advancing. Every row that is a person or a
    # brand page has at least one handle, so this removes nothing the sweep walked before.
    web_rows = [b for b in brands if not b.get("handles") and (b.get("type") or "").strip()]
    if web_rows:
        brands = [b for b in brands if b not in web_rows]
        log.info("%d website target row(s) set aside; the social sweep walks %d", len(web_rows), len(brands))
        report["web_rows_set_aside"] = len(web_rows)
    web_mode = args.only_type == "web"
    tt_mode = bool(args.tiktok_links)
    ht_mode = bool(args.hashtag)
    ad_mode = bool(args.ad_keyword) and not ht_mode
    link_mode = tt_mode or ht_mode or ad_mode     # posts are named by link / hashtag / keyword, not walked from Targets rows
    tt_links: List[str] = []
    # Links-tab runs HOLD what they find instead of filing it (Wan, 5 Oct 2026): an Unacceptable or Risky verdict
    # waits in the panel with an "Add to database" button, and only his click files it.
    tt_hold = tt_mode and os.environ.get("LINKS_REPORT") == "1" and not args.dry_run and client is not None
    held_records: Dict[str, dict] = {}
    ht_keep_owners = set()
    # A post found by hashtag or keyword belongs to whoever posted it. When that account is a row in the Targets tab the
    # reviewer is told the row's own Type (Doctor, Pharmacist, ...), so a doctor talking about the subject is judged as a
    # doctor, not as an unknown promoter (Wan, 4 Dec 2026: "target if any doctor talk about skintific").
    owner_types: Dict[str, str] = {}
    ad_page_rows: Dict[str, dict] = {}
    if ht_mode:
        # accounts Wan put in the Targets tab are kept whatever their caption looks like
        ht_keep_owners = {str(h).lower() for b in brands for plat, h in (b.get("handles") or {}).items()
                          if plat == "Instagram" and h}
        owner_types = {str(h).lower(): str(b.get("type") or "") for b in brands
                       for plat, h in (b.get("handles") or {}).items()
                       if plat == "Instagram" and h
                       and str(b.get("type") or "").strip().lower() not in ("", "brand", "own", "company")}
        brands = []
    if ad_mode:
        # every handle of every row: a partnership advertisement names the creator by their Instagram handle
        ad_page_rows = {str(h).strip().lstrip("@").lower(): {"name": b.get("name", ""), "type": str(b.get("type") or "")}
                        for b in brands for plat, h in (b.get("handles") or {}).items() if h}
        brands = []
    if tt_mode:
        tt_links, tt_bad = parse_links(public_log.unseal(os.environ.get("TIKTOK_LINKS", "")))
        for _h, _m in link_meta().items():
            public_log.register(_m["name"], _h)
        for text, why in tt_bad:
            log.warning("TikTok link ignored (%s): %s", why, text)
            report["errors"].append(f"TikTok link ignored ({why}): {text}")
        if not tt_links:
            log.error("--tiktok-links needs at least one TikTok video link in TIKTOK_LINKS")
            report["errors"].append("no usable TikTok link")
            _write_report(run_dir, report)
            return 1
        log.info("TikTok link review: %d link(s)", len(tt_links))
        if os.environ.get("LINKS_REPORT") == "1" and client is not None and not args.dry_run:
            client.links_update([{"link": l, "status": "running", "run": _run_label()} for l in tt_links])
        brands = []
    web_source = ""
    if web_mode:
        # Websites are a different collector: no browser, no handle, a product page is the "post".
        # Everything downstream (review, grounding, ledger, filing) is shared with the social sweep.
        try:
            web_list, web_source = load_web_rows(web_rows)
        except Exception as e:
            log.error("website targets unavailable: %s", e)
            report["errors"].append(f"website targets: {e}")
            _write_report(run_dir, report)
            return 1
        # Rows the collector will never scan (the retailer parent rows, Shopee) leave the list HERE, before
        # the rotation, so an offset counts only rows that can be reached and the chain's arithmetic
        # (offset + targets reached) holds. They are reported once, not once per run per row.
        public_log.register_brands(web_list)
        _wc = WebCollector(run_cfg)
        _skipped = [(r, _wc.classify(r)[0]) for r in web_list]
        report.setdefault("web_rows_skipped", [{"brand": r["name"], "channel": r["type"], "why": k[5:]}
                                                for r, k in _skipped if k.startswith("skip:")])
        web_list = [r for r, k in _skipped if not k.startswith("skip:")]
        if args.brand:
            web_list = [r for r in web_list if r["name"].lower() == args.brand.lower()]
        if args.platform:
            web_list = [r for r in web_list if r["type"].lower() == args.platform.lower()]
        if web_list and args.offset:
            k = args.offset % len(web_list)
            web_list = web_list[k:] + web_list[:k]
        brands = web_list
        log.info("--only-type web: %d website row(s) from %s%s (%d parent/Shopee row(s) left out)", len(brands),
                 web_source, (", rotated by %d" % args.offset) if args.offset else "",
                 len(report["web_rows_skipped"]))
        report["only_type"] = "web"
        report["offset"] = args.offset
        if not brands:
            log.warning("no website rows to scan; nothing to do")
    elif args.only_type:
        # The same split the reviewer makes: a brand's own page, or a person carrying the ad.
        def _is_brand(t: str) -> bool:
            return (t or "").strip().lower() in ("", "brand", "own", "company")
        want_brand = args.only_type == "brand"
        before = len(brands)
        brands = [b for b in brands if _is_brand(b.get("type", "")) == want_brand]
        log.info("--only-type %s: %d of %d target row(s) kept", args.only_type, len(brands), before)
        report["only_type"] = args.only_type
        if not brands:
            log.warning("no target rows match --only-type %s; nothing to do", args.only_type)

    # --- scrape -----------------------------------------------------------------------
    # Streamed, one target at a time, and each is reviewed and filed before the next is
    # scraped. The alternative cost a three-hour run: everything was scraped first, the job
    # timeout cut in with one target left, and not a single post had been reviewed or filed.
    oldest_order = False
    if args.order == "oldest" and not web_mode and not link_mode:
        try:
            status = (client or AppsScriptClient())._post({"action": "targets_admin"}, retries=2).get("status") or {}
            brands, never, total_pairs = order_oldest(brands, set(cfg.get("platforms", {})), status)
            oldest_order = True
            log.info("sweep order: oldest first; %d of %d account(s) have never been swept and go first",
                     never, total_pairs)
            report["order"] = "oldest"
            report["never_swept"] = never
        except Exception as e:
            # A backend deployed before Targets.gs, or one that is not answering: the old order still works.
            log.warning("--order oldest needs the account status (%s); using the legacy order", str(e)[:120])
    if known and not web_mode and not link_mode and not oldest_order:
        total_rows = len(brands)
        brands_before = brands
        brands, fresh = sweep_order(brands, known, offset=args.offset,
                                    skip_unjudged=args.skip_unjudged)
        if args.skip_unjudged and not brands:
            # Every row unjudged means the ledger does not cover this watchlist at all, and
            # skipping would make the run a silent no-op: three hours booked, nothing walked,
            # exit 0. Fall back rather than return zero quietly.
            brands, fresh = sweep_order(brands_before, known, offset=args.offset)
            log.warning("--skip-unjudged would have left NOTHING to walk (all %d target rows are "
                        "unjudged); ignoring it and walking the full list", total_rows)
        elif args.skip_unjudged:
            log.info("sweep order: %d of %d target(s) have no judged post yet and are SKIPPED "
                     "(--skip-unjudged); %d judged target(s) remain%s",
                     fresh, total_rows, len(brands),
                     (", rotated by %d" % args.offset) if args.offset else "")
        else:
            log.info("sweep order: %d of %d target(s) have no judged post yet and go first%s",
                     fresh, total_rows,
                     (", judged tail rotated by %d" % args.offset) if args.offset else "")
        report["never_judged"] = fresh
        report["offset"] = args.offset
        report["skip_unjudged"] = bool(args.skip_unjudged)

    if tt_mode:
        scraper = TikTokLinks(cfg, os.path.join(run_dir, "screenshots"), tt_links)
        scraper.known_urls = known
        planned = scraper.plan(brands)
    elif ht_mode:
        tags = clean_tags(args.hashtag)
        if not tags:
            log.error("--hashtag needs at least one hashtag, e.g. --hashtag skintificmy")
            report["errors"].append("no usable hashtag")
            _write_report(run_dir, report)
            return 1
        cap = run_cfg.get("max_new_posts_per_visit") or 40
        scraper = InstagramHashtag(cfg, os.path.join(run_dir, "screenshots"), tags,
                                   exclude_words=[w.lower() for w in (args.exclude_owner or [])], max_posts=cap,
                                   malaysia=args.malaysia, keep_owners=ht_keep_owners)
        scraper.known_urls = known
        planned = scraper.plan(brands)
        log.info("hashtag review: %s (at most %d new post(s) opened per tag)", ", ".join("#" + t for t in tags), cap)
    elif ad_mode:
        words = clean_keywords(args.ad_keyword)
        if not words:
            log.error("--ad-keyword needs at least one word, e.g. --ad-keyword skintific")
            report["errors"].append("no usable ad keyword")
            _write_report(run_dir, report)
            return 1
        cap = run_cfg.get("max_new_posts_per_visit") or int(run_cfg.get("max_ads_per_page", 60) or 60)
        scraper = AdKeyword(cfg, os.path.join(run_dir, "screenshots"), words,
                            exclude_words=[w.lower() for w in (args.exclude_owner or [])], max_ads=cap,
                            page_rows=ad_page_rows, malaysia=args.malaysia or "loose")
        scraper.known_urls = known
        planned = scraper.plan(brands)
        report["ad_keywords"] = words
        log.info("Ad Library keyword review: %s in %s (at most %d new advertisement(s) per keyword)",
                 ", ".join(repr(w) for w in words), str(run_cfg.get("ad_library_country", "MY")).upper(), cap)
    elif web_mode:
        scraper = _wc
        scraper.known_urls = known
        planned = scraper.plan(brands)
    else:
        scraper = Scraper(cfg, os.path.join(run_dir, "screenshots"))
        scraper.known_urls = known
        planned = scraper.plan(brands, platform_filter=args.platform, brand_filter=args.brand)
    budget_min = float(run_cfg.get("max_run_minutes") or 0)
    deadline = (time.time() + budget_min * 60) if budget_min > 0 else None
    if deadline:
        log.info("%d target(s) planned; budget %.0f min, so the run stops starting new targets at %s MYT",
                 len(planned), budget_min,
                 datetime.fromtimestamp(deadline, MYT).strftime("%H:%M"))
    _stop = (lambda: deadline is not None and time.time() >= deadline)
    if link_mode:
        results = scraper.iter_run(None, should_stop=_stop)
    elif web_mode:
        results = scraper.iter_run(brands, should_stop=_stop)
    else:
        results = scraper.iter_run(brands, platform_filter=args.platform, brand_filter=args.brand,
                                   should_stop=_stop)
    reached: set = set()

    hints = {b["name"]: b.get("product_hints", []) for b in brands}
    types = {b["name"]: (WEB_TYPE_LABEL if web_mode else b.get("type", "")) for b in brands}
    if link_mode:
        class _AllKOL(dict):
            # A linked video is somebody's post, not a brand's own page: the person-promoting test applies
            # (endorsement, partnership, product shown). The account is only known once the page is read.
            # The automatic discovery (tools/tiktok_discover.py) names the Targets row behind each link, so a
            # brand's own TikTok page is judged as the brand's page, with the row's product hints. A pasted
            # link carries no such row and is judged as before.
            def get(self, k, d=None):
                if k in _tt_rows:
                    return _tt_rows[k]["type"]
                if ad_mode:
                    # the advertiser's own Targets row type when it has one, else "an advertiser that is not the brand"
                    return getattr(scraper, "advertiser_types", {}).get(k) or ADVERTISER_TYPE
                # a hashtag post by an account in the Targets tab keeps that row's Type (a doctor is judged as a doctor)
                return owner_types.get(str(k).lower()) or "KOL"
        _tt_rows = {m["name"]: m for m in link_meta().values()}
        types = _AllKOL()
        hints = {name: m["hints"] for name, m in _tt_rows.items()}
    spend = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0, "usd": 0.0, "models": {}}
    lookback = int(run_cfg.get("lookback_days", 0) or 0)
    min_date = str(run_cfg.get("min_post_date", "") or "")
    date_rule = f"on/after {min_date}" if min_date else (f"within {lookback} days" if lookback else "any date")
    push_risky = bool(run_cfg.get("push_risky", False))
    min_conf = float(run_cfg.get("min_confidence", 0.6))
    flush_every = int(run_cfg.get("flush_every_reviews", 10) or 0)
    records: List[dict] = []      # this target's findings, filed before the next target starts
    reviewed: List[dict] = []     # this target's judged posts, for the ledger
    all_records: List[dict] = []  # the whole run, for the dry-run preview and the final count

    def _file_target() -> None:
        """
        Push what this target produced, then record what it judged. In that order: a post must
        not be marked reviewed until any complaint it produced has reached the sheet, or a
        failed insert would bury the finding and the ledger would skip it forever after.
        """
        if args.dry_run or client is None:
            records.clear()
            reviewed.clear()
            return
        failed_urls: set = set()
        if records:
            try:
                totals = client.insert(records)
                agg = report.setdefault("insert", {"inserted": 0, "duplicates": [], "errors": [], "ids": []})
                agg["inserted"] += totals.get("inserted", 0)
                for k in ("duplicates", "errors", "ids"):
                    agg[k] += totals.get(k, [])
                log.info("filed: inserted=%d duplicates=%d errors=%d",
                         totals.get("inserted", 0), len(totals.get("duplicates", [])),
                         len(totals.get("errors", [])))
                # Per-batch tracking (uploader.insert) tells us exactly which records made it to
                # the sheet (inserted or already a known duplicate) and which didn't (request
                # failure or a per-record rejection from the Apps Script side). Only the latter
                # are lost and belong in the replay file / must stay unseen.
                failed_records = totals.get("failed_records", [])
                failed_urls = {r.get("post_url") for r in failed_records if r.get("post_url")}
                if failed_records:
                    report["errors"].append(f"insert: {len(failed_records)} of {len(records)} record(s) not filed")
                    failed = os.path.join(run_dir, "payload_failed.json")
                    existing = []
                    if os.path.exists(failed):
                        try:
                            with open(failed, encoding="utf-8") as f:
                                existing = json.load(f)
                        except Exception:
                            existing = []
                    with open(failed, "w", encoding="utf-8") as f:
                        json.dump(existing + failed_records, f, ensure_ascii=False)
            except Exception as e:
                log.error("insert failed: %s", e)
                report["errors"].append(f"insert: {e}")
                failed_urls = {r.get("post_url") for r in records if r.get("post_url")}
                # keep the payload on disk so it can be replayed by hand
                failed = os.path.join(run_dir, "payload_failed.json")
                existing = []
                if os.path.exists(failed):
                    try:
                        with open(failed, encoding="utf-8") as f:
                            existing = json.load(f)
                    except Exception:
                        existing = []
                with open(failed, "w", encoding="utf-8") as f:
                    json.dump(existing + records, f, ensure_ascii=False)
        if reviewed:
            # A post whose finding failed to reach the sheet must not be marked seen - that
            # would bury it forever. Everything else (no finding to file, or filed fine) is safe.
            to_mark = [r for r in reviewed if r.get("url") not in failed_urls] if failed_urls else reviewed
            if to_mark:
                report["marked_seen"] = report.get("marked_seen", 0) + client.mark_seen(to_mark)
        records.clear()
        reviewed.clear()

    # Review the next few posts of a target at the same time (run.review_concurrency, default 1 = off). On a
    # gateway that needs 3-5 minutes a call (rootsys.cloud, 8 Oct 2026) one call at a time judged about 7
    # posts an hour. The calls are independent; only the ORDER of the loop below matters, so results are
    # collected in post order and everything after the review (spend, ledger, filing, flush) is unchanged.
    review_workers = max(1, int(run_cfg.get("review_concurrency", 1) or 1))
    review_pool = ThreadPoolExecutor(max_workers=review_workers) if review_workers > 1 and not args.compare else None
    review_futs: Dict[str, object] = {}

    def _review_input(post) -> ReviewInput:
        return ReviewInput(brand=post.brand, platform=post.platform, url=post.url, text=post.text,
                           screenshot_path=post.screenshot_path, picture_missing=post.picture_missing, product_hints=hints.get(post.brand),
                           target_type=types.get(post.brand, ""))

    focus_term = (args.focus or "").strip().lower()
    focus_skipped = 0
    if focus_term:
        log.info("--focus %r: only new posts whose text contains it are reviewed", focus_term)
        report["focus"] = focus_term

    def _will_review(post) -> bool:
        """The same filters the loop applies before it asks the reviewer, so a prefetched call is one the
        loop would have made anyway."""
        if getattr(post, "not_owned", False) or getattr(post, "blocked", False):
            return False
        if not _is_web_link(post.url):
            return False
        if canonical_url(post.url) in known:
            return False
        if not getattr(post, "always_current", False) and not date_allowed(post.posted_at, lookback, min_date):
            return False
        if focus_term and focus_term not in (post.text or "").lower():
            return False
        return bool(post.text or post.screenshot_path)

    def _prefetch(posts, i: int) -> None:
        """Keep up to review_workers reviews in flight, starting at posts[i], in post order."""
        if review_pool is None:
            return
        for post in posts[i:]:
            if len(review_futs) >= review_workers:   # submitted and not yet consumed, so a kill loses at most this many
                return
            if post.url in review_futs or not _will_review(post):
                continue
            review_futs[post.url] = review_pool.submit(review, _review_input(post), use_llm=not args.no_llm)

    try:
        for tr in results:
            # A target cut short by the run budget is NOT reached: it stays on the not-reached list so
            # the next run finishes it. Its reviewed posts are filed and ledgered as usual.
            if not getattr(tr, "truncated", False):
                reached.add((tr.brand, tr.platform))
            report["targets"].append({"brand": tr.brand, "platform": tr.platform, "profile": tr.profile_url,
                                      "posts": len(tr.posts), "error": tr.error,
                                      "truncated": bool(getattr(tr, "truncated", False)),
                                      "capped": bool(getattr(tr, "capped", False)),
                                      "public": bool(getattr(tr, "public_view", False)),
                                      "reader": getattr(tr, "reader", "") or "",
                                      "opened": sum(1 for x in tr.posts if not getattr(x, "known", False)
                                                    and not getattr(x, "not_owned", False))})
            if web_mode and tr.error and not tr.error.startswith("skipped:"):
                # A wall or a dead feed is a gap in the sweep, not a pass. Later rows on a walled
                # host are skipped quietly (their error starts "skipped:"), so it is named once.
                report["errors"].append(f"{tr.brand}/{tr.platform}: {tr.error}")
            # A handle the sheet has wrong costs the whole target, silently, every run. Collect it
            # so the summary names it instead of leaving it to be found in a log.
            if tr.renamed_to:
                report["handle_checks"].append(
                    {"brand": tr.brand, "platform": tr.platform, "kind": "renamed",
                     "suggest": tr.renamed_to,
                     "note": f"profile redirects to @{tr.renamed_to}; reviewed as @{tr.renamed_to}"})
            elif tr.drift_note:
                report["handle_checks"].append(
                    {"brand": tr.brand, "platform": tr.platform, "kind": "drift",
                     "suggest": None, "note": tr.drift_note})
            for _pi, post in enumerate(tr.posts):
                # File and ledger what this target has judged so far, every few reviews. A pair is 60
                # posts and a slow reviewer can need hours for it; run 119 (8 Oct 2026) was cancelled at
                # the 180-minute job limit mid-pair with 13 posts judged and none filed or ledgered, so
                # the next run would have paid for all of them again. The insert still goes first.
                if flush_every and not tt_hold and len(reviewed) >= flush_every:
                    _file_target()
                _prefetch(tr.posts, _pi)
                cu = canonical_url(post.url)
                if not _is_web_link(post.url):
                    # A feed can hand back anything as a product "link" (urljoin passes javascript: and data:
                    # through untouched). It becomes a clickable link in the dashboard, so it stops here.
                    report["skipped"].append({"url": str(post.url)[:120], "why": "not an http(s) link - not reviewed"})
                    report["errors"].append(f"{post.brand}/{post.platform}: not an http(s) link: {str(post.url)[:80]}")
                    continue
                if getattr(post, "not_owned", False):
                    report["skipped"].append({"url": post.url, "why": (post.errors[-1] if post.errors else "different account")})
                    continue
                if getattr(post, "blocked", False):
                    # A login wall is not a clean post. Sending the gate for review buys a confident
                    # "Acceptable" on something that was never read, so the post stays unreviewed and
                    # is counted as an error: a platform we cannot see is a gap in the sweep, not a pass.
                    why = post.errors[-1] if post.errors else "login wall - not reviewed"
                    report["skipped"].append({"url": post.url, "why": why})
                    report["errors"].append(f"{post.brand}/{post.platform}: {why}  {post.url}")
                    continue
                if cu in known:
                    report["skipped"].append({"url": post.url, "why": "already in sheet"})
                    continue
                # An advertisement that is running today is current whenever it started (Facebook, via the Ad Library).
                if not getattr(post, "always_current", False) and not date_allowed(post.posted_at, lookback, min_date):
                    report["skipped"].append({"url": post.url, "why": f"posted {post.posted_at}, outside {date_rule}"})
                    continue
                if not post.text and not post.screenshot_path:
                    report["skipped"].append({"url": post.url, "why": "nothing extracted"})
                    continue
                if focus_term and focus_term not in (post.text or "").lower():
                    # Not reviewed, not filed, not ledgered: a normal run must still be free to judge it.
                    report["skipped"].append({"url": post.url, "why": f"not about '{focus_term}'"})
                    focus_skipped += 1
                    continue
                ri = ReviewInput(brand=post.brand, platform=post.platform, url=post.url, text=post.text,
                                 screenshot_path=post.screenshot_path, picture_missing=post.picture_missing, product_hints=hints.get(post.brand),
                                 target_type=types.get(post.brand, ""))

                def _spend(verdict: dict) -> None:
                    # Count every call as soon as it returns: later branches can skip the post, and a
                    # call that was paid for must still appear in the spend total.
                    u = verdict.get("usage")
                    if not u:
                        return
                    spend["calls"] += 1
                    for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
                        spend[k] += u.get(k, 0) or 0
                    spend["usd"] += u.get("usd", 0.0) or 0.0
                    spend["models"][u.get("model", "?")] = spend["models"].get(u.get("model", "?"), 0) + 1

                if args.compare:
                    # The same post, the same screenshot, two reviewers. Agreement on a handful of
                    # compliant posts proves very little; the disagreements are the whole point, and
                    # they are Wan's to adjudicate. Nothing is pushed from a comparison run.
                    a = review(ri, use_llm=not args.no_llm, provider="anthropic")
                    b = review(ri, use_llm=not args.no_llm, provider="openai")
                    _spend(a)
                    _spend(b)
                    report["comparison"].append({
                        "url": post.url, "brand": post.brand, "platform": post.platform,
                        "a": {"reviewer": a.get("reviewer"), "verdict": a.get("verdict") or "no verdict",
                              "confidence": a.get("confidence"), "type": a.get("violation_type"),
                              "reason": (a.get("violation_reason") or "")[:400]},
                        "b": {"reviewer": b.get("reviewer"), "verdict": b.get("verdict") or "no verdict",
                              "confidence": b.get("confidence"), "type": b.get("violation_type"),
                              "reason": (b.get("violation_reason") or "")[:400]},
                        # A reviewer that produced nothing has not agreed with anyone.
                        "agree": bool(a.get("verdict")) and a.get("verdict") == b.get("verdict"),
                    })
                    continue

                fut = review_futs.pop(post.url, None)
                v = fut.result() if fut is not None else review(ri, use_llm=not args.no_llm)
                _spend(v)
                if v.get("llm_failed"):
                    # A reviewer was configured and gave no answer, so the rulebook verdict is not a
                    # review. Runs 60 and 62 (30 Sep 2026) filed 16 rules-only Risky rows and wrote 55
                    # such posts to the ledger as judged, which is how a dead reviewer looks like a
                    # clean sweep. Leave the post out of the ledger and the sheet, and out of `known`,
                    # so the next run reviews it again; the summary says how many.
                    report["reviewer_failed"].append({"url": post.url, "brand": post.brand,
                                                      "platform": post.platform,
                                                      "why": str(v.get("notes") or "")[:200]})
                    continue
                if not v.get("verdict"):
                    # The rules fallback always produces one, so reaching here means even that failed.
                    # An unreviewed post is an error to surface, never a quiet skip.
                    why = f"reviewer returned no verdict: {v.get('notes') or 'unknown'}"
                    report["skipped"].append({"url": post.url, "why": why})
                    report["errors"].append(f"{post.brand}/{post.platform}: {why}  {post.url}")
                    continue

                # The platform often hides the timestamp from anonymous visitors; when the reviewer can read
                # it off the screenshot, use it for the Date column and the lookback filter.
                if not post.posted_at and v.get("post_date") and not getattr(post, "always_current", False):
                    post.posted_at = v["post_date"]
                    if not date_allowed(post.posted_at, lookback, min_date):
                        report["skipped"].append({"url": post.url, "why": f"posted {post.posted_at} per screenshot, outside {date_rule}",
                                                  "verdict": v["verdict"], "confidence": v.get("confidence"),
                                                  "type": v.get("violation_type"), "reviewer": v.get("reviewer")})
                        known.add(cu)
                        continue
                entry = {"url": post.url, "verdict": v["verdict"], "confidence": v.get("confidence"),
                         "type": v.get("violation_type"), "reviewer": v.get("reviewer"),
                         "product": v.get("product_name", ""), "reason": (v.get("violation_reason") or "")[:600]}
                reviewed.append({"url": post.url, "brand": post.brand, "platform": post.platform,
                                 "verdict": v["verdict"], "confidence": v.get("confidence"),
                                 "reviewer": v.get("reviewer", "")})
                if tt_hold and v["verdict"] in ("Unacceptable", "Risky"):
                    rec = build_record(post, v, run_cfg, drive)
                    _detach_screenshot(rec, client, post)
                    held_records[post.url] = rec
                    entry["why"] = "held for the decision in the Links panel"
                    report.setdefault("held", []).append(entry)
                    log.info("1 post held for the decision in the Links panel, not filed")
                    known.add(cu)
                    continue
                would_push = ((v["verdict"] == "Unacceptable" and v.get("confidence", 0) >= min_conf)
                              or (v["verdict"] == "Risky" and push_risky))
                if would_push and v.get("needs_visual_verification"):
                    # The reviewer's own reasoning cited wording that is not in the caption it was
                    # given. That is the shape of the sunburn/burn hallucination on run 35249509012:
                    # a confident, specific, unsupported verdict. It does not reach the sheet on the
                    # strength of that reasoning alone - it waits for eyes on the screenshot.
                    entry["why"] = "needs visual verification before filing - see GUIDE.md"
                    report["flagged"].append(entry)
                    log.warning("1 post held back pending visual check, not pushed")
                    if not _park_for_check(client, post, v, run_cfg, drive, args.dry_run):
                        reviewed.pop()      # no card was stored: leave it unjudged so the next run finds it again
                        report["errors"].append("a held post could not be stored in the Held tab; it is judged again next run")
                elif would_push:
                    rec = build_record(post, v, run_cfg, drive)
                    records.append(rec)
                    all_records.append(rec)
                    report["pushed"].append(entry)
                else:
                    entry["why"] = "acceptable" if v["verdict"] == "Acceptable" else f"{v['verdict']} below threshold / not pushed"
                    report["skipped"].append(entry)
                known.add(cu)

            _file_target()
    except Exception as e:
        # Whatever has already been filed stays filed; say what stopped the sweep and finish
        # the report rather than losing the targets that did complete.
        log.exception("sweep stopped early")
        report["errors"].append(f"sweep stopped early: {e}")
        _file_target()

    if review_pool is not None:
        review_pool.shutdown(wait=False, cancel_futures=True)

    if web_mode:
        report["web"] = {"source": web_source, "rows": len(brands), "walled_hosts": dict(scraper.walled),
                         "rows_skipped": len(report.get("web_rows_skipped", []))}
        if scraper.walled:
            log.warning("walled website host(s): %s", len(scraper.walled) if public_log.is_public()
                        else "; ".join(f"{h} ({w})" for h, w in scraper.walled.items()))
    missed = [] if link_mode else [{"brand": b, "platform": p} for b, p, _ in planned if (b, p) not in reached]
    if missed:
        report["not_reached"] = missed
        log.warning("%d of %d target(s) not reached this run; the next run picks them up",
                    len(missed), len(planned))

    if tt_mode and os.environ.get("LINKS_REPORT") == "1" and client is not None and not args.dry_run:
        try:
            client.links_update(link_outcomes(report, getattr(scraper, "link_map", {}), tt_links, held_records))
        except Exception as e:
            log.warning("could not build the Links outcomes: %s", e)

    spend["usd"] = round(spend["usd"], 4)
    rate = float(run_cfg.get("usd_to_myr") or 0)
    if rate > 0:
        spend["myr"] = round(spend["usd"] * rate, 2)
        spend["myr_rate_used"] = rate
    report["spend"] = spend
    log.info("%d non-compliant post(s) found, %d skipped", len(all_records), len(report["skipped"]))

    # A live run filed each target as it finished; nothing is held back to the end any more.
    # A dry run files nothing, so its payload is written out here instead.
    if all_records and (args.dry_run or client is None):
        preview = [{k: (v if k != "screenshot_base64" else f"<{len(v)} b64 chars>") for k, v in r.items()}
                   for r in all_records]
        with open(os.path.join(run_dir, "payload_preview.json"), "w", encoding="utf-8") as f:
            json.dump(preview, f, ensure_ascii=False, indent=2)
        log.info("dry run: payload written to %s", os.path.join(run_dir, "payload_preview.json"))
    elif report.get("marked_seen"):
        log.info("ledger: %d reviewed post(s) recorded as seen across %d target(s)",
                 report["marked_seen"], len(report["targets"]))

    for plat, why in (getattr(scraper, "session_lost", None) or {}).items():
        report["errors"].append(f"session: {plat}: {why}")
    # Read with no login: not a failure, but the run must say that only the newest posts were covered.
    report["public_mode"] = dict(getattr(scraper, "public_mode", None) or {})
    for plat, why in report["public_mode"].items():
        print(f"::warning title={plat} was read with no login::{why}. Only each account's newest posts were read "
              f"(public embed). Record the session again to reach older posts (GUIDE section 4).", flush=True)
    reviewers.report(client)
    if client is not None and not args.dry_run and not link_mode and not web_mode:
        _record_sweep_status(client, report, brands)
    report["finished_myt"] = datetime.now(MYT).isoformat()
    report["duration_s"] = round(time.time() - started.timestamp(), 1)
    _write_report(run_dir, report)
    _print_summary(report)
    # Findings that never reached the sheet must not end in a green run. The Apps Script can start
    # answering with a Google 404 page mid-run (a stale or replaced deployment); each failed batch is
    # kept in payload_failed.json and its posts stay out of the ledger, so the next run retries them.
    # A platform whose recorded session was signed out was not swept, and must not end in a green run either.
    session_lost = dict(getattr(scraper, "session_lost", None) or {})
    not_filed = [e for e in report["errors"] if str(e).startswith("insert")]
    if not_filed:
        _gh_error("Complaints not filed to the sheet",
                  f"{len(not_filed)} filing failure(s), first: {not_filed[0]}. Nothing is lost: these posts were "
                  f"not marked as reviewed, so the next run judges and files them again. Check the Apps Script "
                  f"deployment (Deploy > Manage deployments) and run again.")
        return 1
    if session_lost:
        for plat, why in session_lost.items():
            _gh_error(f"{plat} session signed out - {plat} was not swept", why)
        return 1
    return 0


def _is_web_link(u) -> bool:
    return bool(re.match(r"^https?://[^\s/]+", str(u or "").strip(), re.I))


def order_oldest(brands: List[dict], platforms: set, status: dict) -> Tuple[List[dict], int, int]:
    """
    (one-account rows in visiting order, never-swept count, total accounts).

    The order the sweep used until 15 Nov 2026 needed an offset carried from run to run by hand
    (offset + targets reached), counted in ROWS while "reached" was reported in ACCOUNTS, and it moved
    whenever a Targets row was added, paused or removed: the second brand run of 14-15 Nov skipped four
    brands that way. The sweep now records when it last reached each account (TargetStatus, written by
    _record_sweep_status), so the order can simply be: never swept first, then the longest ago. Nothing
    is carried between runs and editing the Targets tab cannot shift it.

    Each brand row is split into one row per account, so a brand's Instagram and its Threads rotate
    independently. A status recorded for a different handle does not count: the row was repointed.
    """
    def key(name, plat):
        return (str(name).strip() + "\x01" + str(plat).strip()).lower()
    rows = []
    for i, b in enumerate(brands or []):
        for j, (plat, handle) in enumerate((b.get("handles") or {}).items()):
            if plat not in platforms or not handle:
                continue
            st = status.get(key(b.get("name"), plat)) or {}
            same = str(st.get("handle") or "").strip().lower() == str(handle).strip().lower()
            swept = str(st.get("sweep_at") or "") if same else ""
            one = dict(b)
            one["handles"] = {plat: handle}
            rows.append((swept, i, j, one))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))      # '' (never) sorts first; ISO times sort by age
    return [r[3] for r in rows], sum(1 for r in rows if not r[0]), len(rows)


def sweep_status_updates(report: dict, brands: List[dict]) -> List[dict]:
    """
    One line per account this sweep REACHED, for the Targets panel's "last sweep" (Targets.gs,
    target_status_update): when, how many posts were on the profile, and the sweep's note if it had one.
    A platform whose recorded session was signed out is left out: that says nothing about the account.
    An account the visit only partly covered (the per-visit cap, or the run budget ending mid-account) IS
    recorded, with a note: its judged posts are in the ledger, and recording it sends it to the back of
    the "oldest first" order so the next run moves on instead of opening the same account again.
    """
    handles = {(b.get("name"), plat): h for b in brands or [] for plat, h in (b.get("handles") or {}).items()}
    renamed = {(c.get("brand"), c.get("platform")): c for c in report.get("handle_checks") or []}
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for t in report.get("targets") or []:
        key = (t.get("brand"), t.get("platform"))
        err = str(t.get("error") or "")
        if key not in handles or "signed" in err.lower() or "login prompt" in err.lower():
            continue                    # a login prompt says nothing about the account either (26 Nov 2026)
        opened = int(t.get("opened") or 0)
        if t.get("truncated") and not opened:
            continue                    # the run budget ended before anything of this account was judged
        note = err.split(" — ")[0][:120]
        if key in renamed:
            # The Targets panel is the only place that names the handle to correct: the run log is public.
            note = "; ".join(x for x in (str(renamed[key].get("note") or ""), note) if x)[:160]
        if not note and t.get("reader") == "apify":
            note = "read through Apify"
        if not note and t.get("public"):
            note = "no login: only the newest posts were read (public embed); older ones need a saved login"
        if not note and (t.get("capped") or t.get("truncated")):
            note = f"partial: {opened} new post(s) judged, older ones wait for the next visit"
        out.append({"brand": key[0], "platform": key[1], "handle": handles[key], "sweep_at": at,
                    "sweep_posts": int(t.get("posts") or 0), "sweep_note": note})
    return out


def _record_sweep_status(client: AppsScriptClient, report: dict, brands: List[dict]) -> None:
    """Never fails a run: the sweep's real work is filed by now, and a backend without Targets.gs just says no."""
    try:
        updates = sweep_status_updates(report, brands)
        if updates:
            client._post({"action": "target_status_update", "updates": updates}, retries=1)
            log.info("account status: last sweep recorded for %d account(s)", len(updates))
    except Exception as e:
        log.info("account status not recorded (%s)", str(e)[:120])


def selftest(query: str) -> int:
    """
    Prove a deployed Apps Script does what this repo thinks it does.

    The dashboard is the only other client, and it runs in a browser nobody can drive from here,
    so a deployment that silently did not publish looked exactly like one that did. This asks the
    live webhook the three questions that matter and says which answer came back. It never writes:
    'list' and 'ping' are both read-only.
    """
    import json as _json
    log.info("--- selftest against the live Apps Script -------------------------------")
    try:
        client = AppsScriptClient()
        log.info("ping: %s", client.ping())
    except Exception as e:
        log.error("webhook unreachable: %s", e)
        _gh_error("Apps Script unreachable", e)
        return 1

    rows = client.list_rows()
    if not rows:
        log.warning("the sheet returned no rows, so nothing can be measured. File a complaint first.")
        return 1
    log.info("list returned %d row(s)", len(rows))

    # 1. is the trimmed build actually live?
    limit = 300
    over = [r for r in rows for f in ("Extracted Text", "Violation Reason")
            if len(str(r.get(f) or "")) > limit]
    flagged = [r for r in rows if r.get("_truncated")]
    longest = max((len(str(r.get(f) or "")) for r in rows
                   for f in ("Extracted Text", "Violation Reason")), default=0)
    if over:
        log.error("NOT the trimmed build: %d row(s) carry a field longer than %d characters "
                  "(longest %d). The new Code.gs did not publish - Deploy > Manage deployments "
                  "> New version, not just Save.", len(over), limit, longest)
        return 1
    log.info("trim is live: longest list field %d chars (limit %d); %d row(s) marked _truncated",
             longest, limit, len(flagged))

    size = len(_json.dumps(rows))
    log.info("list payload %d bytes for %d rows (~%d bytes/row)", size, len(rows), size // len(rows))

    # 2. does a row still carry its full text when opened?
    if flagged:
        rid = flagged[0]["ID"]
        full = client._post({"action": "get", "id": rid}).get("row") or {}
        short = len(str(flagged[0].get("Extracted Text") or ""))
        whole = len(str(full.get("Extracted Text") or ""))
        if whole > short:
            log.info("drawer still gets the whole caption: %s is %d chars in the list, %d on open",
                     rid, short, whole)
        else:
            log.error("a truncated row did not grow when fetched singly (%s: %d -> %d). "
                      "The drawer would show a clipped caption.", rid, short, whole)
            return 1
    else:
        rid, full, whole = "", {}, 0
        log.info("no row is long enough to be truncated yet; nothing to compare on open")

    # 3. does the server-side search work, and does it reach past the cut?
    if not query:
        # The word has to come from BEYOND the cut, and the only place that text exists is the
        # full row fetched above - a word taken from the list response is one the page already
        # holds, so finding it would prove nothing about the server-side search. Run 35514013100
        # made exactly that mistake: it derived from rows[-30:] of an ALREADY TRUNCATED caption,
        # which is characters 270-300 of what was shipped, and passed without testing the point.
        query = ""
        if flagged and whole > limit:
            beyond = str(full.get("Extracted Text") or "")[limit:]
            for w in beyond.split():
                w = w.strip(".,;:!?\"'()[]{}").lower()
                if 5 <= len(w) <= 30 and w.isalnum():   # a word, not a run of characters
                    # and it must be absent from every listed row, or the page could find it too
                    if not any(w in str(r.get(f) or "").lower()
                               for r in rows for f in ("Extracted Text", "Violation Reason")):
                        query = w
                        log.info("derived %r from character %d of %s's caption - past the 300-char "
                                 "cut and in no listed row, so only a server-side search can find it",
                                 w, limit + beyond.lower().index(w), rid)
                        break
        if not query:
            log.warning("no word past the cut is unique enough to prove the deep search; "
                        "falling back to a Brand, which the page could have found itself")
            query = str(rows[0].get("Brand") or "").strip()
    if not query:
        log.warning("no usable query could be derived; pass one: --selftest \"uriage\"")
        return 1

    hits = client.list_rows(q=query)
    log.info("search %r -> %d row(s)", query, len(hits))
    if hits:
        log.info("first hit: %s  %s", hits[0].get("ID"), (hits[0].get("Post URL") or "")[:80])
        untrimmed = any(len(str(h.get(f) or "")) > limit
                        for h in hits for f in ("Extracted Text", "Violation Reason"))
        log.info("search hits carry their %s text", "FULL" if untrimmed else "short (none long enough to tell)")
    else:
        log.error("search returned nothing for %r. Either the deployed Code.gs has no query "
                  "support, or that word is genuinely absent.", query)
        return 1

    log.info("--- selftest passed ------------------------------------------------------")
    return 0


def resolve_targets(cfg: dict, mode: str, client: Optional[AppsScriptClient], report: dict) -> List[dict]:
    """
    'sheet'  : Targets tab of the Google Sheet (Brand | Active | <platform columns> | Product hints)
    'config' : brands: in config.yaml
    'auto'   : sheet when APPS_SCRIPT_WEBHOOK_URL + token are set and answer, else config.yaml
    Only rows with Active = TRUE are scraped. Unknown platform columns are ignored with a warning.
    """
    if mode == "config":
        report["targets_source"] = "config.yaml"
        return cfg["brands"]
    c = client
    if c is None:
        try:
            c = AppsScriptClient()
        except Exception as e:
            if mode == "sheet":
                raise SystemExit(f"--targets sheet needs the webhook env: {e}")
            log.info("no webhook env; targets from config.yaml")
            report["targets_source"] = "config.yaml"
            return cfg["brands"]
    try:
        rows = c.targets()
    except Exception as e:
        if mode == "sheet":
            raise SystemExit(f"could not read Targets tab: {e}")
        log.warning("Targets tab unreachable (%s); using config.yaml", e)
        report["targets_source"] = "config.yaml (sheet unreachable)"
        return cfg["brands"]
    known_platforms = set(cfg.get("platforms", {}).keys())
    unknown_cols: set = set()
    brands: List[dict] = []
    for t in rows:
        if not t.get("active", True):
            continue
        handles = {}
        for plat, handle in (t.get("handles") or {}).items():
            if plat in known_platforms:
                handles[plat] = handle
            elif str(plat).strip().lower() == "tiktok":
                # Read by its own workflow (tiktok-auto.yml), not by the sweep. It used to be warned about
                # once per row on every run, which buried the warnings that mattered.
                continue
            else:
                unknown_cols.add(plat)
        brands.append({"name": t["name"], "handles": handles, "product_hints": t.get("product_hints", []),
                       "type": t.get("type", ""), "active": True,
                       "website_feed": t.get("website_feed", ""), "product_feed": t.get("product_feed", "")})
    for plat in sorted(unknown_cols):
        log.warning("Targets tab: platform column %r has no entry in config.yaml platforms; skipped", plat)
    if not brands:
        log.warning("Targets tab has no active rows; using config.yaml")
        report["targets_source"] = "config.yaml (sheet empty)"
        return cfg["brands"]
    log.info("targets from sheet: %s", f"{len(brands)} row(s)" if public_log.is_public()
             else ", ".join(b["name"] for b in brands))
    report["targets_source"] = "sheet"
    return brands


def _gh_error(title: str, message: str) -> None:
    """
    A red annotation on the run page. A scheduled run has nobody watching its log, so a dead
    Apps Script (the stale-deployment 404 of 13 Oct 2026, a Google error page served instead of
    JSON) must say so where it is seen, not only in a log.error line forty screens down.
    """
    msg = str(message).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::error title={title}::{msg}", flush=True)


def _write_report(run_dir: str, report: dict) -> None:
    path = os.path.join(run_dir, "run_report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    log.info("report: %s", path)


def _print_summary(report: dict, detail: Optional[bool] = None) -> None:
    """
    The end of the log. On a GitHub runner the log is public, so it carries counts and never an account name, a post
    link beside a verdict, or a reviewer's reason. Each finding is in the sheet (Complaints, Held, Reviewed), and the
    account a line is about is named in the Targets panel. A local run prints the detail as well.
    The table rows are read by tools/platform_status.py: keep "  <who>  <platform>  posts=N  ok|PARTIAL|ERR ...".
    """
    if detail is None:
        detail = not public_log.is_public()
    who = str if detail else public_log.alias
    print("\n=== KKM scraper run summary ===")
    for t in report["targets"]:
        print(f"  {who(t['brand']):<16} {t['platform']:<10} posts={t['posts']:<3} {('ERR ' + t['error']) if t['error'] else ('PARTIAL - run budget ended mid-profile' if t.get('truncated') else 'ok')}")
    flagged_n = len(report.get("flagged") or [])
    print(f"  pushed: {len(report['pushed'])}   skipped: {len(report['skipped'])}   "
          f"flagged: {flagged_n}   errors: {len(report['errors'])}")
    if report.get("focus"):
        _not = sum(1 for e in report["skipped"] if str(e.get("why", "")).startswith("not about"))
        print(f"  focus '{report['focus']}': {len(report['pushed'])} pushed, {_not} new post(s) opened that did not mention it "
              f"(not reviewed, not ledgered)")
    rf = report.get("reviewer_failed") or []
    if rf:
        by = {}
        for p in rf:
            by[p["brand"]] = by.get(p["brand"], 0) + 1
        print(f"\n  !!! REVIEWER FAILED on {len(rf)} post(s) - NOT judged, NOT filed, NOT in the ledger;"
              f" the next run reviews them again:")
        print("      " + ", ".join(f"{who(b)} x{n}" for b, n in sorted(by.items(), key=lambda x: -x[1])))
        print(f"      first cause: {rf[0]['why']}\n")
        print(f"::warning title=Reviewer failed::{len(rf)} post(s) were not judged because the reviewer gave no usable answer")
    if not detail:
        kinds: Dict[str, int] = {}
        for p in list(report["pushed"]) + list(report.get("flagged") or []) + list(report["skipped"]):
            if p.get("verdict"):
                kinds[p["verdict"]] = kinds.get(p["verdict"], 0) + 1
        if kinds:
            print("  judged: " + ", ".join(f"{k} {n}" for k, n in sorted(kinds.items())))
        print("  Findings are in the dashboard (Complaints, To check); this log names no account and no post.")
    for p in report["pushed"] if detail else []:
        print(f"    → PUSH {p['verdict']} ({p['confidence']}) {p['type']}  {p['url']}")
    for p in (report.get("flagged") or []) if detail else []:
        print(f"    ⚠ HOLD {p['verdict']} ({p['confidence']}) {p['type']} — {p['why']}  {p['url']}")
        if p.get("reason"):
            print(f"        {p['reason'].replace(chr(10), ' ')[:500]}")
    for p in report["skipped"] if detail else []:
        if p.get("verdict"):
            why = f" — {p['why']}" if p.get("why") else ""
            print(f"    · skip {p['verdict']} ({p.get('confidence')}) {p.get('type') or '-'} [{p.get('reviewer')}]{why}  {p['url']}")
            if p.get("reason"):
                print(f"        {p.get('product') or ''} :: {p['reason'].replace(chr(10), ' ')[:400]}")
        else:
            print(f"    · skip {p.get('why')}  {p['url']}")
    if report.get("comparison"):
        rows = report["comparison"]
        agreed = [r for r in rows if r["agree"]]
        split = [r for r in rows if not r["agree"]]
        a_name = rows[0]["a"]["reviewer"] or "A"
        b_name = rows[0]["b"]["reviewer"] or "B"
        print(f"\n  --- reviewer comparison ---   {a_name}  vs  {b_name}")
        print(f"  {len(rows)} post(s) reviewed by both; agreed on {len(agreed)}, split on {len(split)}")
        if rows:
            print(f"  raw agreement {100.0 * len(agreed) / len(rows):.0f}%  "
                  f"(agreement on compliant posts is cheap; the splits below are what matters)")
        for r in split if detail else []:
            print(f"    ! SPLIT  {r['brand']} / {r['platform']}  {r['url']}")
            for side in ("a", "b"):
                d = r[side]
                print(f"        {d['reviewer']}: {d['verdict']} ({d['confidence']}) {d['type'] or '-'}")
                if d.get("reason"):
                    print(f"            {d['reason'].replace(chr(10), ' ')[:300]}")
        for r in agreed if detail else []:
            d = r["a"]
            print(f"    = agree  {d['verdict']} ({d['confidence']} / {r['b']['confidence']})  {r['url']}")
        print("  Adjudicate the splits yourself — the reviewers do not settle each other.")
        if not detail:
            print("  The splits are printed only by a run on your own computer (GUIDE section 5): this log is public.")
    if report.get("handle_checks"):
        checks = report["handle_checks"]
        print(f"\n  --- handles to check in the Targets tab ({len(checks)}) ---")
        print("  A handle the sheet has wrong costs that target every run, so it is reported here")
        print("  rather than left in the log. Nothing is changed for you: the sheet is yours.")
        if not detail:
            renamed = sum(1 for c in checks if c["kind"] == "renamed")
            print(f"  {renamed} renamed, {len(checks) - renamed} drift. The account and the handle to use are in the Targets")
            print("  panel, in that account's last-sweep note.")
        for c in checks if detail else []:
            mark = "RENAMED" if c["kind"] == "renamed" else "drift  "
            print(f"    {mark}  {c['brand']:<24}{c['platform']:<11}{c['note']}")
    if report.get("not_reached"):
        missed = report["not_reached"]
        print(f"\n  --- not reached this run ({len(missed)}) ---")
        print("  The run stopped on its time budget before these. Run again to pick them up;")
        print("  with the Reviewed ledger deployed, what was already done is skipped.")
        for m in missed if detail else []:
            print(f"    · {m['brand']:<24} {m['platform']}")
    if report.get("insert"):
        print(f"  sheet insert: {report['insert'].get('inserted')} new, {len(report['insert'].get('duplicates', []))} duplicate(s)")
    sp = report.get("spend") or {}
    if sp.get("calls"):
        models = ", ".join(f"{m}x{n}" for m, n in sp.get("models", {}).items())
        per = sp["usd"] / sp["calls"] if sp["calls"] else 0
        print("\n  --- reviewer spend ---")
        print(f"  calls         {sp['calls']}   ({models})")
        print(f"  input tokens  {sp['input_tokens']:,}   (+{sp['cache_read_input_tokens']:,} cached read, "
              f"{sp['cache_creation_input_tokens']:,} cache write)")
        print(f"  output tokens {sp['output_tokens']:,}")
        line = f"  cost          USD {sp['usd']:.4f}   (USD {per:.4f} per reviewed post)"
        if sp.get("myr") is not None:
            line += f"   ~ RM {sp['myr']:.2f} at {sp['myr_rate_used']}"
        print(line)
        if sp["usd"] == 0 and sp["calls"]:
            print("  note: no price table for this provider; tokens counted, cost not estimated")
    elif report.get("targets"):
        print("\n  reviewer spend: no model calls (nothing reached the reviewer)")


if __name__ == "__main__":
    sys.exit(main())
