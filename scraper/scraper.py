"""
Playwright scraper for public brand profiles on Instagram, Facebook and Threads.

Strategy (deliberately generic so selector churn does not break the run):
  1. open the profile, dismiss cookie / login dialogs, scroll a little;
  2. collect post permalinks by URL pattern (config.yaml → platforms.*.post_link_patterns);
  3. open each permalink, read the caption from Open Graph / meta tags, <h1>, article text and
     image alt text, read the <time datetime> when present, and screenshot the viewport;
  4. return Post objects; every failure is logged per target and never aborts the run.

Login walls: pass PW_STORAGE_STATE_B64 (base64 of a Playwright storage_state.json exported from a
browser logged in to a throwaway account) or PW_STORAGE_STATE_PATH. Without it, Instagram and
Facebook may show fewer posts or only meta text; Threads is usually readable anonymously.
"""
from __future__ import annotations

import base64
import gzip
import json
import random
import logging
import os
import re
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

import requests
from dateutil import parser as dateparser
from playwright.sync_api import Browser, BrowserContext, Page, TimeoutError as PWTimeout, sync_playwright

from apify_reader import ApifyFeed
from tiktok_picture import STATE_JS, card_html, cover_from_state, is_picture, looks_blank

log = logging.getLogger("kkm.scraper")


def env_str(name: str, default: str = "") -> str:
    """
    Read an environment variable, tolerating a .env line like
        PW_CHROMIUM_PATH=            # optional: path to a system binary
    Some parsers hand back the comment as the value, which then fails far away from
    the cause. A value that is blank, or begins with #, means "not set".
    """
    v = (os.getenv(name) or "").strip()
    if v.startswith("#"):
        return default
    v = re.split(r"\s+#", v, 1)[0].strip()
    return v or default


@dataclass
class Post:
    brand: str
    platform: str
    url: str
    text: str = ""
    posted_at: Optional[str] = None      # ISO date if found
    screenshot_path: Optional[str] = None
    errors: List[str] = field(default_factory=list)
    not_owned: bool = False  # confirmed to be a different account's post; never sent for review
    blocked: bool = False    # the platform served a login wall, not the post; never sent for review
    known: bool = False      # already in the sheet or the Reviewed ledger: never opened, main.py skips it
    owner: Optional[str] = None   # the account the post turned out to belong to (read off the page), when known
    notes: List[str] = field(default_factory=list)   # things the row's Remarks should say that are not errors
    picture_missing: bool = False  # the page was read but no usable picture of it could be taken
    always_current: bool = False   # an advertisement running today: the date window never sets it aside


@dataclass
class TargetResult:
    brand: str
    platform: str
    profile_url: str
    posts: List[Post] = field(default_factory=list)
    error: Optional[str] = None
    truncated: bool = False  # the run budget ended before every post of this target was opened
    via_ads: bool = False    # Facebook read through Meta's Ad Library: links_found counts running advertisements
    ads_how: str = ""        # in words, how the page was found in the Library
    public_view: bool = False   # read with no login at all (Instagram's public embed): only the newest posts
    # Set when the sheet's handle is not the one the account actually answers to. The run keeps
    # going on the handle it landed on; the summary says so, so the Targets tab can be corrected.
    renamed_to: Optional[str] = None
    # Set when no redirect happened but most of the grid belongs to one other account, which is
    # what a stale handle looks like when the platform does not redirect.
    drift_note: Optional[str] = None
    # Post links the profile showed (15 Nov 2026). The account check reads this instead of patching
    # _collect_links from outside.
    links_found: int = 0
    # The links came from the retry with NO stored session: our login was not accepted for this page,
    # so what was read is the public, signed-out view (on Facebook that is usually a single post).
    signed_out_view: bool = False
    # The visit stopped at run.max_new_posts_per_visit: the newest posts were judged and older unjudged
    # ones remain for a later visit. Not "truncated": the target WAS reached.
    capped: bool = False
    # Who read this target: "apify" (the main reader, 26 Nov 2026), else "" (Playwright: the saved login, or the public embed)
    reader: str = ""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
DISMISS_SELECTORS = [
    "button:has-text('Decline optional cookies')", "button:has-text('Allow all cookies')",
    "button:has-text('Only allow essential cookies')", "button:has-text('Accept all')",
    "[aria-label='Close']", "div[role='dialog'] button:has-text('Not now')",
    "button:has-text('Not now')", "button:has-text('Not Now')",
]


# ---------------------------------------------------------------------------------------------------------
# Instagram with no login: the account's public embed (16 Nov 2026)
#
# Without a login Instagram sends a runner straight from a profile to the login page. What it does show anyone is
# the profile embed (instagram.com/<handle>/embed/), the widget a website places to show an account: the six
# newest posts. A tile carries no address; pressing it opens the post in a new tab, and the address it asks for is
# the post's. That request is read and stopped, so the login page behind it is never loaded. Each post then has
# its own captioned embed (instagram.com/p/<code>/embed/captioned/) with the owner, the caption and the picture.
# The embed prints no date, but an Instagram post's code is its id, and the id carries the moment it was posted
# (checked against five posts with known times, 16 Nov 2026: all within three seconds).
# This reads NEW posts only. The history behind the six newest still needs a login.
_IG_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_IG_EPOCH_MS = 1314220021721
IG_EMBED_PROFILE = "https://www.instagram.com/{handle}/embed/"
IG_EMBED_POST = "https://www.instagram.com/p/{code}/embed/captioned/"
_IG_POST_ADDRESS = re.compile(r"https://www\.instagram\.com/(?:[^/?#]+/)?(p|reel|tv)/([A-Za-z0-9_-]{5,})/?(?:[?#].*)?$")
_IG_TILES_JS = r"""() => { let i = 0; for (const a of document.querySelectorAll('a[href="#"]')) { const im = a.querySelector('img'); if (im && (im.naturalWidth >= 200 || im.width >= 200)) a.setAttribute('data-kkm-tile', String(i++)); } return i; }"""


def instagram_post_date(code: str) -> Optional[str]:
    """The day (UTC) an Instagram or Threads post was made, read from its code. None when the code is not one."""
    n = 0
    for ch in (code or "")[:11]:
        i = _IG_ALPHABET.find(ch)
        if i < 0:
            return None
        n = n * 64 + i
    if len(code or "") < 5:
        return None
    ms = (n >> 23) + _IG_EPOCH_MS
    try:
        d = datetime.fromtimestamp(ms / 1000.0, timezone.utc)
    except Exception:
        return None
    if not (2010 <= d.year <= datetime.now(timezone.utc).year + 1):
        return None
    return d.date().isoformat()


def instagram_code(url: str) -> Optional[str]:
    m = re.search(r"instagram\.com/(?:[^/?#]+/)?(?:p|reel|tv)/([A-Za-z0-9_-]{5,})", url or "")
    return m.group(1) if m else None


def instagram_known_forms(handle: str, code: str) -> List[str]:
    """Every canonical address one Instagram post can be stored under. The grid of a signed-in visit links a
    video as /<handle>/reel/<code>, the embed opens the same post as /p/<code>: one post, so one row."""
    h = (handle or "").strip().lstrip("@").lower()
    out = []
    for prefix in (("/" + h,) if h else ()) + ("",):
        for kind in ("p", "reel", "tv"):
            out.append("https://instagram.com%s/%s/%s" % (prefix, kind, (code or "").lower()))
    return out


def parse_instagram_embed_caption(text: str) -> Tuple[str, str]:
    """(owner, caption) from the caption block of a post's embed: the owner's handle is its first line."""
    lines = [ln.rstrip() for ln in (text or "").strip().splitlines()]
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        return "", ""
    owner = lines[0].strip()
    body = [ln for ln in lines[1:] if not re.match(r"^view all( \d[\d,]*)? comments?$", ln.strip(), re.I)]
    return owner, re.sub(r"\n{3,}", "\n\n", "\n".join(body)).strip()


# ---------------------------------------------------------------------------------------------------------
# Facebook, read through Meta's Ad Library (15 Nov 2026)
#
# Facebook ends a recorded login the moment a GitHub runner presents it: the cookies are in date, and the first
# page load clears them (tools/fb_probe.py, run 43708... "rejected"). Recording the session again ends the same
# way, and a signed-out visit to a brand page offers one to six post links, the first of them usually a pinned
# post years old. So Facebook pages are not read at all any more. What is read is the Ad Library, which Meta
# publishes for exactly this: every advertisement a page is running, with its full text, the day it started,
# where it runs (Facebook, Instagram, Messenger...) and a public address for each one. No login is involved,
# nothing is pressed, and for an advertising complaint it is the better evidence: it proves the item is a paid
# advertisement and gives the officer a link that opens without an account.
AD_LIBRARY_LIST = ("https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={country}"
                   "&view_all_page_id={page_id}")
AD_LIBRARY_AD = "https://www.facebook.com/ads/library/?id={ad_id}"
# Looking a page up by name, inside the Library. A brand page's own address is not dependable from a runner: on some
# of GitHub's machines Facebook sends every page address to a login screen (probe run 43710499940: seven of seven),
# and a page with an age or country limit does so everywhere. The Library always opens, and each advertisement in
# it links its advertiser's name to that page's own handle, so the handle in Targets can be matched exactly.
AD_LIBRARY_SEARCH = ("https://www.facebook.com/ads/library/?active_status=active&ad_type=all&country={country}"
                     "&q={q}&search_type=keyword_unordered&media_type=all")
# Where a public page states its own numeric id. "delegate_page" and its siblings are the PAGE; "userID" and the
# fb://profile address are the profile that fronts it, which the Ad Library does not know, so they come last.
_FB_PAGE_ID_PATTERNS = (
    r'"delegate_page":\{[^}]*?"id":"(\d{5,})"',
    r'"associated_page_id":"(\d{5,})"',
    r'"page_id":"(\d{5,})"',
    r'"pageID":"(\d{5,})"',
    r"fb://page/\?id=(\d{5,})",
    r'"userID":"(\d{5,})"',
    r"fb://profile/(\d{5,})",
)
_AD_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"))}
# Lines of an ad card that are the Library's own furniture, not the advertisement.
_AD_CHROME = re.compile(r"^(active|inactive|platforms|open dropdown|see ad details|see summary details|sponsored|"
                        r"this ad has multiple versions|eu transparency|\d+ ads? use this creative and text\.?|"
                        r"low impression count|sorry, we.re having trouble playing this video\.?|"
                        r"\d+:\d\d\s*/\s*\d+:\d\d)$", re.I)
# Finds each ad card without relying on Facebook's generated class names: the leaf that reads "Library ID: N",
# then up to the first ancestor that also holds the word "Sponsored" (the header and the advert are siblings
# inside the card). Each card is tagged so it can be photographed by itself.
_AD_CARDS_JS = r"""() => {
  const out = [];
  const leaves = [...document.querySelectorAll('span,div')].filter(e => e.childElementCount === 0 && /^Library ID:\s*\d+/.test((e.textContent || '').trim()));
  const skip = /^(ads|l\.php|login|login\.php|help|policies|privacy|business|legal|watch|hashtag|share|sharer)$/i;
  for (const s of leaves) {
    let el = s, hops = 0;
    while (el.parentElement && el.parentElement !== document.body && !/Sponsored/.test(el.innerText || '') && hops < 14) { el = el.parentElement; hops++; }
    const text = el.innerText || '';
    if (!/Sponsored/.test(text) || (text.match(/Library ID:/g) || []).length !== 1) continue;
    const id = s.textContent.match(/\d+/)[0];
    el.setAttribute('data-kkm-ad', id);
    const pages = [];
    for (const a of el.querySelectorAll('a[href]')) {
      const m = (a.href || '').match(/^https?:\/\/(?:www\.|web\.|m\.)?facebook\.com\/([A-Za-z0-9._-]+)\/?(?:[?#].*)?$/);
      if (m && !skip.test(m[1]) && !pages.includes(m[1])) pages.push(m[1]);
    }
    out.push({ id, text, pages });
  }
  return out;
}"""


