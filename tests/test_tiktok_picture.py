import io, os, tempfile, types, unittest
from unittest import mock
from PIL import Image, ImageDraw
from tests import _paths  # noqa: F401
import evaluator as ev
import scraper as sc
import tiktok_picture as tp
import tiktok_reshoot as tr

VID = "7722017840617819399"
COVER = "https://p16-common-sign.tiktokcdn-us.com/tos/abc~tplv.image?x-expires=1"


def state(vid=VID, cover=COVER, **video):
    item = {"id": vid, "desc": "Nak clear <b>pores</b>", "author": {"uniqueId": "ceravemy", "nickname": "CeraVe & Co"},
            "video": dict({"cover": cover}, **video)}
    return {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": item}}}}


def jpeg(size=(600, 900), noisy=True):
    im = Image.new("RGB", size, "white"); d = ImageDraw.Draw(im)
    if noisy:
        for y in range(0, size[1], 20):
            for x in range(0, size[0], 20):
                d.rectangle((x, y, x + 9, y + 9), fill=(x % 255, y % 255, 90))
    b = io.BytesIO(); im.save(b, "JPEG"); return b.getvalue()


def page_shot(path, base, video=False):
    """A 1016x1600 TikTok page as the sweep saves it: side buttons and tiles always, the video only sometimes."""
    im = Image.new("RGB", (1016, 1600), base); d = ImageDraw.Draw(im)
    tone = (20, 20, 20) if base == "black" else (240, 240, 240)
    for y in (155, 375, 590):
        for x in (648, 808):
            d.rectangle((x, y, x + 145, y + 200), fill=tone)
    if video:
        im.paste(Image.open(io.BytesIO(jpeg((480, 850)))), (16, 375))
    im.save(path)


class CoverFromThePage(unittest.TestCase):
    def test_reads_cover_account_and_caption(self):
        c = tp.cover_from_state(state(), VID)
        self.assertEqual((c["images"], c["handle"], c["caption"]), ([[COVER]], "ceravemy", "Nak clear <b>pores</b>"))

    def test_first_frame_stands_in_for_a_missing_cover(self):
        self.assertEqual(tp.cover_from_state(state(cover="", originCover=COVER), VID)["images"], [[COVER]])

    def test_a_photo_post_gives_every_slide_up_to_the_limit(self):
        s = state(); it = s["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
        it["imagePost"] = {"images": [{"imageURL": {"urlList": [COVER + str(i), "https://evil.example/x"]}} for i in range(12)]}
        c = tp.cover_from_state(s, VID)
        self.assertEqual((c["images"], c["slides"]), ([[COVER + str(i)] for i in range(tp.MAX_SLIDES)], 12))
        h = tp.card_html(c, [jpeg()] * 9, "u", "", "now")
        self.assertIn("9 of the post&#x27;s 12 picture(s)", h); self.assertIn("TikTok photo post:", h)

    def test_another_video_is_never_used(self):
        self.assertIsNone(tp.cover_from_state(state(vid="7000000000000000000"), VID))

    def test_only_tiktoks_own_picture_hosts(self):
        for bad in ("http://p16.tiktokcdn.com/a", "https://evil.example/a", "https://tiktokcdn.com.evil.example/a", "", None):
            self.assertIsNone(tp.cover_from_state(state(cover=bad), VID), bad)

    def test_page_without_the_video(self):
        for s in (None, {}, [], {"__DEFAULT_SCOPE__": {}}, {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": None}}}):
            self.assertIsNone(tp.cover_from_state(s, VID))

    def test_the_page_words_are_escaped(self):
        h = tp.card_html(tp.cover_from_state(state(), VID), [jpeg()], "https://www.tiktok.com/@ceravemy/video/" + VID, "2026-12-22", "25 Dec 2026")
        self.assertIn("Nak clear &lt;b&gt;pores", h); self.assertIn("CeraVe &amp; Co", h)
        self.assertIn("not a screenshot of the TikTok page", h)


class UsablePicture(unittest.TestCase):
    def test_picture_bytes(self):
        self.assertTrue(tp.is_picture(jpeg()))
        for bad in (b"", b"<html>denied</html>", jpeg((40, 40)), jpeg(noisy=False), jpeg()[:3000]):
            self.assertFalse(tp.is_picture(bad))

    def test_blank_pages_and_a_page_with_its_video(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.png")
            for base in ("black", "white"):
                page_shot(p, base); self.assertTrue(tp.looks_blank(p), base)
                page_shot(p, base, video=True); self.assertFalse(tp.looks_blank(p), base)
            self.assertTrue(tp.looks_blank(os.path.join(d, "missing.png")))


class WhichPictureIsKept(unittest.TestCase):
    def run_it(self, cover=False, embed=False, dialog=False, blank=False):
        s = sc.Scraper({"run": {}, "platforms": {}}, tempfile.mkdtemp())
        s._tiktok_cover_shot = mock.Mock(return_value=cover); s._tiktok_embed_shot = mock.Mock(return_value=embed)
        post = sc.Post(brand="b", platform="TikTok", url="https://www.tiktok.com/@a/video/" + VID)
        def save(page, p, *a): p.screenshot_path = "/x.png"
        with mock.patch.object(sc, "_save_screenshot", side_effect=save) as shot, \
                mock.patch.object(sc, "_tiktok_login_dialog_up", return_value=dialog), mock.patch.object(sc, "looks_blank", return_value=blank):
            ok = s._tiktok_picture(None, None, post, "b", post.url)
        return ok, post, s, shot

    def test_the_cover_comes_first_and_the_player_is_not_asked(self):
        ok, post, s, shot = self.run_it(cover=True)
        self.assertTrue(ok); s._tiktok_embed_shot.assert_not_called(); shot.assert_not_called()

    def test_a_clean_page_is_kept(self):
        ok, post, _, _ = self.run_it()
        self.assertTrue(ok); self.assertEqual(post.screenshot_path, "/x.png"); self.assertFalse(post.picture_missing)

    def test_a_blank_or_covered_page_is_never_kept(self):
        for kw in ({"dialog": True}, {"blank": True}):
            ok, post, _, _ = self.run_it(**kw)
            self.assertFalse(ok); self.assertIsNone(post.screenshot_path); self.assertTrue(post.picture_missing)
            self.assertIn("no usable screenshot", " ".join(post.notes))

    def test_a_limited_player_is_not_asked_again(self):
        s = sc.Scraper({"run": {}, "platforms": {}}, tempfile.mkdtemp()); s.tiktok_player_limited = True
        ctx = mock.Mock()
        self.assertFalse(s._tiktok_embed_shot(ctx, types.SimpleNamespace(url="https://www.tiktok.com/@a/video/" + VID), "b", ""))
        ctx.browser.new_context.assert_not_called()


class TheReviewerStillReadsIt(unittest.TestCase):
    def test_no_picture_does_not_mean_no_review(self):
        base = dict(brand="b", platform="TikTok", url="u", text="Hari ini kita borak santai")
        ans = {"verdict": "Acceptable", "confidence": 0.9}
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x", "LLM_PROVIDER": "anthropic"}), \
                mock.patch.object(ev, "_review_anthropic", return_value=ans) as r:
            ev.review(ev.ReviewInput(**base)); r.assert_not_called()
            ev.review(ev.ReviewInput(picture_missing=True, **base)); r.assert_called_once()


class Reshoot(unittest.TestCase):
    def test_ids_over_the_limit_are_named_not_dropped_in_silence(self):
        ids = ["KKM-20261201-%04d" % i for i in range(tr.MAX_IDS + 3)]
        now, later = tr.split_ids(", ".join(ids + ids[:2]))
        self.assertEqual((len(now), later), (tr.MAX_IDS, ids[-3:]))


if __name__ == "__main__":
    unittest.main()
