"""
The evidence picture of a TikTok video, from the page the scraper already has open (25 Dec 2026).

Why: TikTok limits its embed player (tiktok.com/embed/v2/<id>). Its data call answers "429" and the player draws a
"Watch this video on TikTok" card, so the picture that replaced the login-covered page since 14 Nov failed 337 times
against 33 in the runs of 16-25 Dec, and the ordinary page screenshot was stored in its place: 325 of 422 open TikTok
rows carried a blank page or TikTok's login dialog. The video page itself names the video's cover picture, the account
and the caption in the data it is drawn from. Reading that asks TikTok for nothing the visit did not already load,
except the one picture file. The limit is respected, not worked around: once the player says so it is not asked again.

Pure functions only; the browser work is in scraper.py (_tiktok_cover_shot).
"""
from __future__ import annotations
import base64
import html
import io
import re
from typing import List, Optional
from urllib.parse import urlsplit

from PIL import Image

STATE_JS = ("() => { const e = document.querySelector('#__UNIVERSAL_DATA_FOR_REHYDRATION__');"
            " try { return e ? JSON.parse(e.textContent) : null; } catch (x) { return null; } }")
_PICTURE_HOST = re.compile(r"(?:^|\.)(?:tiktokcdn(?:-[a-z]+)?|ibyteimg)\.com$")
_MAX_CAPTION = 1500


def _picture_url(u) -> bool:
    if not isinstance(u, str) or not u.startswith("https://"):
        return False
    return bool(_PICTURE_HOST.search(urlsplit(u).hostname or ""))


def cover_from_state(state, video_id: str) -> Optional[dict]:
    """The cover picture, account and caption of THIS video from the page's own data, or None."""
    try:
        item = state["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
        if str(item.get("id")) != str(video_id):
            return None
        video, author = item.get("video") or {}, item.get("author") or {}
    except (KeyError, TypeError, AttributeError):
        return None
    # `cover` is the picture the account chose (it usually carries the claim); `originCover` is the first frame.
    images = [u for u in (video.get("cover"), video.get("originCover")) if _picture_url(u)]
    if not images:
        return None
    return {"images": images, "handle": str(author.get("uniqueId") or ""),
            "nickname": str(author.get("nickname") or ""), "caption": str(item.get("desc") or "").strip()}


def is_picture(data: bytes) -> bool:
    """A whole picture of a useful size that shows something, not an error page or one flat colour."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            if min(im.size) < 200:
                return False
            lo, hi = im.convert("L").getextrema()
            return hi - lo > 40
    except Exception:
        return False


def looks_blank(path: str) -> bool:
    """
    True when a TikTok page screenshot has no video in it. The page's buttons and grey tiles are always there, so
    the test is how much of the middle of the page, where the video plays, carries any detail. Measured on
    stored page screenshots of 14 Nov - 25 Dec: at most 0.16 on 69 blank ones, at least 0.26 on the 5 clean ones.
    """
    try:
        with Image.open(path) as im:
            w, h = im.size
            px = im.crop((int(w * .2), int(h * .1), int(w * .8), int(h * .5))).convert("L").resize((256, 384), Image.BOX).tobytes()
    except Exception:
        return True
    busy = 0
    for y in range(24):
        for x in range(16):
            v = [px[(y * 16 + j) * 256 + x * 16 + i] for j in range(0, 16, 2) for i in range(0, 16, 2)]
            a = sum(v) / len(v)
            busy += (sum((t - a) ** 2 for t in v) / len(v)) ** .5 > 6
    return busy / 384 < 0.20


def card_html(cover: dict, pictures: List[bytes], url: str, posted: str, captured: str) -> str:
    """The picture that is stored: the cover, who posted it, the link and the caption, and plainly what it is."""
    e = html.escape
    who = " ".join(x for x in (cover["nickname"], f"(@{cover['handle']})" if cover["handle"] else "") if x)
    cap = cover["caption"]
    cap = cap[:_MAX_CAPTION] + (" [...]" if len(cap) > _MAX_CAPTION else "")
    imgs = "".join(f'<img src="data:image/jpeg;base64,{base64.b64encode(p).decode()}">' for p in pictures)
    return f"""<!doctype html><meta charset="utf-8"><style>
body{{margin:0;background:#fff;color:#111;font:22px/1.45 Arial,'Noto Sans','Noto Color Emoji',sans-serif}}
#card{{width:1200px;box-sizing:border-box;padding:28px}} h1{{font-size:28px;margin:0 0 10px}}
.m{{color:#333;overflow-wrap:anywhere}} .r{{display:flex;gap:28px;margin-top:20px;align-items:flex-start}}
.p{{width:700px;flex:none}} .p img{{width:700px;display:block;border:1px solid #bbb}}
.c{{flex:1;min-width:0;overflow-wrap:anywhere;white-space:pre-wrap}} .f{{margin-top:20px;font-size:18px;color:#444}}
</style><div id="card"><h1>TikTok video: {e(who) or 'account not named on the page'}</h1>
<div class="m">Link: {e(url)}<br>Posted: {e(posted or 'not known')} &nbsp; Captured: {e(captured)}</div>
<div class="r"><div class="p">{imgs}</div><div class="c"><b>Caption</b>
{e(cap) or '(no caption)'}</div></div>
<div class="f">The video's cover picture and caption, as given on the video's own TikTok page. This is not a screenshot of the TikTok page,
and words that only appear later in the video are not shown.</div></div>"""