def facebook_page_id(html: str, handle: str = "") -> Optional[str]:
    """The numeric id of a Facebook page, from its public page's own HTML; a numeric handle is already one."""
    if re.fullmatch(r"\d{5,}", (handle or "").strip()):
        return handle.strip()
    for pat in _FB_PAGE_ID_PATTERNS:
        vals = re.findall(pat, html or "")
        if vals:
            return max(set(vals), key=vals.count)
    return None


def ad_card_is_by(card: dict, handle: str) -> bool:
    """True when the advertiser line of an Ad Library card links to this page handle (case does not matter)."""
    want = (handle or "").strip().strip("/").lstrip("@").casefold()
    return bool(want) and want in [str(p).casefold() for p in (card.get("pages") or [])]


def ad_page_id_candidates(html: str) -> List[str]:
    """Page ids named in an Ad Library page, most mentioned first. Candidates only: a single advertisement's page
    also lists the same brand's pages in other countries, so each is checked against the handle before use."""
    vals = re.findall(r"view_all_page_id=(\d{5,})", html or "") + re.findall(r'"page_id":"(\d{5,})"', html or "") \
        + re.findall(r'"pageID":"(\d{5,})"', html or "")
    seen: List[str] = []
    for v in sorted(set(vals), key=lambda x: (-vals.count(x), vals.index(x))):
        seen.append(v)
    return seen[:4]


def parse_ad_card(text: str) -> dict:
    """One Ad Library card, from its visible text: id, the day it started (ISO), the advertiser, the advert's words."""
    lines = [ln.strip().strip("\u200b").strip() for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if ln]
    out = {"id": "", "started": None, "advertiser": "", "body": "", "active": False}
    m = re.search(r"Library ID:\s*(\d+)", text or "")
    if m:
        out["id"] = m.group(1)
    out["active"] = any(ln.lower() == "active" for ln in lines[:3])
    d = re.search(r"Started running on\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),\s*(\d{4})", text or "")
    if d and d.group(1).lower() in _AD_MONTHS:
        out["started"] = "%04d-%02d-%02d" % (int(d.group(3)), _AD_MONTHS[d.group(1).lower()], int(d.group(2)))
    else:
        d = re.search(r"Started running on\s+(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?,?\s*(\d{4})", text or "")
        if d and d.group(2).lower() in _AD_MONTHS:
            out["started"] = "%04d-%02d-%02d" % (int(d.group(3)), _AD_MONTHS[d.group(2).lower()], int(d.group(1)))
    try:
        at = next(i for i, ln in enumerate(lines) if ln.lower() == "sponsored")
    except StopIteration:
        return out
    if at > 0:
        out["advertiser"] = lines[at - 1]
    out["body"] = "\n".join(ln for ln in lines[at + 1:] if not _AD_CHROME.match(ln)).strip()
    return out


def canonical_url(u: str) -> str:
    """Same normalisation as the Apps Script side so dedupe agrees across both."""
    u = (u or "").strip()
    u = re.sub(r"^http://", "https://", u, flags=re.I)
    u = re.sub(r"^https://(mbasic|touch|m|www|web)\.", "https://", u, flags=re.I)
    parts = urlsplit(u)
    keep = [kv for kv in parts.query.split("&") if re.match(r"^(story_fbid|id|v|fbid|set)=", kv, re.I)]
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme, parts.netloc, path, "&".join(keep), "")).lower()


_TRACKING_PARAMS = re.compile(
    r"^(__cft__.*|__tn__|mibextid|igsh|igshid|utm_\w+|fbclid|ref|refid|refsrc|rdid|_rdr|eav|paipv|_ft_|sfnsn|extid|hc_\w+)$",
    re.I)


_POST_SUBVIEW = re.compile(r"/(media|liked|reposts|replies|photo|comments)/?$", re.I)
_MIRROR_HOST = re.compile(r"^(mbasic|m|touch)\.facebook\.com$", re.I)


def clean_post_url(u: str) -> str:
    """The URL stored in the sheet and quoted in the complaint: tracking parameters removed,
    identity parameters (story_fbid, id, v, fbid, set) kept, case preserved."""
    u = (u or "").strip()
    parts = urlsplit(u)
    keep = [kv for kv in parts.query.split("&") if kv and not _TRACKING_PARAMS.match(kv.split("=", 1)[0])]
    path = _POST_SUBVIEW.sub("", parts.path)  # /post/ABC/media is the same post as /post/ABC
    host = "www.facebook.com" if _MIRROR_HOST.match(parts.netloc) else parts.netloc
    return urlunsplit((parts.scheme, host, path, "&".join(keep), ""))


def _pace(cfg_pair, what: str = "") -> float:
    """
    Sleep a random time inside [min, max] seconds. Randomised rather than fixed: a constant
    interval is itself a bot signature. Returns the seconds waited (0 when disabled).
    """
    try:
        lo, hi = float(cfg_pair[0]), float(cfg_pair[1])
    except (TypeError, ValueError, IndexError):
        return 0.0
    if hi <= 0:
        return 0.0
    if lo > hi:
        lo, hi = hi, lo
    secs = random.uniform(max(lo, 0.0), hi)
    if secs <= 0:
        return 0.0
    if secs >= 5 and what:
        log.info("pacing: waiting %.0fs before %s", secs, what)
    time.sleep(secs)
    return secs


_OWNER_AT = re.compile(r"\(@([a-z0-9_.]+)\)", re.I)
_OWNER_PREFIX = re.compile(
    r"^\s*(?:[\d,.]+\s*(?:likes?|views?),?\s*(?:[\d,.]+\s*comments?)?\s*-\s*)?"
    r"([^(:]{1,60}?)\s+on\s+(?:Instagram|Threads)\b", re.I)


_IG_PATH_OWNER = re.compile(r"^/([a-z0-9_.]+)/(?:p|reel|tv)/", re.I)
_PROFILE_PATH = re.compile(r"^/@?([A-Za-z0-9_.\-]+)/?$")
_NOT_A_HANDLE = {"explore", "accounts", "reels", "p", "login", "directory", "pages",
                 "profile.php", "people", "search", "home.php", "watch"}


_TT_PATH_OWNER = re.compile(r"^/@([A-Za-z0-9_.]+)/(?:video|photo)/\d+", re.I)


def _tiktok_date(url: str) -> Optional[str]:
    """A TikTok video id carries its own creation time: the top 32 bits are unix seconds. A video page has
    no <time> element, so this is the date, and it needs no selector that TikTok can rename."""
    m = re.search(r"/(?:video|photo)/(\d{15,20})", url or "")
    if not m:
        return None
    try:
        return datetime.fromtimestamp(int(m.group(1)) >> 32, timezone.utc).date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _owner_from_url(url: str, platform: str) -> Optional[str]:
    """Instagram serves a post under its own account's path — /<handle>/p/<id>/ — whenever the link
    came off a grid, so a link to another account's post names that account."""
    if platform == "TikTok":
        m = _TT_PATH_OWNER.match(urlsplit(url).path)
        # A numeric segment is the account's id, not its handle: TikTok redirects it, or not.
        return m.group(1).lower() if m and not m.group(1).isdigit() else None
    if platform != "Instagram":
        return None
    m = _IG_PATH_OWNER.match(urlsplit(url).path)
    return m.group(1).lower() if m else None


def _extract_owner(page: Page, platform: str) -> Tuple[Optional[str], bool]:
    """
    Read the post's author off the page. Returns (owner, is_handle).

    A bare /p/<id>/ Instagram URL carries no handle, and a profile grid also surfaces "Suggested
    for you" content, so the author has to come from the page: og:title usually reads
    '1,234 Likes, 56 Comments - Brand (@handle) on Instagram: "caption"'.

    The @handle is the account's real name and can be compared with the Targets cell. Some posts
    carry only the DISPLAY name — 'Eucerin Malaysia on Instagram: …' — which is not a handle at all
    (@eucerin_my displays as "Eucerin Malaysia"), so it comes back with is_handle False and must
    never be used to reject a post.
    """
    if platform not in ("Instagram", "Threads", "TikTok"):
        return None, False
    # TikTok's og:* carry the display name and the caption; the account's @handle sits in the plain
    # description: 'TikTok video from NAME (@handle): "caption"'.
    for prop in ("og:title", "twitter:title", "og:description") + (("description",) if platform == "TikTok" else ()):
        v = _meta(page, prop) or ""
        m = _OWNER_AT.search(v)
        if m:
            return m.group(1).lower(), True
        m = _OWNER_PREFIX.search(v)
        if m:
            return re.sub(r"[^a-z0-9_.]", "", m.group(1).lower()), False
    return None, False


def _landed_handle(url: str) -> Optional[str]:
    """
    The handle the browser actually ended up on.

    Instagram redirects an old profile path to the account's current one, so a renamed doctor is
    still reachable by the handle in the sheet - but every post then sits under the NEW handle and
    the per-post owner check reads the whole grid as somebody else's. Run 35411935644 threw away
    all of @drjaynelim_'s posts that way, because the Targets row still said jaynelim_.
    """
    seg = _PROFILE_PATH.match(urlsplit(url).path or "")
    if not seg:
        return None
    h = seg.group(1)
    return None if h.lower() in _NOT_A_HANDLE else h


def _handles_match(a: Optional[str], b: Optional[str]) -> bool:
    norm = lambda s: re.sub(r"[._]", "", (s or "").lower())
    return bool(a and b) and norm(a) == norm(b)


_OFF_ACCOUNT = re.compile(r"different account: post is by @([A-Za-z0-9_.]+)")


def _drift_note(posts: List["Post"], handle: str) -> Optional[str]:
    """
    A stale handle on a platform that does not redirect looks like this: the profile opens, but
    most of what the grid offers belongs to one other account.

    A doctor sharing a clinic's post is the ordinary case and must not be reported - across the
    18-19 Sep sweep that ran at one or two of six posts. Half the grid, all pointing at the same
    account, is a different shape, and that is what this reports. It reports; it never reassigns.
    """
    if not posts:
        return None
    owners: Dict[str, int] = {}
    for post in posts:
        if not getattr(post, "not_owned", False):
            continue
        for err in post.errors:
            m = _OFF_ACCOUNT.search(err)
            if m:
                owners[m.group(1)] = owners.get(m.group(1), 0) + 1
                break
    if not owners:
        return None
    top, n = max(owners.items(), key=lambda kv: kv[1])
    if n * 2 < len(posts):
        return None
    return (f"{n} of {len(posts)} posts on @{handle}'s grid belong to @{top} — "
            f"check whether the Targets row should read @{top}")


def _dismiss_dialogs(page: Page) -> None:
    for sel in DISMISS_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.is_visible(timeout=600):
                loc.click(timeout=1500)
                page.wait_for_timeout(400)
        except Exception:
            pass
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass


_TIKTOK_LOGIN_DIALOG = "[data-e2e='login-modal'], #loginContainer"


def _tiktok_login_dialog_up(page: Page) -> bool:
    """TikTok's "Log in to TikTok" dialog is over the video. A signed-in page never shows it."""
    try:
        return page.locator(_TIKTOK_LOGIN_DIALOG).first.is_visible()
    except Exception:
        return False


_WALL_URL_PARTS = ("/login", "login.php", "/accounts/login", "/r.php", "/checkpoint")

# What a platform puts on the page instead of the post when it wants a session. Facebook's
# newer gate carries no password box at all — it offers "Continue as <name>" over a
# "Create new account" link — so a password field alone does not recognise a wall, and a
# wall that goes unrecognised is screenshotted and reviewed as if it were the post.
_WALL_MARKERS = (
    "log in to facebook",
    "log into facebook",
    "explore the things you love",
    "use another profile",
    "create new account",
    "log in to see photos",
    "sign up to see photos",
    "log in or sign up to view",
    "see more on facebook",
    "log in to continue",
    "log in to tiktok",
    "verify to continue",
)

# A gate page carries almost nothing. A profile or post page carries captions, comments and
# chrome, and can mention "Create new account" in its own footer without being a wall, so the
# wording above only decides a page that has little else on it.
_WALL_MAX_TEXT = 1500


