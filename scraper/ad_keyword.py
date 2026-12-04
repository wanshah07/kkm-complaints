"""
Advertisements about a subject, from ANY advertiser, running in Malaysia (Wan, 4 Dec 2026: "fokus all skintific ads only for
malaysia, exclude their official platform, target if any doctor talk about skintific").

The Facebook sweep reads Meta's Ad Library one page at a time: the advertisements a brand's OWN page is running. That cannot
find somebody else's advertisement about the brand (a reseller, a clinic, a doctor's page). The Library's keyword search can:
one result page lists every running advertisement whose words carry the keyword, limited to the country asked for, with no
login. The country is the Malaysia filter here: the Library only lists advertisements delivered in that country
(run.ad_library_country, MY).

What this does, and nothing else: open the Library's keyword search for each word, read the cards (the sweep's own card
reader), drop the ones the sheet or the ledger already holds and the ones run by an official page of the subject (the
advertiser's name or page handle carries one of the --exclude-owner words), photograph each remaining card, and hand them to
the ordinary pipeline in main.py, one TargetResult per advertiser so the Brand column names who is advertising. An
advertiser that is a row in the Targets tab keeps that row's name and type, so a doctor's or a clinic's page is judged as one.
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from scraper import (AD_LIBRARY_AD, AD_LIBRARY_SEARCH, Post, Scraper, TargetResult, canonical_url, env_str, parse_ad_card)

log = logging.getLogger("kkm.adkeyword")

# What the reviewer is told about an advertiser that is not a Targets row. Anything other than "brand" puts the post through
# the person-promoting tests (evaluator.py): professional endorsement first, then partnership, then the claims tables.
ADVERTISER_TYPE = "Advertiser (not the brand's own page)"


def clean_keywords(raw) -> List[str]:
    """Keywords as typed ('Skintific, skintific my') -> unique lower-case phrases; a comma separates phrases."""
    if isinstance(raw, (list, tuple)):
        raw = " ".join(raw) if not any("," in str(x) for x in raw) else ",".join(str(x) for x in raw)
    parts = re.split(r",", str(raw or "")) if "," in str(raw or "") else str(raw or "").split()
    out: List[str] = []
    for tok in parts:
        tok = re.sub(r"\s+", " ", tok).strip().lower()
        if 2 <= len(tok) <= 60 and tok not in out:
            out.append(tok)
    return out


def is_official_advertiser(name: str, pages: List[str], words: List[str]) -> bool:
    """An official page of the subject: its displayed name or its page handle carries one of the words
    ('Skintific Malaysia', page handle skintific.my). No words excludes nobody."""
    hay = [re.sub(r"[^a-z0-9]", "", (name or "").lower())] + [re.sub(r"[^a-z0-9]", "", str(p).lower()) for p in (pages or [])]
    ws = [re.sub(r"[^a-z0-9]", "", (w or "").lower()) for w in (words or [])]
    return any(w and w in h for w in ws for h in hay if h)


def cards_from_raw(raw: List[dict]) -> List[dict]:
    """parse_ad_card() for each card the page gave, with the advertiser's page handles kept, one per Library ID."""
    out, seen = [], set()
    for c in raw or []:
        card = parse_ad_card(c.get("text", ""))
        if card["id"] and card["id"] not in seen:
            seen.add(card["id"])
            card["pages"] = [str(p) for p in (c.get("pages") or [])]
            out.append(card)
    return out


