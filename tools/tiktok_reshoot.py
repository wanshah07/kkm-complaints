#!/usr/bin/env python3
"""
Take the screenshot of a filed TikTok row again (Wan, 14 Nov 2026; from the video page since 25 Dec 2026).

Why: a row already in the sheet is never opened again by a sweep, so a blank picture, or one with TikTok's login
dialog over the video, stays as it is unless it is asked for here.

What it does, per complaint ID given: read the row, check it is a TikTok video row that is still open (New or
In-Progress) and not an own-brand row, open the video page, take the picture the same way a sweep does (scraper.py,
_tiktok_picture), store it through the same Apps Script upload the scraper uses, and write the new Drive link into
Screenshot Link with update_fields. Nothing else on the row changes: not Status, not the verdict, not the text. A row
that fails any check, or a video with no usable picture, is named with its reason and left exactly as it was.

Videos are opened one at a time with the sweep's own pause between them, and the run stops when TikTok stops
answering: a page that will not load is not asked for again and again.

Usage: python tools/tiktok_reshoot.py --ids KKM-...,KKM-... [--dry-run]
"""
import argparse, base64, os, re, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scraper"))
import yaml  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from scraper import Post, Scraper, _is_login_wall, _is_unavailable, _pace  # noqa: E402
from uploader import AppsScriptClient, compress_screenshot  # noqa: E402
import public_log  # noqa: E402

OWN = ("lumixpert", "facerinna", "facerina", "bodibreze", "nextprime", "valorith")
VIDEO = re.compile(r"^https://www\.tiktok\.com/@[A-Za-z0-9._]+/(?:video|photo)/\d{10,}$")


MAX_IDS = 100
STOP_AFTER = 5   # videos in a row that would not open


def split_ids(raw: str):
    """(the IDs of this run, the ones over the limit), each once, in the order given."""
    ids = list(dict.fromkeys(x for x in re.split(r"[\s,]+", raw or "") if x))
    return ids[:MAX_IDS], ids[MAX_IDS:]


def take(s: Scraper, ctx, row: dict):
    """(picture path, why not, opened): opened is False when TikTok did not serve the page at all."""
    url = row["Post URL"].strip()
    post = Post(brand=row.get("Brand") or "", platform="TikTok", url=url)
    page = ctx.new_page()
    try:
        # A photo post is opened by its /video/ address, as the sweep does: TikTok forwards it, and serves the post's
        # data that way but not at the /photo/ address itself.
        r = page.goto(url.replace("/photo/", "/video/"), wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(2500)
        if r is not None and r.status >= 400:
            return "", f"TikTok answered {r.status}", False
        if _is_login_wall(page):
            return "", "TikTok asked for a login instead of the video", False
        if _is_unavailable(page):
            return "", "TikTok shows this post as unavailable", True
        if not s._tiktok_picture(ctx, page, post, "reshoot", url):
            return "", "; ".join(post.notes) or "no usable picture", True
        return post.screenshot_path, "", True
    except Exception as e:
        return "", f"the video page did not load ({type(e).__name__})", False
    finally:
        page.close()


def refuse(row: dict) -> str:
    if not row:
        return "no such row"
    url = str(row.get("Post URL") or "").strip()
    if str(row.get("Platform") or "").strip() != "TikTok" or not VIDEO.match(url):
        return "not a TikTok video row"
    if str(row.get("Status") or "").strip() not in ("New", "In-Progress"):
        return f"status is {row.get('Status')!r}; only an open row is re-photographed"
    if any(o in (str(row.get("Brand") or "") + " " + url).lower() for o in OWN):
        return "own-brand row"
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    public_log.install()      # masks the picture's link: anyone who has it can open it
    ids, later = split_ids(args.ids)
    if later:
        print(f"::warning::{len(later)} ID(s) over the {MAX_IDS} a run takes were not done: {', '.join(later)}")
    if not ids:
        print("no complaint ID given"); return 1
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "scraper", "config.yaml"), encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    run_cfg = cfg.get("run", {})
    out = os.path.join(os.getcwd(), "reshoot_tmp"); os.makedirs(out, exist_ok=True)
    client = AppsScriptClient()
    shooter = Scraper(cfg, out)
    done = failed = shut = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=bool(run_cfg.get("headless", True)))
        ctx = shooter._context(browser, use_storage=False)
        try:
            for n, cid in enumerate(ids):
                if shut >= STOP_AFTER:
                    failed += len(ids) - n
                    print(f"::warning::stopped: {shut} videos in a row would not open; not done: {', '.join(ids[n:])}")
                    break
                row = client._post({"action": "get", "id": cid}).get("row") or {}
                why = refuse(row)
                if why:
                    failed += 1; print(f"RESHOOT|{cid}|skipped|{why}", flush=True); continue
                if n:
                    _pace(run_cfg.get("pause_between_posts"), "the next TikTok video")
                picture, why, opened = take(shooter, ctx, row)
                shut = 0 if opened else shut + 1
                if not picture:
                    failed += 1; print(f"RESHOOT|{cid}|failed|{why}", flush=True); continue
                if args.dry_run:
                    done += 1; print(f"RESHOOT|{cid}|dry-run|picture taken, nothing written", flush=True); continue
                link = client.upload_screenshot(base64.b64encode(compress_screenshot(picture)).decode(),
                                                "image/jpeg", f"{cid}_tiktok.jpg")
                if not link:
                    failed += 1; print(f"RESHOOT|{cid}|failed|the picture could not be stored", flush=True); continue
                client._post({"action": "update_fields", "id": cid, "fields": {"Screenshot Link": link}})
                done += 1; print(f"RESHOOT|{cid}|done|{link}", flush=True)
        finally:
            ctx.close(); browser.close()
    print(f"re-photographed {done}, not done {failed}")
    return 0 if done or not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