# The post itself, rather than whatever the viewport happens to hold. A post page also renders
# the thread around it — reposts, replies, suggested content — and that changes between loads,
# so a viewport shot feeds the reviewer a different picture each run and the verdict moves with
# it. Run 35235876472 read a neighbouring perfume promotion off a Threads page and called the
# post Risky; an hour later the same URL came back Acceptable.
# Ordered narrowest first. The last entry on each platform is a wide container rather than the
# post itself: still far better than the viewport, because it excludes the site header, the
# sidebar and the "suggested for you" rail, and the run log names which one matched so a
# selector that has gone stale is visible rather than silent.
# Narrow: a container that holds exactly one post.
_POST_ELEMENT_SELECTORS = {
    "Instagram": ("article", "main article", "[role='dialog'] article"),
    "Facebook": ("[role='article']", "div[data-ad-preview='message']"),
    "Threads": ("div[data-pressable-container='true']", "[role='article']", "article"),
    # Measured on a runner, 5 Oct 2026: a video page has #main-content-video_detail, 1016x1600 at x=264,
    # which leaves out the left rail (the logged-in account's own navigation).
    "TikTok": ("#main-content-video_detail", "[class*='DivVideoDetailContainer']"),
}
# Wide: the page's main column. Not the post, but it excludes the site header, the sidebar and
# the suggested rail, so it beats the viewport when nothing narrower can be identified.
_CONTAINER_FALLBACKS = {
    "Instagram": ("main[role='main']", "main"),
    "Facebook": ("[role='main']",),
    "Threads": ("[role='main']",),
    "TikTok": ("main",),
}
# The post's own id, read off the URL we asked for. A Threads page renders the whole thread as
# pressable containers and .first is whichever rendered first, not necessarily the post we came
# for - which is how one URL came back describing three different captions across three runs.
_POST_ID_PATTERNS = (
    re.compile(r"/post/([A-Za-z0-9_-]{5,})"),              # Threads
    re.compile(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]{5,})"),  # Instagram
    re.compile(r"/(?:video|photo)/(\d{10,})"),              # TikTok
    re.compile(r"/posts/(pfbid[A-Za-z0-9]+)"),             # Facebook
    re.compile(r"[?&]story_fbid=(\d+)"),                   # Facebook, older permalinks
)
# Instagram laid its post out after the old 800ms probe had already given up, so every post
# fell back to the viewport. The probe now waits about as long as a slow render takes; the
# cost is bounded by the pacing wait that follows each post anyway.
_ELEMENT_PROBE_MS = 2500
# Element shots are uncapped by the viewport, and a long thread makes an image the reviewer is
# charged for by the pixel. Past this height the shot is clipped from the top of the post.
_MAX_SHOT_PX = 2400


def _post_id(url: str) -> str:
    parts = urlsplit(url)
    hay = parts.path + ("?" + parts.query if parts.query else "")
    for pat in _POST_ID_PATTERNS:
        m = pat.search(hay)
        if m:
            return m.group(1)
    return ""


def _usable_box(loc) -> Optional[dict]:
    """The element's box, or None when it is invisible or collapsed to nothing."""
    box = loc.bounding_box()
    if not box or box["width"] < 200 or box["height"] < 120:
        return None
    return box


# Instagram, measured on a runner 23 Oct 2026 (tools/ig_dom_probe.py, three posts: a carousel, a reel, a single image):
# there is no <article> on a post page any more, so every selector in _POST_ELEMENT_SELECTORS missed and 76 of 77 shots
# were `main[role='main']` - the whole column, with the 'More posts from <account>' grid under the card (Wan: "make it on
# the post image ... not the page image"). The card is the <div> that holds the media and the caption: its parent also
# holds the 'More posts from' section, so it is the HIGHEST ancestor of the post's own <time> whose text does not.
_IG_CARD_JS = r"""() => {
  const t = document.querySelector('main time'); if (!t) return null;
  let n = t;
  while (n.parentElement && n.parentElement.tagName !== 'MAIN') {
    if (/more posts from|lagi siaran daripada/i.test(n.parentElement.innerText || '')) break;
    n = n.parentElement;
  }
  return n;
}"""


def _instagram_card(page: Page):
    """The post card of an Instagram post page as (element handle, box, label), or None. Refuses anything that is
    not card-shaped, so a layout change falls through to the older selectors instead of framing the wrong thing."""
    try:
        h = page.evaluate_handle(_IG_CARD_JS).as_element()
        if h is None:
            return None
        box = _usable_box(h)
        # The probe's cards were 673-815 px wide and 600 px tall; the whole column is 975+ wide and 1600+ tall.
        if not box or box["width"] < 300 or box["width"] > 1000 or box["height"] > 1000:
            return None
        return h, box, "instagram post card (ancestor of <time> below 'More posts from')"
    except Exception:
        return None


def _post_element(page: Page, platform: str, url: str = ""):
    """
    The locator, box and a label for the post's own container, or (None, None, "") to fall back
    to the viewport. Tried in order of how sure we are that it is the right post.
    """
    post_id = _post_id(url)
    if platform == "Instagram":
        card = _instagram_card(page)
        if card:
            return card
    narrow = _POST_ELEMENT_SELECTORS.get(platform, ())
    wide = _CONTAINER_FALLBACKS.get(platform, ())

    # 1. A narrow container that actually holds a link to this post. This is the only pass that
    #    proves we framed the post we asked for rather than a neighbour in the same thread.
    if post_id:
        link = page.locator(f'a[href*="{post_id}"]')
        for i, sel in enumerate(narrow):
            try:
                loc = page.locator(sel).filter(has=link).first
                if not loc.is_visible(timeout=_ELEMENT_PROBE_MS if i == 0 else 500):
                    continue
                box = _usable_box(loc)
                if box:
                    return loc, box, f"{sel} anchored to {post_id}"
            except Exception:
                continue

    # 2. Without an id there is nothing to anchor to, so the first narrow container is the best
    #    available guess. With an id, an unanchored guess is worse than useless: it can frame a
    #    different account's post and file the verdict under this URL. In that case skip to the
    #    wide container, which at least contains the right post.
    # A TikTok video page is one post and its container holds no link back to itself, so there is nothing to
    # anchor to: the first narrow container is the right one (measured 5 Oct 2026: anchoring found nothing and
    # the shot fell back to the viewport, which carries the logged-in account's own navigation rail).
    if not post_id or platform == "TikTok":
        for i, sel in enumerate(narrow):
            try:
                loc = page.locator(sel).first
                if not loc.is_visible(timeout=_ELEMENT_PROBE_MS if i == 0 else 500):
                    continue
                box = _usable_box(loc)
                if box:
                    return loc, box, sel
            except Exception:
                continue

    # 3. The main column.
    for sel in wide:
        try:
            loc = page.locator(sel).first
            if not loc.is_visible(timeout=500):
                continue
            box = _usable_box(loc)
            if box:
                label = sel if not post_id else f"{sel} (could not anchor to {post_id})"
                return loc, box, label
        except Exception:
            continue
    return None, None, ""


def _save_screenshot(page: Page, post: "Post", brand: str, platform: str, url: str, out_dir: str) -> None:
    fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_{platform}_{urlsplit(url).path}".lower()).strip("_")[:90]
    path = os.path.join(out_dir, f"{fname}.png")
    loc, box, sel = _post_element(page, platform, url)
    try:
        if loc is not None and box["height"] <= _MAX_SHOT_PX:
            loc.screenshot(path=path, type="png")
            log.info("[%s/%s] screenshot: post element %s (%.0fx%.0f)",
                     brand, platform, sel, box["width"], box["height"])
        elif loc is not None:
            page.screenshot(path=path, type="png",
                            clip={"x": box["x"], "y": box["y"],
                                  "width": box["width"], "height": float(_MAX_SHOT_PX)})
            log.info("[%s/%s] screenshot: post element %s clipped to %dpx of %.0f",
                     brand, platform, sel, _MAX_SHOT_PX, box["height"])
        else:
            page.screenshot(path=path, full_page=False, type="png")
            log.info("[%s/%s] screenshot: viewport (no post element matched)", brand, platform)
        post.screenshot_path = path
    except Exception as e:
        # An element shot can still fail on a detached node; the viewport is better than nothing.
        try:
            page.screenshot(path=path, full_page=False, type="png")
            post.screenshot_path = path
            log.info("[%s/%s] screenshot: viewport after element shot failed (%s)", brand, platform, e)
        except Exception as e2:
            post.errors.append(f"screenshot failed: {e2}")


def _has_post_content(page: Page) -> bool:
    try:
        return page.locator("article, [role='article'], div[data-pressable-container], "
                            "[data-e2e='video-desc'], #main-content-video_detail").count() > 0
    except Exception:
        return False


# TikTok answers a removed, private or logged-out-restricted video with a placeholder that still carries the
# video container, so _has_post_content() is true and the wall check above waves it through. The screenshot of
# that placeholder then reached the reviewer, which correctly found nothing wrong with a page that says nothing:
# an "Acceptable" on a video nobody saw (5 Oct 2026, a dr_ingky link). It is a post that could not be read.
_UNAVAILABLE_MARKERS = (
    "video currently unavailable",
    "this video is unavailable",
    "video isn't available",
    "video is not available",
    "this content isn't available",
    "couldn't find this account",
)


def _is_unavailable(page: Page) -> bool:
    try:
        body = (page.locator("body").inner_text(timeout=1500) or "").lower()
    except Exception:
        return False
    return any(m in body for m in _UNAVAILABLE_MARKERS)


def _is_login_wall(page: Page) -> bool:
    url = page.url.lower()
    if any(part in url for part in _WALL_URL_PARTS):
        return True
    # Everything below is a wall only when the post is not on the page behind it: a password
    # box, and a "create new account" link, can equally belong to a dismissible prompt
    # floating over a post that reads perfectly well.
    if _has_post_content(page):
        return False
    try:
        if page.locator("input[name='password'], input[type='password']").first.is_visible(timeout=800):
            return True
    except Exception:
        pass
    try:
        body = (page.locator("body").inner_text(timeout=1500) or "").strip()
    except Exception:
        return False
    if len(body) > _WALL_MAX_TEXT:
        return False
    low = body.lower()
    return any(marker in low for marker in _WALL_MARKERS)


def _meta(page: Page, prop: str) -> str:
    for sel in (f"meta[property='{prop}']", f"meta[name='{prop}']"):
        try:
            v = page.locator(sel).first.get_attribute("content", timeout=800)
            if v:
                return v.strip()
        except Exception:
            continue
    return ""


def _clean_caption(s: str) -> str:
    s = (s or "").strip()
    # Instagram og:description: '123 likes, 4 comments - brand on September 1, 2026: "caption"'
    m = re.match(r"^[\d,\.KM\s]*likes?,\s*[\d,\.KM\s]*comments?\s*-\s*[^:]{0,80}:\s*[\"“](.*)[\"”]\s*$", s, re.S)
    if m:
        return m.group(1).strip()
    m = re.match(r"^[^:]{0,80}\son\s(?:Instagram|Threads):\s*[\"“](.*)[\"”]\s*$", s, re.S)
    if m:
        return m.group(1).strip()
    # TikTok: '74 Likes,20 Comments.TikTok video from NAME (@handle): "caption".sound name'
    m = re.match(r"^(?:[\d,.KM\s]*Likes?,[\d,.KM\s]*Comments?\.)?TikTok video from [^:]{0,160}:\s*[\"“](.*)[\"”]\.[^\"”]*$", s, re.S)
    if m:
        return m.group(1).strip()
    return s