class AdKeyword(Scraper):
    """Reads the Ad Library's keyword search and yields one TargetResult per advertiser."""

    def __init__(self, cfg: dict, out_dir: str, keywords: List[str], exclude_words: Optional[List[str]] = None,
                 max_ads: int = 60, page_rows: Optional[Dict[str, dict]] = None):
        super().__init__(cfg, out_dir)
        self.keywords = keywords
        self.max_ads = max(1, int(max_ads))
        self.exclude_words = [w for w in (exclude_words or []) if w]
        # {facebook page handle, lower case: {"name": Targets row name, "type": its Type}}
        self.page_rows = {str(k).lower(): v for k, v in (page_rows or {}).items()}
        self.report_keywords: Dict[str, dict] = {}
        self.advertiser_types: Dict[str, str] = {}     # brand shown in the sheet -> the type the reviewer is told

    def plan(self, brands=None, platform_filter=None, brand_filter=None) -> List[Tuple[str, str, str]]:
        return [(f"ads:{k}", "Facebook", k) for k in self.keywords]

    def _who(self, card: dict) -> Tuple[str, str]:
        """(brand for the sheet, type for the reviewer) of one card's advertiser."""
        for p in card.get("pages") or []:
            row = self.page_rows.get(str(p).lower())
            if row:
                return row.get("name") or card["advertiser"] or str(p), row.get("type") or ADVERTISER_TYPE
        name = (card.get("advertiser") or "").strip() or ((card.get("pages") or ["unknown advertiser"])[0])
        return name, ADVERTISER_TYPE

    def iter_run(self, brands=None, platform_filter=None, brand_filter=None,
                 should_stop: Optional[Callable[[], bool]] = None) -> Iterator[TargetResult]:
        """Yields after EACH keyword, so a keyword's findings are reviewed and filed before the next is searched."""
        self.should_stop = should_stop
        country = str(self.run_cfg.get("ad_library_country", "MY")).upper()
        with sync_playwright() as pw:
            launch = dict(headless=bool(self.run_cfg.get("headless", True)))
            path = env_str("PW_CHROMIUM_PATH")
            if path and os.path.exists(path):
                launch["executable_path"] = path
            browser = pw.chromium.launch(**launch)
            try:
                # No login is presented to Facebook at all; twice the density so the words inside a picture can be read.
                ctx = self._context(browser, use_storage=False, block_media=False, scale=2)
                seen_ids: set = set()
                for kw in self.keywords:
                    if should_stop and should_stop():
                        log.warning("run budget reached before the keyword %r", kw)
                        break
                    t0 = time.time()
                    url = AD_LIBRARY_SEARCH.format(country=country, q=quote(kw))
                    info = {"listed": 0, "read": 0, "known": 0, "official": 0, "error": None, "country": country}
                    self.report_keywords[kw] = info
                    page = ctx.new_page()
                    try:
                        err = self._ad_library_open(page, url)
                        raw = [] if err else self._ad_cards(page, self.max_ads * 3)
                        if not err and not raw and not self._ad_library_listed(page):
                            err = "the Ad Library opened but showed no list (layout change, or a short block)"
                        if err:
                            info["error"] = err
                            log.warning("[ads:%s/Facebook] %s", kw, err)
                            yield TargetResult(brand=f"ads:{kw}", platform="Facebook", profile_url=url, error=err, truncated=True)
                            continue
                        cards = cards_from_raw(raw)
                        info["listed"] = len(cards)
                        log.info("[ads:%s/Facebook] %d running advertisement(s) listed for %s", kw, len(cards), country)
                        by: Dict[str, List[Post]] = {}
                        for card in cards:
                            if card["id"] in seen_ids:
                                continue
                            seen_ids.add(card["id"])
                            ad_url = AD_LIBRARY_AD.format(ad_id=card["id"])
                            if canonical_url(ad_url) in self.known_urls:
                                info["known"] += 1
                                continue
                            brand, kind = self._who(card)
                            if is_official_advertiser(card.get("advertiser", ""), card.get("pages") or [], self.exclude_words):
                                p = Post(brand=brand, platform="Facebook", url=ad_url, not_owned=True)
                                p.errors.append(f"official page ({card.get('advertiser') or brand}): not wanted here, this run reads "
                                                "other advertisers - not reviewed")
                                info["official"] += 1
                                by.setdefault(brand, []).append(p)
                                continue
                            if should_stop and should_stop():
                                log.warning("[ads:%s/Facebook] run budget reached after %d ad(s) read", kw, info["read"])
                                break
                            if info["read"] >= self.max_ads:
                                log.info("[ads:%s/Facebook] %d new ad(s) read (the cap); the rest wait for the next run", kw, info["read"])
                                break
                            post = Post(brand=brand, platform="Facebook", url=ad_url, text=card["body"], posted_at=card["started"],
                                        always_current=True)
                            post.notes.append("Meta Ad Library, keyword %r, %s: an advertisement %s is running%s, Library ID %s" % (
                                kw, country, card.get("advertiser") or brand,
                                (" since " + card["started"]) if card["started"] else "", card["id"]))
                            fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_facebook_ad_{card['id']}".lower()).strip("_")[:90]
                            shot = os.path.join(self.out_dir, f"{fname}.png")
                            try:
                                el = page.locator('[data-kkm-ad="%s"]' % card["id"]).first
                                el.scroll_into_view_if_needed(timeout=5000)
                                page.wait_for_timeout(900)          # the advert's picture loads when it comes into view
                                el.screenshot(path=shot, timeout=15000)
                                post.screenshot_path = shot
                            except Exception as e:  # noqa: BLE001 - the advert is still reviewed on its words
                                post.errors.append(f"screenshot failed: {type(e).__name__}")
                            if not post.text:
                                post.errors.append("the advertisement carries no text of its own (picture or video only)")
                            self.advertiser_types[brand] = kind
                            info["read"] += 1
                            by.setdefault(brand, []).append(post)
                        log.info("[ads:%s/Facebook] done in %.1fs: %d read, %d already known, %d by an official page",
                                 kw, time.time() - t0, info["read"], info["known"], info["official"])
                        for brand, posts in by.items():
                            tr = TargetResult(brand=brand, platform="Facebook", profile_url=url, posts=posts)
                            tr.via_ads = True
                            tr.links_found = len(posts)
                            tr.ads_how = "found by the Ad Library keyword %r in %s" % (kw, country)
                            yield tr
                    finally:
                        try:
                            page.close()
                        except Exception:
                            pass
                ctx.close()
            finally:
                browser.close()