def _extract_text(page: Page, platform: str) -> str:
    chunks: List[str] = []
    for prop in ("og:description", "description", "og:title", "twitter:description"):
        v = _clean_caption(_meta(page, prop))
        if v and v not in chunks:
            chunks.append(v)
    # visible caption blocks
    selectors = {
        "Instagram": ["article h1", "article div[role='button'] span", "article ul li span", "h1"],
        "Facebook": ["div[data-ad-preview='message']", "div[data-ad-comet-preview='message']", "div[dir='auto']", "[role='article'] div[dir='auto']"],
        "Threads": ["div[data-pressable-container] span", "article span", "div[dir='auto']"],
        "TikTok": ["[data-e2e='video-desc']", "[data-e2e='browse-video-desc']", "h1"],
    }.get(platform, ["article", "main"])
    for sel in selectors:
        try:
            texts = page.locator(sel).all_inner_texts()
        except Exception:
            continue
        for t in texts[:40]:
            t = t.strip()
            if len(t) >= 15 and t not in chunks:
                chunks.append(t)
        if sum(len(c) for c in chunks) > 6000:
            break
    # image alt text often carries on-image copy (Instagram auto-alt or brand-set)
    try:
        for alt in page.locator("article img[alt], main img[alt]").evaluate_all("els => els.map(e => e.alt)")[:10]:
            alt = (alt or "").strip()
            if len(alt) > 25 and alt not in chunks and not alt.lower().startswith("photo by"):
                chunks.append("[image alt] " + alt)
    except Exception:
        pass
    text = "\n".join(chunks)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:12000]


def _extract_date(page: Page) -> Optional[str]:
    try:
        dt = page.locator("time[datetime]").first.get_attribute("datetime", timeout=800)
        if dt:
            return dateparser.parse(dt).date().isoformat()
    except Exception:
        pass
    for prop in ("article:published_time", "og:updated_time"):
        v = _meta(page, prop)
        if v:
            try:
                return dateparser.parse(v).date().isoformat()
            except Exception:
                continue
    return None


def _wait_for_posts(page: Page, patterns: List[str], timeout_ms: int = 15000) -> bool:
    """Wait until at least one anchor matching a post pattern is in the DOM. Instagram and
    Threads render the grid well after domcontentloaded, so harvesting too early finds nothing."""
    sel = ", ".join(f'a[href*="{p}"]' for p in patterns if "=" not in p) or "a[href]"
    try:
        page.wait_for_selector(sel, timeout=timeout_ms, state="attached")
        return True
    except PWTimeout:
        return False


def _diagnose_empty(page: Page, out_dir: str, tag: str) -> str:
    """No post links: save the profile page so the cause is visible next time, and return a hint."""
    hint = ""
    try:
        body = (page.locator("body").inner_text(timeout=3000) or "")[:400].replace("\n", " ")
    except Exception:
        body = ""
    low = body.lower()
    if "log in" in low or "sign up" in low:
        hint = "page shows a login prompt"
    elif "sorry, this page isn" in low or "page isn't available" in low:
        hint = "profile not available (handle wrong or region-blocked)"
    elif "something went wrong" in low or "try again later" in low:
        hint = "platform soft-block, try again later or slow the run down"
    elif re.search(r"\b(account|profile) is private\b", low):
        # The platform's own sentence. The bare word matched a bio ("private practice", "private clinic"),
        # and that account was then reported as private (audit 15 Nov 2026).
        hint = "profile is private to this account"
    elif re.search(r"no (posts|threads|replies) yet|hasn.t posted|nothing here yet", low):
        hint = "profile has no posts yet"
    try:
        path = os.path.join(out_dir, f"EMPTY_{re.sub(r'[^a-z0-9]+', '_', tag.lower())}.png")
        page.screenshot(path=path, full_page=False, type="png")
        hint = (hint + "; " if hint else "") + f"profile screenshot saved as {os.path.basename(path)}"
    except Exception:
        pass
    return hint


def _owned_by(url: str, platform: str, handle: str) -> bool:
    """
    A brand profile page also links to reposts, quoted posts and commenters' posts. Those are other
    people's content, not the brand's advertising, so they must not become complaints against it.
    """
    if not handle:
        return True
    h = re.escape(handle.strip().lstrip("@"))
    path = urlsplit(url).path.lower()
    if platform == "Threads":
        return bool(re.match(rf"^/@{h}/post/", path, re.I))
    if platform == "Facebook":
        if re.search(r"/(story\.php|permalink\.php)", path, re.I):
            return True  # identity lives in the query string, checked by the profile we came from
        return bool(re.match(rf"^/{h}(/|$)", path, re.I))
    return True  # Instagram grid links carry no handle in the path


def _collect_links(page: Page, patterns: List[str], base: str, limit: int,
                   platform: str = "", handle: str = "", scroll_pause=None) -> List[str]:
    scroll_pause = scroll_pause or [1.5, 3.5]
    hrefs: List[str] = []
    # Six rounds fitted a limit of six. A larger limit needs proportionally more scrolling or the
    # grid never offers that many links and the setting silently does nothing; the loop also
    # ends on its own after three rounds that add nothing (the end of the feed).
    rounds = max(6, int(limit) // 2 + 4)
    stale = 0
    for _ in range(rounds):  # scroll to load more rows
        before = len(hrefs)
        try:
            found = page.locator("a[href]").evaluate_all("els => els.map(e => e.getAttribute('href'))")
        except Exception:
            found = []
        for h in found:
            if not h:
                continue
            if any(p in h for p in patterns):
                full = urljoin(base, h)
                c = canonical_url(full)
                if c not in [canonical_url(x) for x in hrefs]:
                    hrefs.append(full)
        if len(hrefs) >= limit * 2:
            break
        stale = stale + 1 if len(hrefs) == before else 0
        if stale >= 3:
            break
        try:
            page.mouse.wheel(0, random.randint(1200, 2000))
            page.wait_for_timeout(int(_pace(scroll_pause) * 1000) or 1500)
        except Exception:
            break
    # de-noise: drop profile-level anchors, other people's posts, and duplicate sub-views
    out: List[str] = []
    seen_clean = set()
    for h in hrefs:
        if re.search(r"/(explore|accounts|login|hashtag|reels/audio|comments?)/", h, re.I):
            continue
        if "facebook.com" in h and re.search(r"/(photos/a\.|groups/)", h):
            continue
        if not _owned_by(h, platform, handle):
            continue
        c = clean_post_url(h)
        key = canonical_url(c)
        if key in seen_clean:
            continue
        seen_clean.add(key)
        out.append(c)
    return out[:limit]


# ---------------------------------------------------------------------------
# main entry
# ---------------------------------------------------------------------------
class Scraper:
    def __init__(self, cfg: dict, out_dir: str, tiktok_session: bool = False):
        self.cfg = cfg
        self.run_cfg = cfg.get("run", {})
        self.platforms: Dict[str, dict] = cfg.get("platforms", {})
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self._storage_state_path = self._materialise_storage_state()
        if tiktok_session:
            self._storage_state_path = self._with_tiktok_cookies(self._storage_state_path)
        # Canonical URLs main.py already has in the sheet / Reviewed ledger. main.py replaces this
        # with its live set, which grows as the run files posts.
        self.known_urls: set = set()
        # Set by scrape(): True once the run budget is spent. Checked between posts so a target
        # with dozens of posts ends cleanly instead of being killed by the job timeout with its
        # work unsaved (run 68 lost a 40-minute target that way).
        self.should_stop: Optional[Callable[[], bool]] = None
        # platform -> why, once a recorded session turns out to be signed out (see _session_signed_out).
        self.session_lost: Dict[str, str] = {}
        # platform -> why it is being read with no login (run.instagram_source: auto). Not an error: the run goes
        # on with the newest posts, and says so.
        self.public_mode: Dict[str, str] = {}
        self._recorded_ig_session: Optional[bool] = None
        # Apify is the MAIN reader of Instagram, Playwright the fallback (apify_reader.py). Set by iter_run once the plan is known.
        self.apify: Optional[ApifyFeed] = None

    def _report_session_age(self, raw: bytes) -> None:
        """
        A recorded session dies quietly: the run still works, every profile just hits a wall and
        reports 0 posts, which reads like the brands went quiet. Say it plainly up front instead.
        """
        try:
            state = json.loads(raw)
        except Exception:
            return
        now = time.time()
        live, expired, per_site = 0, 0, {}
        for c in state.get("cookies", []) or []:
            exp = c.get("expires")
            domain = str(c.get("domain", "")).lstrip(".").replace("www.", "")
            # By family, not by exact host: Threads keeps its login on threads.com, and matching "threads.net" alone
            # made every run warn that Threads was never logged in.
            site = next((name for name, word in (("facebook.com", "facebook."), ("instagram.com", "instagram."),
                                                 ("threads", "threads."), ("tiktok.com", "tiktok.")) if word in domain), None)
            # -1 is a session cookie: it has no expiry to check, so it is not evidence either way.
            if exp is None or exp <= 0:
                continue
            if exp > now:
                live += 1
                if site:
                    per_site[site] = max(per_site.get(site, 0.0), float(exp))
            else:
                expired += 1
        if not live and expired:
            log.warning("browser session has expired (%d cookies, none still valid) - "
                        "expect login walls on every platform; re-record it (GUIDE section 4)", expired)
            return
        for site, exp in sorted(per_site.items()):
            days = (exp - now) / 86400.0
            if days < 7:
                log.warning("browser session for %s expires in %.1f day(s) - re-record it soon", site, days)
            else:
                log.info("browser session for %s valid for %.0f more day(s)", site, days)
        # Facebook needs no login when it is read through the Ad Library, so its absence is not worth a warning.
        fb_login_used = str((getattr(self, "run_cfg", None) or {}).get("facebook_source", "ads")).lower() != "ads"
        missing = [s for s in (("facebook.com",) if fb_login_used else ()) + ("instagram.com", "threads") if s not in per_site]
        if missing:
            log.warning("browser session carries no dated cookie for %s - that platform was "
                        "probably not logged in when the session was recorded", ", ".join(missing))

    def _materialise_storage_state(self) -> Optional[str]:
        # 1. an explicit path, 2. storage_state.json sitting next to this file (the Windows
        # case, so no .env line is needed), 3. base64 in the environment (the CI case).
        p = env_str("PW_STORAGE_STATE_PATH")
        if p and os.path.exists(p):
            log.info("using browser session from %s", p)
            self._report_session_age(open(p, "rb").read())
            return p
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "storage_state.json")
        if os.path.exists(here):
            log.info("using browser session from %s", here)
            self._report_session_age(open(here, "rb").read())
            return here
        b64 = env_str("PW_STORAGE_STATE_B64")
        ig_b64 = env_str("PW_STORAGE_STATE_IG_B64")
        if ig_b64:
            from session_state import combined_b64
            b64 = combined_b64(b64, ig_b64) or b64
            log.info("Instagram login taken from PW_STORAGE_STATE_IG_B64, laid over the main saved session")
        if b64:
            try:
                raw = base64.b64decode(b64)
                # A GitHub secret stops at 48 KB and a recorded session can exceed that once
                # Facebook is in it, so a gzipped state is accepted too (about 10x smaller).
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                json.loads(raw)  # validate
                self._report_session_age(raw)
                fd, path = tempfile.mkstemp(prefix="pw_state_", suffix=".json")
                with os.fdopen(fd, "wb") as f:
                    f.write(raw)
                log.info("using browser session from PW_STORAGE_STATE_B64")
                return path
            except Exception as e:
                log.warning("PW_STORAGE_STATE_B64 invalid, ignoring: %s", e)
        log.info("no browser session found; logged-out browsing (expect login walls)")
        return None

    @staticmethod
    def _with_tiktok_cookies(path: Optional[str]) -> Optional[str]:
        """
        TikTok link review only: add the TikTok cookies of PW_STORAGE_STATE_SHOP_B64 to the browser
        state. They are kept out of every other run on purpose, so an Instagram sweep never carries a
        TikTok login. Only tiktok.* cookies are taken; the secret was already stripped of seller / ads
        cookies when it was built (tools/cookies_to_state.py).
        """
        b64 = env_str("PW_STORAGE_STATE_SHOP_B64")
        if not b64:
            log.warning("TikTok link review has no PW_STORAGE_STATE_SHOP_B64; TikTok will be read logged out")
            return path
        try:
            raw = base64.b64decode(b64)
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            shop = json.loads(raw)
            cookies = [c for c in (shop.get("cookies") or []) if "tiktok" in str(c.get("domain", "")).lower()]
            state = {"cookies": [], "origins": []}
            if path:
                with open(path, "rb") as f:
                    state = json.load(f)
            state["cookies"] = list(state.get("cookies") or []) + cookies
            fd, out = tempfile.mkstemp(prefix="pw_state_tt_", suffix=".json")
            with os.fdopen(fd, "w") as f:
                json.dump(state, f)
            log.info("TikTok session: %d tiktok cookie(s) added to the browser state", len(cookies))
            return out
        except Exception as e:
            log.warning("PW_STORAGE_STATE_SHOP_B64 unusable (%s); TikTok will be read logged out", type(e).__name__)
            return path

    def _instagram_login_recorded(self) -> bool:
        """True when the saved session holds an Instagram login at all."""
        if not self._storage_state_path:
            return False
        if self._recorded_ig_session is None:
            try:
                with open(self._storage_state_path, "r", encoding="utf-8") as f:
                    state = json.load(f)
                self._recorded_ig_session = any(
                    c.get("name") == "sessionid" and c.get("value") and "instagram.com" in str(c.get("domain", ""))
                    for c in state.get("cookies", []) or [])
            except Exception:
                self._recorded_ig_session = False
        return bool(self._recorded_ig_session)

    def _instagram_source(self) -> str:
        return str(self.run_cfg.get("instagram_source", "auto")).lower()

    def _instagram_known(self, handle: str, url: str) -> bool:
        """Is this Instagram post already in the sheet or the ledger, under any of the addresses it can have?"""
        code = instagram_code(url)
        return bool(code) and any(f in self.known_urls for f in instagram_known_forms(handle, code))

    def _session_signed_out(self, ctx: BrowserContext, platform: str) -> Optional[str]:
        """
        Say so when Instagram has signed the recorded session out, instead of sweeping without it.

        A signed-out Instagram still answers: a profile grid offers its newest 12 posts and then a
        login prompt, so the target reads "posts=12 ok", nothing looks wrong, and a 350-deep sweep
        quietly becomes a 12-deep one for every account (14 Nov 2026: the session recorded with 342
        days left on its cookies was signed out by Instagram between two runs; the next run reported
        dr.waninuuha as 12 posts, ok, where the one before had read 350). The cookie's expiry date
        cannot show this. What does: Instagram clears `sessionid` in the browser the moment it
        rejects it, so a state that was recorded with one and a context that no longer holds one
        after a page load is a session that has ended.

        Only ever true for a session that was recorded signed in, so a deliberately logged-out
        setup (no storage state, or one without Instagram in it) behaves exactly as before.
        """
        if platform != "Instagram" or not self._instagram_login_recorded():
            return None
        try:
            alive = any(c.get("name") == "sessionid" and c.get("value")
                        for c in ctx.cookies("https://www.instagram.com/"))
        except Exception:
            return None   # cannot tell is not evidence of a dead session
        if alive:
            return None
        return ("Instagram signed the recorded session out - not swept (a signed-out grid shows only its "
                "newest 12 posts). Record the session again (GUIDE section 4) and update PW_STORAGE_STATE_B64")

    def _context(self, browser: Browser, use_storage: bool = True, block_media: bool = True, scale: int = 1,
                 viewport: Optional[dict] = None) -> BrowserContext:
        kwargs = dict(
            viewport=viewport or {"width": 1280, "height": 1600},
            device_scale_factor=scale,
            locale=self.run_cfg.get("locale", "en-MY"),
            timezone_id=self.run_cfg.get("timezone", "Asia/Kuala_Lumpur"),
            user_agent=self.run_cfg.get("user_agent"),
        )
        if use_storage and self._storage_state_path:
            kwargs["storage_state"] = self._storage_state_path
        ctx = browser.new_context(**kwargs)
        ctx.set_default_timeout(20000)
        # Block heavy media to keep runs fast; images are still needed for screenshots so only video/fonts.
        # Not in the Ad Library: a blocked video is drawn there as "Sorry, we're having trouble playing this
        # video", and that sentence would sit in the middle of the evidence picture.
        if block_media:
            ctx.route(re.compile(r".*\.(mp4|webm|m3u8|woff2?)(\?.*)?$"), lambda route: route.abort())
        return ctx

    # TikTok has told this run that its embed player is limited; it is not asked again until the next run.
    tiktok_player_limited = False

    def _tiktok_picture(self, ctx: BrowserContext, page: Page, post: "Post", brand: str, url: str) -> bool:
        """
        The evidence picture of the TikTok video open in `page`. True when a usable one was taken.

        In order: the cover picture the page itself names (tiktok_picture.py), TikTok's embed player, and the page as
        it stands. The page as it stands is kept only when it shows the video: a blank page, or TikTok's login
        dialog over the video, is not evidence of anything and is never stored. The row then says so.
        """
        if self._tiktok_cover_shot(ctx, page, post, brand, url) or self._tiktok_embed_shot(ctx, post, brand, url):
            return True
        _save_screenshot(page, post, brand, "TikTok", url, self.out_dir)
        why = ""
        if not post.screenshot_path:
            why = "the page could not be photographed"
        elif _tiktok_login_dialog_up(page):
            why = "TikTok's login box covered the video"
        elif looks_blank(post.screenshot_path):
            why = "the video did not load"
        if not why:
            return True
        post.screenshot_path = None
        post.picture_missing = True
        post.notes.append(f"no usable screenshot ({why}): take one by hand before filing")
        log.warning("[%s/TikTok] no usable picture of %s: %s", brand, post.url or url, why)
        return False

    def _tiktok_cover_shot(self, ctx: BrowserContext, page: Page, post: "Post", brand: str, url: str) -> bool:
        """The cover picture, account and caption the open video page carries, drawn on one plain sheet."""
        vid = re.search(r"/(?:video|photo)/(\d{10,})", post.url or url)
        if not vid:
            return False
        fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_TikTok_{urlsplit(url).path}".lower()).strip("_")[:90]
        path = os.path.join(self.out_dir, f"{fname}.png")
        sheet = None
        try:
            cover = cover_from_state(page.evaluate(STATE_JS), vid.group(1))
            if not cover:
                log.info("[%s/TikTok] the video page names no cover picture", brand)
                return False
            data = []
            for choices in cover["images"]:
                for u in choices:
                    r = ctx.request.get(u, timeout=20000)
                    if r.ok and is_picture(r.body()):
                        data.append(r.body())
                        break
            if not data:
                log.info("[%s/TikTok] the cover picture could not be read", brand)
                return False
            now_my = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M (Malaysia time)")
            sheet = ctx.new_page()
            sheet.set_content(card_html(cover, data, post.url or url, _tiktok_date(post.url or url) or "", now_my),
                              wait_until="load")
            sheet.locator("#card").screenshot(path=path, type="png")
        except Exception as e:
            log.info("[%s/TikTok] cover picture not taken (%s)", brand, type(e).__name__)
            return False
        finally:
            if sheet is not None:
                try:
                    sheet.close()
                except Exception:
                    pass
        post.screenshot_path = path
        post.notes.append(f"screenshot is {len(data)} of the photo post's {cover['slides']} picture(s) and its caption, from its "
                          "TikTok page" if cover["slides"] else
                          "screenshot is the video's cover picture and caption from its TikTok page; wording that only "
                          "appears later in the video is not in it")
        log.info("[%s/TikTok] screenshot: the video page's own cover picture", brand)
        return True

    def _tiktok_embed_shot(self, ctx: BrowserContext, post: "Post", brand: str, url: str) -> bool:
        """
        Screenshot a TikTok video from TikTok's own embed player. True when the picture was taken.

        A logged-out video page shows the video and its caption, and about three seconds after it loads TikTok lays
        a "Log in to TikTok" dialog over the middle of the video (14 Nov 2026: rows 7338-7340 carry it, and the
        reviewer was judging a half-covered picture). The dialog's Skip leads to a date-of-birth form, which nothing
        here fills in, and taking the picture early loses the race on a runner (1 clean of 5, run 43592998221).
        TikTok's embed player (tiktok.com/embed/v2/<id>, the widget any website may show) plays the same video with
        no dialog: the account's name and handle, and the video's cover frame. It carries no caption; the caption
        is the post's text, read from the video page as before. Nothing on either page is pressed, hidden or
        altered. Second choice since 25 Dec 2026 (see _tiktok_picture): TikTok limits this player.
        """
        vid = re.search(r"/(?:video|photo)/(\d{10,})", post.url or url)
        if self.tiktok_player_limited:
            return False
        browser = ctx.browser
        if not vid or browser is None:
            return False
        fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_TikTok_{urlsplit(url).path}".lower()).strip("_")[:90]
        path = os.path.join(self.out_dir, f"{fname}.png")
        ectx = None
        try:
            # Its own small context, logged out by construction: the player is 325 px wide, so it is drawn at
            # twice the density to keep the words on the frame readable.
            ectx = browser.new_context(viewport={"width": 420, "height": 760}, device_scale_factor=2,
                                       locale=self.run_cfg.get("locale", "en-MY"),
                                       timezone_id=self.run_cfg.get("timezone", "Asia/Kuala_Lumpur"),
                                       user_agent=self.run_cfg.get("user_agent"))
            ectx.set_default_timeout(20000)
            ectx.route(re.compile(r".*\.(mp4|webm|m3u8|woff2?)(\?.*)?$"), lambda route: route.abort())
            ep = ectx.new_page()
            ep.goto(f"https://www.tiktok.com/embed/v2/{vid.group(1)}", wait_until="domcontentloaded", timeout=30000)
            ep.wait_for_function(
                "() => { const i = document.querySelector(\"#embed-v3 img[class*='CoverImage']\");"
                " return (!!i && i.complete && i.naturalWidth > 0) || !!document.querySelector('#rate-limit-title'); }",
                timeout=12000)
            if ep.locator("#rate-limit-title").count():
                self.tiktok_player_limited = True
                log.warning("[%s/TikTok] TikTok is limiting its embed player; not asked again in this run", brand)
                return False
            ep.wait_for_timeout(500)
            ep.locator("#embed-v3").first.screenshot(path=path, type="png")
        except Exception as e:
            log.info("[%s/TikTok] embed player not readable for the screenshot (%s)", brand, type(e).__name__)
            return False
        finally:
            if ectx is not None:
                try:
                    ectx.close()
                except Exception:
                    pass
        post.screenshot_path = path
        # Said on the row itself: whoever files it should know what the picture does and does not show.
        post.notes.append("screenshot is the video's cover frame from TikTok's embed player; wording that only "
                          "appears later in the video is not in it")
        log.info("[%s/TikTok] screenshot: TikTok embed player (the video page shows a login dialog to a "
                 "logged-out visitor)", brand)
        return True

    def run(self, brands: List[dict], platform_filter: Optional[str] = None,
            brand_filter: Optional[str] = None) -> List[TargetResult]:
        """Every target, scraped before the first one is looked at. See iter_run."""
        return list(self.iter_run(brands, platform_filter=platform_filter, brand_filter=brand_filter))

    def plan(self, brands: List[dict], platform_filter: Optional[str] = None,
             brand_filter: Optional[str] = None) -> List[Tuple[str, str, str]]:
        """Every (brand, platform, handle) this run intends to visit, in order."""
        out: List[Tuple[str, str, str]] = []
        for brand in brands:
            if brand_filter and brand["name"].lower() != brand_filter.lower():
                continue
            for platform, handle in (brand.get("handles") or {}).items():
                if platform_filter and platform.lower() != platform_filter.lower():
                    continue
                if platform not in self.platforms or not handle:
                    continue
                out.append((brand["name"], platform, str(handle)))
        return out

    def iter_run(self, brands: List[dict], platform_filter: Optional[str] = None,
                 brand_filter: Optional[str] = None,
                 should_stop: Optional[Callable[[], bool]] = None) -> Iterator[TargetResult]:
        """
        Yield each target the moment it is scraped, so the caller can review and file it before
        the next one starts. Run 35293333610 scraped 55 targets for three hours, was cut off by
        the job timeout with one target to go, and wrote nothing at all: the whole list was
        scraped before anything was reviewed, so the cancellation took the lot. Streaming means
        a run that is cut short keeps everything it had already finished.
        """
        targets = self.plan(brands, platform_filter, brand_filter)
        self.should_stop = should_stop
        done = 0
        self.apify = ApifyFeed.from_env([h for _n, p, h in targets if p == "Instagram"])
        if self.apify:
            log.info("Instagram is read through Apify first (%d account(s) in this run); Playwright is the fallback", len(self.apify.plan))
        with sync_playwright() as pw:
            launch_kwargs = dict(headless=bool(self.run_cfg.get("headless", True)),
                                 args=["--disable-blink-features=AutomationControlled"])
            # Use a system / pre-installed Chromium instead of the Playwright-managed one when asked
            # (VPS with distro Chromium, or a runner whose browser bundle does not match the pip version).
            chromium_path = env_str("PW_CHROMIUM_PATH")
            if chromium_path and os.path.exists(chromium_path):
                launch_kwargs["executable_path"] = chromium_path
            elif chromium_path:
                log.warning("PW_CHROMIUM_PATH points at %r which does not exist; using the bundled browser",
                            chromium_path)
            browser = pw.chromium.launch(**launch_kwargs)
            try:
                for name, platform, handle in targets:
                    # Checked before a target is started, never in the middle of one: a target
                    # abandoned halfway is the thing the job timeout already does badly.
                    if should_stop and should_stop():
                        log.warning("run budget reached; stopping before %s on %s (%d of %d done)",
                                    name, platform, done, len(targets))
                        return
                    if done:  # no wait before the very first profile
                        _pace(self.run_cfg.get("pause_between_profiles"), f"{name} on {platform}")
                    done += 1
                    yield self._scrape_target(browser, name, platform, handle)
            finally:
                browser.close()

    def _scrape_target(self, browser: Browser, brand: str, platform: str, handle: str) -> TargetResult:
        pcfg = self.platforms[platform]
        profile_url = pcfg["profile_url"].format(handle=handle)
        res = TargetResult(brand=brand, platform=platform, profile_url=profile_url)
        limit = int(self.run_cfg.get("max_posts_per_profile", 6))
        if platform in self.session_lost:
            # Already established this run: do not knock on the same closed door once per account.
            res.error = self.session_lost[platform]
            res.truncated = True     # not reached, so the next run with a working session walks it
            return res
        if platform == "Facebook" and str(self.run_cfg.get("facebook_source", "ads")).lower() == "ads":
            return self._scrape_facebook_ads(browser, brand, handle, res)
        if platform == "Instagram" and self.apify:
            served = self._scrape_instagram_apify(browser, brand, handle, res)
            if served is not None:
                return served
        if platform == "Instagram":
            src = self._instagram_source()
            if src == "embed" or (src == "auto" and (platform in self.public_mode or not self._instagram_login_recorded())):
                if platform not in self.public_mode:
                    self.public_mode[platform] = "no Instagram login is saved"
                    log.warning("Instagram: no saved login, so each account's newest posts are read through its public "
                                "embed (older posts need a login, GUIDE section 4)")
                return self._scrape_instagram_embed(browser, brand, handle, res)
        # Threads signs in with the Instagram login. Once Instagram has ended it, presenting it to Threads only costs
        # a wasted page load before the signed-out retry, so Threads is read as a visitor from the start.
        ctx = self._context(browser, use_storage=not (platform == "Threads" and "Instagram" in self.public_mode))
        page = ctx.new_page()
        t0 = time.time()
        try:
            log.info("[%s/%s] open %s", brand, platform, profile_url)
            page.goto(profile_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            _dismiss_dialogs(page)
            lost = self._session_signed_out(ctx, platform)
            if lost and self._instagram_source() == "auto":
                # The saved login has been ended. Rather than sweep nothing, read what any visitor may see.
                self.public_mode[platform] = "Instagram ended the saved login"
                log.warning("Instagram ended the saved login. From here each account's newest posts are read through its "
                            "public embed, with no login; older posts wait until the session is recorded again (GUIDE section 4)")
                return self._scrape_instagram_embed(browser, brand, handle, res)
            if lost:
                self.session_lost[platform] = lost
                res.error = lost
                res.truncated = True
                log.error("[%s/%s] %s", brand, platform, lost)
                return res
            landed = _landed_handle(page.url)
            if landed and not _handles_match(landed, handle):
                # The account answers to a different handle now. Its posts are still its own, so
                # judge them - but say so loudly, because the sheet is what needs correcting.
                res.renamed_to = landed
                log.warning("[%s/%s] profile redirects to @%s; reviewing as @%s. "
                            "Correct the Targets row to @%s.", brand, platform, landed, landed, landed)
                handle = landed
            if _is_login_wall(page):
                res.error = "login wall (provide PW_STORAGE_STATE_B64)"
                log.warning("[%s/%s] %s", brand, platform, res.error)
                return res
            page.wait_for_timeout(2500)
            if not _wait_for_posts(page, pcfg["post_link_patterns"]):
                log.info("[%s/%s] no post anchors after wait; scrolling anyway", brand, platform)
            links = _collect_links(page, pcfg["post_link_patterns"], profile_url, limit,
                                   platform=platform, handle=handle,
                                   scroll_pause=self.run_cfg.get("pause_after_scroll"))
            log.info("[%s/%s] %d post links", brand, platform, len(links))

            # Some platforms only render their feed with JavaScript. Where a plain-HTML mirror
            # exists (Facebook's mbasic), try it before giving up.
            for alt_tpl in (pcfg.get("profile_url_fallbacks") or []):
                if links:
                    break
                alt = alt_tpl.format(handle=handle)
                log.info("[%s/%s] retrying via %s", brand, platform, alt)
                try:
                    page.goto(alt, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(2000)
                    _dismiss_dialogs(page)
                    if _is_login_wall(page):
                        log.info("[%s/%s] fallback hit a login wall", brand, platform)
                        continue
                    links = _collect_links(page, pcfg["post_link_patterns"], alt, limit,
                                           platform=platform, handle=handle,
                                           scroll_pause=self.run_cfg.get("pause_after_scroll"))
                    log.info("[%s/%s] %d post links via fallback", brand, platform, len(links))
                except PWTimeout:
                    log.info("[%s/%s] fallback timed out", brand, platform)
                except Exception as e:
                    log.info("[%s/%s] fallback failed: %s", brand, platform, e)

            # A stale or challenged session is worse than no session at all: Facebook serves some
            # public pages to anonymous visitors while blocking a login it distrusts. Before giving
            # up, try the profile once more with no cookies.
            if not links and self._storage_state_path:
                log.info("[%s/%s] retrying signed out, with no stored session", brand, platform)
                clean = self._context(browser, use_storage=False)
                clean_page = None
                try:
                    clean_page = clean.new_page()
                    clean_page.goto(profile_url, wait_until="domcontentloaded", timeout=45000)
                    clean_page.wait_for_timeout(2500)
                    _dismiss_dialogs(clean_page)
                    links = _collect_links(clean_page, pcfg["post_link_patterns"], profile_url, limit,
                                           platform=platform, handle=handle,
                                           scroll_pause=self.run_cfg.get("pause_after_scroll"))
                    log.info("[%s/%s] %d post links signed out", brand, platform, len(links))
                except Exception as e:
                    log.info("[%s/%s] signed-out retry failed: %s", brand, platform, e)
                if links:
                    res.signed_out_view = True
                    # Keep browsing in the context that actually worked, posts included.
                    try:
                        ctx.close()
                    except Exception:
                        pass
                    ctx, page = clean, clean_page
                else:
                    try:
                        clean.close()
                    except Exception:
                        pass

            res.links_found = len(links)
            if not links:
                hint = _diagnose_empty(page, self.out_dir, f"{brand}_{platform}")
                res.error = "no post links found" + (f" — {hint}" if hint else " (layout change or restricted profile)")
                log.warning("[%s/%s] %s", brand, platform, res.error)
                if platform == "Instagram" and self._instagram_login_recorded():
                    # 26 Nov 2026 (run 45679734647): Instagram kept the session cookie but answered every profile with a
                    # login prompt from the 3rd account on, so 36 accounts were "swept" with nothing read, each one
                    # stamped as swept and the 70 minutes spent. The cookie check cannot see that. Three in a row can.
                    self._ig_prompt_streak = (getattr(self, "_ig_prompt_streak", 0) + 1) if hint == "page shows a login prompt" else 0
                    if self._ig_prompt_streak >= 3:
                        why = ("Instagram signed the saved login out (a login prompt on 3 profiles in a row) - not swept. "
                               "Record the session again (GUIDE section 4) and update PW_STORAGE_STATE_IG_B64")
                        self.session_lost[platform] = why
                        res.error = why
                        res.truncated = True
                        log.error("[%s/%s] %s", brand, platform, why)
            elif platform == "Instagram":
                self._ig_prompt_streak = 0
            # A post already in the sheet or the Reviewed ledger is never opened: opening it costs a
            # page load and 8-25 s of pacing to learn what main.py already knows. At 60 posts a
            # profile that is the difference between 19 targets a run and three.
            # And the grid is newest first, so once several dated posts in a row fall before the
            # window the rest are older still. Four, not one, because up to three pinned posts
            # sit at the top of an Instagram grid however old they are.
            min_date = str(self.run_cfg.get("min_post_date") or "")
            lookback = int(self.run_cfg.get("lookback_days", 0) or 0)
            opened = old_streak = off_account = 0
            # A first visit to a busy brand page is hundreds of unjudged posts: one account took 51 minutes
            # of a 100-minute run (Uriage, 14 Nov 2026) while a hundred others waited. With a cap, a visit
            # judges the newest N unjudged posts and moves on; the ledger remembers them, so the next
            # visit starts where this one stopped. 0 = no cap, the behaviour before 15 Nov 2026.
            max_open = int(self.run_cfg.get("max_new_posts_per_visit", 0) or 0)
            for link in links:
                url = clean_post_url(link)
                if canonical_url(url) in self.known_urls or (platform == "Instagram" and self._instagram_known(handle, url)):
                    res.posts.append(Post(brand=brand, platform=platform, url=url, known=True))
                    continue
                # Another account's post is never opened either, when the link itself names that account
                # (14 Nov 2026). A grid link reads /<owner>/p/<id>/, and a collab or shared post keeps its
                # real owner there, so _scrape_post rejected it from the URL alone - after a page load and
                # 8-25 s of pacing. It is never ledgered (it was never judged), so every pass paid again:
                # the 25 runs of 12-13 Nov opened 2,294 such posts, about 12 of their 34.6 hours, and
                # dr.waninuuha's Instagram alone (278 of 350 links are @nuuhabeauty's) ate a whole
                # 100-minute run on each pass before one of its own posts was reached. The verdict, the
                # wording main.py reports and _drift_note counts, and what is reviewed are all unchanged.
                off = _owner_from_url(url, platform) if platform == "Instagram" and handle else None
                if off and off not in _NOT_A_HANDLE and not _handles_match(off, handle):
                    res.posts.append(Post(brand=brand, platform=platform, url=url, not_owned=True, owner=off,
                                          errors=[f"different account: post is by @{off}, not @{handle} — not reviewed"]))
                    off_account += 1
                    continue
                stop = getattr(self, "should_stop", None)
                if stop and stop():
                    res.truncated = True
                    log.warning("[%s/%s] run budget reached after %d post(s) opened; the rest of this "
                                "profile is left for the next run", brand, platform, opened)
                    break
                if max_open and opened >= max_open:
                    res.capped = True
                    log.info("[%s/%s] %d new post(s) opened this visit (the cap); older unjudged posts wait "
                             "for the next visit", brand, platform, opened)
                    break
                if opened:  # no wait before the first post opened on a profile
                    _pace(self.run_cfg.get("pause_between_posts"), "the next post")
                post = self._scrape_post(ctx, brand, platform, link, handle=handle)
                res.posts.append(post)
                opened += 1
                if post.posted_at:
                    old_streak = 0 if date_allowed(post.posted_at, lookback, min_date) else old_streak + 1
                    if old_streak >= 4:
                        log.info("[%s/%s] four posts in a row before %s; the rest of the grid is older, stopping here",
                                 brand, platform, min_date or f"{lookback} days ago")
                        break
            if off_account:
                log.info("[%s/%s] %d link(s) name another account in the URL; not opened", brand, platform, off_account)
            if res.renamed_to is None:
                res.drift_note = _drift_note([p for p in res.posts if not p.known], handle)
                if res.drift_note:
                    log.warning("[%s/%s] %s", brand, platform, res.drift_note)
        except PWTimeout as e:
            res.error = f"timeout: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        except Exception as e:  # keep the run alive
            res.error = f"{type(e).__name__}: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        finally:
            try:
                ctx.close()
            except Exception:
                pass
        log.info("[%s/%s] done in %.1fs", brand, platform, time.time() - t0)
        return res

    def instagram_embed_listing(self, ctx: BrowserContext, handle: str, limit: int = 6):
        """
        The newest posts an Instagram account shows in its public embed, with no login.

        Returns (page, [(kind, code)], error). Each tile is pressed as a visitor would; the address the new tab
        asks for is read and the request stopped there, so nothing behind it is loaded.
        """
        asked: List[Tuple[str, str]] = []

        def on_route(route):
            m = _IG_POST_ADDRESS.match(route.request.url)
            if m and route.request.is_navigation_request():
                asked.append((m.group(1), m.group(2)))
                route.abort()
            else:
                route.continue_()

        ctx.route(_IG_POST_ADDRESS, on_route)
        page = ctx.new_page()
        page.goto(IG_EMBED_PROFILE.format(handle=handle), wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(3500)
        if "/accounts/login" in page.url.lower():
            return page, [], "Instagram asked for a login even for the public embed"
        tiles = int(page.evaluate(_IG_TILES_JS) or 0)
        if not tiles:
            return page, [], ("Instagram's public embed shows no posts for this account (the account does not allow "
                              "embedding, or has none), so it cannot be read without a login")
        codes: List[Tuple[str, str]] = []
        for i in range(min(tiles, limit)):
            before = len(asked)
            try:
                page.locator("a[data-kkm-tile='%d']" % i).click(timeout=5000)
            except Exception:
                continue
            for _ in range(25):
                if len(asked) > before:
                    break
                page.wait_for_timeout(200)
            for other in list(ctx.pages):
                if other is not page:
                    try:
                        other.close()
                    except Exception:
                        pass
            if len(asked) > before and asked[-1][1] not in [c for _k, c in codes]:
                codes.append(asked[-1])
            page.wait_for_timeout(400)
        if not codes:
            return page, [], "the public embed's posts would not open (layout change)"
        return page, codes, None

    def _scrape_instagram_embed(self, browser: Browser, brand: str, handle: str, res: TargetResult) -> TargetResult:
        """An Instagram target with no login: its newest posts, through the public embed. See the note above
        IG_EMBED_PROFILE."""
        platform = "Instagram"
        t0 = time.time()
        res.public_view = True
        res.profile_url = IG_EMBED_PROFILE.format(handle=handle)
        ctx = self._context(browser, use_storage=False)
        # A post's embed fills the width it is given, so it is drawn at the picture's own width, 1080, and the whole
        # page is photographed: picture, then caption. A carousel shows its first slide only (and a design that
        # runs one sentence across two slides is therefore cut at the slide's edge: that is the post, not the shot).
        post_ctx = self._context(browser, use_storage=False, viewport={"width": 1080, "height": 1350})
        try:
            log.info("[%s/%s] public embed of @%s (no login)", brand, platform, handle)
            _page, codes, err = self.instagram_embed_listing(ctx, handle)
            res.links_found = len(codes)
            if err:
                res.error = err
                log.warning("[%s/%s] %s", brand, platform, err)
                return res
            log.info("[%s/%s] %d newest post(s) in the public embed", brand, platform, len(codes))
            max_open = int(self.run_cfg.get("max_new_posts_per_visit", 0) or 0)
            opened = 0
            for _kind, code in codes:
                url = "https://www.instagram.com/%s/p/%s/" % (handle, code)
                if any(f in self.known_urls for f in instagram_known_forms(handle, code)):
                    res.posts.append(Post(brand=brand, platform=platform, url=url, known=True))
                    continue
                stop = getattr(self, "should_stop", None)
                if stop and stop():
                    res.truncated = True
                    log.warning("[%s/%s] run budget reached after %d post(s) opened; the rest is left for the next run", brand, platform, opened)
                    break
                if max_open and opened >= max_open:
                    res.capped = True
                    break
                if opened:
                    _pace([3, 7], "the next post")
                post = Post(brand=brand, platform=platform, url=url, posted_at=instagram_post_date(code))
                pg = post_ctx.new_page()
                try:
                    pg.goto(IG_EMBED_POST.format(code=code), wait_until="domcontentloaded", timeout=45000)
                    pg.wait_for_timeout(2500)
                    if "/accounts/login" in pg.url.lower():
                        post.errors.append("login wall on the post's public embed - not reviewed")
                        post.blocked = True
                    else:
                        cap = ""
                        try:
                            cap = pg.locator(".Caption").first.inner_text(timeout=3000)
                        except Exception:
                            pass
                        owner, text = parse_instagram_embed_caption(cap)
                        if not owner:
                            try:
                                owner = (pg.locator(".UsernameText, .HeaderText a, a.Username").first.inner_text(timeout=1500) or "").strip()
                            except Exception:
                                owner = ""
                        post.owner = owner or None
                        if owner and not _handles_match(owner, handle):
                            post.errors.append(f"different account: post is by @{owner}, not @{handle} — not reviewed")
                            post.not_owned = True
                        else:
                            if pg.locator("video").count():
                                post.url = "https://www.instagram.com/%s/reel/%s/" % (handle, code)
                            post.text = text
                            post.notes.append("read through Instagram's public embed, with no login (a carousel shows its first picture only)")
                            fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_instagram_{code}".lower()).strip("_")[:90]
                            path = os.path.join(self.out_dir, f"{fname}.png")
                            try:
                                pg.screenshot(path=path, full_page=True)
                                post.screenshot_path = path
                            except Exception as e:
                                post.errors.append(f"screenshot failed: {type(e).__name__}")
                except PWTimeout:
                    post.errors.append("the post's public embed did not load in time")
                finally:
                    try:
                        pg.close()
                    except Exception:
                        pass
                res.posts.append(post)
                opened += 1
        except PWTimeout as e:
            res.error = f"timeout: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        except Exception as e:  # keep the run alive
            res.error = f"{type(e).__name__}: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        finally:
            for c in (ctx, post_ctx):
                try:
                    c.close()
                except Exception:
                    pass
        log.info("[%s/%s] done in %.1fs", brand, platform, time.time() - t0)
        return res

    def _apify_evidence(self, post_ctx: BrowserContext, brand: str, handle: str, ap, post: "Post") -> None:
        """The picture the reviewer and the complaint need for a post Apify found: the post's public embed photographed (picture, then
        caption, no login), else the picture Apify returned. Never raises: a post with no picture is still reviewed on its words."""
        fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_instagram_{ap.code}".lower()).strip("_")[:90]
        pg = post_ctx.new_page()
        try:
            pg.goto(IG_EMBED_POST.format(code=ap.code), wait_until="domcontentloaded", timeout=45000)
            pg.wait_for_timeout(2500)
            if "/accounts/login" not in pg.url.lower() and pg.locator("img").count():
                path = os.path.join(self.out_dir, f"{fname}.png")
                pg.screenshot(path=path, full_page=True)
                post.screenshot_path = path
                post.notes.append("picture: the post's public embed (a carousel shows its first picture only)")
                return
        except Exception as e:  # noqa: BLE001 - fall through to the picture Apify returned
            log.info("[%s/Instagram] embed picture of %s failed (%s)", brand, ap.code, type(e).__name__)
        finally:
            try:
                pg.close()
            except Exception:
                pass
        for u in ap.images[:1]:
            try:
                r = requests.get(u, timeout=30)
                if r.status_code == 200 and len(r.content) > 2000:
                    path = os.path.join(self.out_dir, f"{fname}.jpg")
                    with open(path, "wb") as f:
                        f.write(r.content)
                    post.screenshot_path = path
                    post.notes.append("picture: the post's own image from Apify (the screenshot of the page could not be taken)")
                    return
            except requests.RequestException:
                pass
        post.errors.append("no picture of the post could be saved - reviewed on its caption alone")

    def _scrape_instagram_apify(self, browser: Browser, brand: str, handle: str, res: TargetResult) -> Optional[TargetResult]:
        """An Instagram target read through Apify, or None when Apify did not serve it (the caller then reads it the old way:
        saved login, then public embed). The posts, captions and dates come from Apify; the picture is taken from the public embed."""
        feed = self.apify
        posts = feed.posts_for(handle) if feed else None
        if posts is None:
            log.info("[%s/Instagram] Apify did not serve @%s (%s): reading it the old way", brand, handle,
                     feed.why_not(handle) if feed else "no feed")
            return None
        platform, t0 = "Instagram", time.time()
        res.reader = "apify"
        res.links_found = len(posts)
        res.profile_url = f"https://www.instagram.com/{handle}/"
        log.info("[%s/%s] Apify gave %d post(s) for @%s", brand, platform, len(posts), handle)
        max_open = int(self.run_cfg.get("max_new_posts_per_visit", 0) or 0)
        opened = 0
        post_ctx = None
        try:
            for ap in sorted(posts, key=lambda p: p.posted_at or "", reverse=True):
                if any(f in self.known_urls for f in instagram_known_forms(handle, ap.code)):
                    res.posts.append(Post(brand=brand, platform=platform, url=ap.url, known=True))
                    continue
                stop = getattr(self, "should_stop", None)
                if stop and stop():
                    res.truncated = True
                    log.warning("[%s/%s] run budget reached after %d post(s); the rest is left for the next run", brand, platform, opened)
                    break
                if max_open and opened >= max_open:
                    res.capped = True
                    break
                post = Post(brand=brand, platform=platform, url=ap.url, text=ap.text,
                            posted_at=ap.posted_at or instagram_post_date(ap.code), owner=ap.owner or None)
                post.notes.append("read through Apify, with no login of ours")
                if ap.owner and not _handles_match(ap.owner, handle):
                    post.errors.append(f"different account: post is by @{ap.owner}, not @{handle} - not reviewed")
                    post.not_owned = True
                else:
                    if post_ctx is None:
                        post_ctx = self._context(browser, use_storage=False, viewport={"width": 1080, "height": 1350})
                    if opened:
                        _pace([2, 4], "the next post")
                    self._apify_evidence(post_ctx, brand, handle, ap, post)
                res.posts.append(post)
                opened += 1
        except Exception as e:  # keep the run alive
            res.error = f"{type(e).__name__}: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        finally:
            if post_ctx is not None:
                try:
                    post_ctx.close()
                except Exception:
                    pass
        log.info("[%s/%s] done in %.1fs", brand, platform, time.time() - t0)
        return res

    def _ad_cards(self, page: Page, limit: int) -> List[dict]:
        """The advertisement cards on the Library page now open, scrolling until `limit` or the end of the list."""
        raw: List[dict] = []
        stale = 0
        for _ in range(max(6, limit // 4)):
            now = page.evaluate(_AD_CARDS_JS)
            stale = stale + 1 if len(now) <= len(raw) else 0
            raw = now if len(now) >= len(raw) else raw
            if len(raw) >= limit or stale >= 3:
                break
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(1700)
        return raw

    def _ad_library_open(self, page: Page, url: str) -> Optional[str]:
        """Open a Library address. Returns a problem in words, or None when the Library answered."""
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(6000)
        if "/login" in page.url.lower():
            return "the Ad Library asked for a login"
        return None

    def _ad_library_listed(self, page: Page) -> bool:
        """True when the Library drew a results page at all (a count, or its 'no ads' sentence)."""
        try:
            body = page.locator("body").inner_text(timeout=3000) or ""
        except Exception:
            return False
        return bool(re.search(r"~?\d[\d,]*\s+results?\b|no ads match|didn.t (find|return) any", body, re.I))

    def facebook_ads_listing(self, ctx: BrowserContext, handle: str, limit: int = 60, brand: str = ""):
        """
        The advertisements a Facebook page is running in Malaysia, from Meta's Ad Library, with no login.

        Returns (page, page_id, cards, error, how). `page` is left open on the listing so a caller can photograph
        the cards, each of which carries data-kkm-ad="<Library ID>"; `cards` is a list of parse_ad_card() dicts in
        the order the Library shows them (newest first); `how` says in words which route found the page. An empty
        list with no error is a page that is running no advertisement here: an ordinary answer, not a fault.

        The page's numeric id is found in this order: the handle is already a number; the page's own public
        address says it (when Facebook serves that address to this machine); or the Library is searched for the
        brand's name and the advertiser link of each result is matched against the handle.
        """
        page = ctx.new_page()
        country = str(self.run_cfg.get("ad_library_country", "MY")).upper()
        cache = self.__dict__.setdefault("_fb_page_ids", {})
        key = (handle or "").strip().casefold()
        page_id, how = facebook_page_id("", handle), "the Facebook column holds the page's number"
        if not page_id and key in cache:
            page_id, how = cache[key], "page number found earlier in this run"
        if not page_id and self.run_cfg.get("facebook_try_public_page", True):
            try:
                page.goto("https://www.facebook.com/%s" % handle, wait_until="domcontentloaded", timeout=45000)
                page.wait_for_timeout(2500)
                if "/login" not in page.url.lower():
                    page_id, how = facebook_page_id(page.content(), handle), "page number read from the page's public address"
            except PWTimeout:
                pass
        by_name: List[dict] = []
        if not page_id:
            if not brand:
                return page, None, [], "Facebook would not show the page's public address, and there is no name to look it up by", ""
            err = self._ad_library_open(page, AD_LIBRARY_SEARCH.format(country=country, q=quote(brand)))
            if err:
                return page, None, [], err, ""
            raw = self._ad_cards(page, max(limit, 40))
            if not raw and not self._ad_library_listed(page):
                return page, None, [], "the Ad Library opened but showed no list (layout change, or a short block)", ""
            by_name = [c for c in raw if ad_card_is_by(c, handle)]
            how = "looked up in the Ad Library by the name %r, matched on the handle @%s" % (brand, handle)
            if not by_name:
                # Nothing under that name links to this handle: the page is running nothing here, or the handle
                # in Targets is not the page's own. Either way there is nothing to review, and it is said so.
                return page, None, [], None, how + ": none of %d advertisement(s) under that name is by this page" % len(raw)
            # One of its advertisements names the page's number; the full list by number is the complete one.
            try:
                one = ctx.new_page()
                one.goto(AD_LIBRARY_AD.format(ad_id=by_name[0]["id"]), wait_until="domcontentloaded", timeout=45000)
                one.wait_for_timeout(4000)
                candidates = ad_page_id_candidates(one.content())
                one.close()
            except Exception:
                candidates = []
            for cand in candidates:
                if self._ad_library_open(page, AD_LIBRARY_LIST.format(country=country, page_id=cand)):
                    break
                raw = self._ad_cards(page, limit)
                if raw and all(ad_card_is_by(c, handle) for c in raw[:5]):
                    page_id = cand
                    cache[key] = cand
                    how += ", then listed in full by page number %s" % cand
                    return page, page_id, self._parse_cards(raw, limit), None, how
            # No number could be confirmed: the advertisements found by name are still this page's own.
            self._ad_library_open(page, AD_LIBRARY_SEARCH.format(country=country, q=quote(brand)))
            raw = [c for c in self._ad_cards(page, max(limit, 40)) if ad_card_is_by(c, handle)]
            return page, None, self._parse_cards(raw, limit), None, how + " (the page's number could not be confirmed, so only advertisements that mention the name are listed)"
        err = self._ad_library_open(page, AD_LIBRARY_LIST.format(country=country, page_id=page_id))
        if err:
            return page, page_id, [], err, how
        raw = self._ad_cards(page, limit)
        if not raw and not self._ad_library_listed(page):
            return page, page_id, [], "the Ad Library opened but showed no list (layout change, or a short block)", how
        cache[key] = page_id
        return page, page_id, self._parse_cards(raw, limit), None, how

    @staticmethod
    def _parse_cards(raw: List[dict], limit: int) -> List[dict]:
        cards, seen = [], set()
        for c in raw:
            card = parse_ad_card(c.get("text", ""))
            if card["id"] and card["id"] not in seen:
                seen.add(card["id"])
                cards.append(card)
        return cards[:limit]

    def _scrape_facebook_ads(self, browser: Browser, brand: str, handle: str, res: TargetResult) -> TargetResult:
        """A Facebook target: every advertisement its page is running, one Post per ad. See the note above
        AD_LIBRARY_LIST for why the page itself is not read."""
        platform = "Facebook"
        t0 = time.time()
        res.via_ads = True
        # No login is presented to Facebook at all. Drawn at twice the density: an advertisement card is 392 px
        # wide, and the words inside its picture are what the reviewer and the officer have to read.
        ctx = self._context(browser, use_storage=False, block_media=False, scale=2)
        page = None
        try:
            limit = min(int(self.run_cfg.get("max_posts_per_profile", 60) or 60), int(self.run_cfg.get("max_ads_per_page", 60) or 60))
            log.info("[%s/%s] Ad Library for page %s", brand, platform, handle)
            page, page_id, cards, err, how = self.facebook_ads_listing(ctx, handle, limit, brand=brand)
            res.profile_url = AD_LIBRARY_LIST.format(country=str(self.run_cfg.get("ad_library_country", "MY")).upper(), page_id=page_id) if page_id else res.profile_url
            res.links_found = len(cards)
            if err:
                res.error = err
                log.warning("[%s/%s] %s", brand, platform, err)
                return res
            res.ads_how = how
            log.info("[%s/%s] %d active ad(s) in the Ad Library; %s", brand, platform, len(cards), how)
            max_open = int(self.run_cfg.get("max_new_posts_per_visit", 0) or 0)
            opened = 0
            for card in cards:
                url = AD_LIBRARY_AD.format(ad_id=card["id"])
                if canonical_url(url) in self.known_urls:
                    res.posts.append(Post(brand=brand, platform=platform, url=url, known=True))
                    continue
                stop = getattr(self, "should_stop", None)
                if stop and stop():
                    res.truncated = True
                    log.warning("[%s/%s] run budget reached after %d ad(s) read; the rest are left for the next run", brand, platform, opened)
                    break
                if max_open and opened >= max_open:
                    res.capped = True
                    log.info("[%s/%s] %d new ad(s) read this visit (the cap); the rest wait for the next visit", brand, platform, opened)
                    break
                post = Post(brand=brand, platform=platform, url=url, text=card["body"], posted_at=card["started"], always_current=True)
                post.notes.append("Meta Ad Library: an advertisement %s is running%s, Library ID %s" % (
                    card["advertiser"] or brand, (" since " + card["started"]) if card["started"] else "", card["id"]))
                fname = re.sub(r"[^a-z0-9]+", "_", f"{brand}_facebook_ad_{card['id']}".lower()).strip("_")[:90]
                path = os.path.join(self.out_dir, f"{fname}.png")
                try:
                    el = page.locator('[data-kkm-ad="%s"]' % card["id"]).first
                    el.scroll_into_view_if_needed(timeout=5000)
                    page.wait_for_timeout(900)          # the advert's picture loads when it comes into view
                    el.screenshot(path=path, timeout=15000)
                    post.screenshot_path = path
                except Exception as e:
                    post.errors.append(f"screenshot failed: {type(e).__name__}")
                if not post.text:
                    post.errors.append("the advertisement carries no text of its own (picture or video only)")
                res.posts.append(post)
                opened += 1
        except PWTimeout as e:
            res.error = f"timeout: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        except Exception as e:  # keep the run alive
            res.error = f"{type(e).__name__}: {e}"
            log.error("[%s/%s] %s", brand, platform, res.error)
        finally:
            try:
                ctx.close()
            except Exception:
                pass
        log.info("[%s/%s] done in %.1fs", brand, platform, time.time() - t0)
        return res

    def _scrape_post(self, ctx: BrowserContext, brand: str, platform: str, url: str, handle: str = "") -> Post:
        post = Post(brand=brand, platform=platform, url=clean_post_url(url))
        page = ctx.new_page()
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            _dismiss_dialogs(page)
            if platform == "TikTok" and _is_unavailable(page):
                post.errors.append("TikTok shows this video as unavailable (private, removed, or hidden from a "
                                   "logged-out viewer) - not reviewed")
                post.blocked = True
                _save_screenshot(page, post, brand, platform, url, self.out_dir)
                return post
            if _is_login_wall(page):
                # The screenshot here is the gate, not the post. Reviewing it asks the model to
                # judge a page with no cosmetic claim on it, and the honest answer to that is
                # "Acceptable" — a clean verdict on a post nobody ever saw. Keep the image for
                # diagnosis, mark the post, and let main.py skip it.
                post.errors.append("login wall on post page - not reviewed")
                post.blocked = True
                _save_screenshot(page, post, brand, platform, url, self.out_dir)
                return post
            if platform == "Instagram" and handle:
                # Only a real handle rejects a post: from the URL path, or an @handle in the page's
                # own metadata. A display name ("Eucerin Malaysia" for @eucerin_my) is not a handle
                # and rejecting on it throws away the brand's own posts.
                owner = _owner_from_url(url, platform)
                is_handle = owner is not None
                if owner is None:
                    owner, is_handle = _extract_owner(page, platform)
                if owner and not _handles_match(owner, handle):
                    if is_handle:
                        post.errors.append(f"different account: post is by @{owner}, not @{handle} — not reviewed")
                        post.not_owned = True
                        return post
                    log.info("[%s/%s] page shows the display name %r, not a handle; reviewing anyway",
                             brand, platform, owner)
                elif not owner:
                    log.info("[%s/%s] could not read the post owner off the page; reviewing anyway", brand, platform)
            if platform == "TikTok":
                owner = _owner_from_url(page.url, platform) or _owner_from_url(url, platform)
                if not owner:
                    owner, _ = _extract_owner(page, platform)
                post.owner = owner
                # The address that is stored is the video's own page with the account's handle in it, so
                # a short link or a numeric-id link and the plain link dedupe to one row.
                vid = re.search(r"/(?:video|photo)/(\d{10,})", page.url or url)
                if owner and vid:
                    kind = "photo" if "/photo/" in (page.url or url) else "video"
                    post.url = f"https://www.tiktok.com/@{owner}/{kind}/{vid.group(1)}"
                if owner and handle and not _handles_match(owner, handle):
                    post.errors.append(f"different account: post is by @{owner}, not @{handle} — not reviewed")
                    post.not_owned = True
                    return post
            post.text = _extract_text(page, platform)
            post.posted_at = _extract_date(page)
            if platform == "TikTok":
                post.posted_at = _tiktok_date(page.url) or _tiktok_date(url) or post.posted_at
            if platform == "TikTok":
                self._tiktok_picture(ctx, page, post, brand, url)
            else:
                _save_screenshot(page, post, brand, platform, url, self.out_dir)
            if not post.text:
                post.errors.append("no text extracted")
        except PWTimeout:
            post.errors.append("timeout loading post")
        except Exception as e:
            post.errors.append(f"{type(e).__name__}: {e}")
        finally:
            page.close()
        return post


def date_allowed(posted_at: Optional[str], lookback_days: int = 0, min_post_date: str = "") -> bool:
    """
    Unknown dates pass (we cannot prove they are old). Known dates must satisfy both rules that are on:
    lookback_days (0 = off) and min_post_date (YYYY-MM-DD, "" = off).
    """
    if not posted_at:
        return True
    try:
        d = dateparser.parse(posted_at)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
    except Exception:
        return True
    if lookback_days and d < datetime.now(timezone.utc) - timedelta(days=int(lookback_days)):
        return False
    if min_post_date:
        try:
            m = dateparser.parse(str(min_post_date)).replace(tzinfo=timezone.utc)
            if d < m:
                return False
        except Exception:
            pass
    return True


def within_lookback(posted_at: Optional[str], days: int) -> bool:  # backwards-compatible alias
    return date_allowed(posted_at, days, "")
