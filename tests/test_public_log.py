"""The run log is public: it must carry the counts the guide and the assistants read, and no account, post or reason."""
import contextlib, glob, io, os, unittest
from unittest import mock
from tests import _paths  # noqa: F401
import main
import platform_status as ps
import public_log
import tiktok_discover as td

REPORT = {
    "targets": [{"brand": "Zeta Beauty", "platform": "Instagram", "posts": 54, "error": "", "truncated": False},
                {"brand": "Omega Clinic", "platform": "Threads", "posts": 0, "error": "login wall (provide PW_STORAGE_STATE_B64)"}],
    "pushed": [{"url": "https://www.instagram.com/p/SECRET1/", "verdict": "Unacceptable", "confidence": 0.9, "type": "Medical claim", "reason": "says it cures"}],
    "flagged": [{"url": "https://www.instagram.com/p/SECRET2/", "verdict": "Risky", "confidence": 0.7, "type": "x", "why": "w", "reason": "quoted words"}],
    "skipped": [{"url": "https://www.instagram.com/p/SECRET3/", "verdict": "Acceptable", "confidence": 0.8, "why": "acceptable", "reason": "plain advert"},
                {"url": "https://www.instagram.com/p/SECRET4/", "why": "already in sheet"}],
    "errors": [], "insert": {"inserted": 1, "duplicates": []}, "not_reached": [{"brand": "Zeta Beauty", "platform": "Threads"}],
    "handle_checks": [{"brand": "Omega Clinic", "platform": "Threads", "kind": "renamed", "suggest": "omega.my", "note": "profile redirects to @omega.my"}],
    "reviewer_failed": [{"url": "https://www.instagram.com/p/SECRET5/", "brand": "Zeta Beauty", "why": "timeout"}],
    "comparison": [{"url": "https://www.instagram.com/p/SECRET6/", "brand": "Zeta Beauty", "platform": "Instagram", "agree": False,
                    "a": {"reviewer": "A", "verdict": "Risky", "confidence": 1, "type": "", "reason": "because of this"},
                    "b": {"reviewer": "B", "verdict": "Acceptable", "confidence": 1, "type": "", "reason": "fine"}}],
    "spend": {"calls": 3, "usd": 0.01, "models": {"m": 3}, "input_tokens": 1, "output_tokens": 1,
              "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
}
PRIVATE = ("SECRET", "Zeta", "Omega", "omega.my", "cures", "quoted words", "plain advert", "because of this", "instagram.com")


def summary(**kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        main._print_summary(REPORT, **kw)
    return out.getvalue()


class PublicSummary(unittest.TestCase):
    def test_names_no_account_post_or_reason(self):
        out = summary(detail=False)
        for word in PRIVATE:
            self.assertNotIn(word, out)

    def test_keeps_the_lines_that_are_read_elsewhere(self):
        out = summary(detail=False)
        for line in ("pushed: 1   skipped: 2   flagged: 1   errors: 0", "handles to check in the Targets tab (1)", "1 renamed, 0 drift",
                     "not reached this run (1)", "sheet insert: 1 new, 0 duplicate(s)", "reviewer spend", "REVIEWER FAILED on 1 post(s)",
                     "agreed on 0, split on 1", "judged: Acceptable 1, Risky 1, Unacceptable 1"):
            self.assertIn(line, out)

    def test_platform_status_still_reads_the_table(self):
        ev = ps.evidence_from_log(summary(detail=False))
        self.assertEqual(ev["Instagram"]["ok"], 1)
        self.assertEqual(ev["Threads"]["wall"], 1)

    def test_a_runner_is_public_and_a_computer_is_not(self):
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            self.assertNotIn("SECRET1", summary())
        with mock.patch.dict(os.environ, {"GITHUB_ACTIONS": ""}):
            self.assertIn("SECRET1", summary())
            self.assertIn("Zeta Beauty", summary())


class Redact(unittest.TestCase):
    def setUp(self):
        public_log.register("Zeta Beauty", "zeta.my", "@zetabeautymy")
        public_log.register("Web")          # a name that is one of the log's own words is left alone

    def test_masks(self):
        a = public_log.alias("zeta beauty")
        r = public_log.redact
        self.assertEqual(r("[Zeta Beauty/Instagram] 12 post links\n"), f"[{a}/Instagram] 12 post links\n")
        self.assertEqual(r("[Some Stranger/Threads] done").count("Stranger"), 0)
        self.assertEqual(r("waiting 9s before ZETA BEAUTY on Threads"), f"waiting 9s before {a} on Threads")
        self.assertEqual(r("Apify did not serve zeta.my, zetabeautymy"), f"Apify did not serve {a}, {a}")
        self.assertEqual(r("post is by @someone.else, not ok"), "post is by @[account], not ok")
        self.assertEqual(r("see https://www.instagram.com/p/AB/?x=1 now"), "see [link] now")
        self.assertEqual(r("saved as EMPTY_zeta_beauty_instagram.png"), "saved as [picture]")

    def test_leaves_the_rest(self):
        for line in ("sweep order: 52 of 97 target(s) have no judged post yet and go first", "actions/checkout@v5",
                     "[#skintificmy/Instagram] 4 post link(s)", "https://github.com/wanshah07/kkm-complaints/actions",
                     "  pushed: 0   skipped: 12   flagged: 1   errors: 1", "web rows: 3"):
            self.assertEqual(public_log.redact(line), line)

    def test_a_name_split_over_two_writes_is_still_masked(self):
        out = io.StringIO()
        s = public_log._Redacting(out)
        s.write("now Zeta "); s.write("Beauty\nlast"); s.finish()
        self.assertEqual(out.getvalue(), f"now {public_log.alias('Zeta Beauty')}\nlast")


class Sealed(unittest.TestCase):
    ENV = {"APPS_SCRIPT_API_TOKEN": "t" * 40, "GITHUB_ACTIONS": "true"}

    def test_links_travel_sealed_and_come_back(self):
        with mock.patch.dict(os.environ, self.ENV):
            s = public_log.seal("https://www.tiktok.com/@a/video/1 https://www.tiktok.com/@b/video/2")
            self.assertNotIn("tiktok", s)
            self.assertNotIn("\n", s)
            self.assertEqual(public_log.unseal(s).split()[1], "https://www.tiktok.com/@b/video/2")
            self.assertEqual(public_log.unseal("typed by hand"), "typed by hand")
            self.assertEqual(public_log.seal(""), "")

    def test_discovery_prints_and_outputs_no_link(self):
        import tempfile
        with tempfile.NamedTemporaryFile("r", delete=False) as f, mock.patch.dict(os.environ, dict(self.ENV, GITHUB_OUTPUT=f.name)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                td.emit(count=1, links="https://www.tiktok.com/@a/video/1", meta='{"a":{}}')
            written = open(f.name, encoding="utf-8").read()
        os.unlink(f.name)
        self.assertIn("count=1", written)
        for text in (out.getvalue(), written):
            self.assertNotIn("tiktok.com", text)


class Workflows(unittest.TestCase):
    def test_no_workflow_uploads_an_artefact(self):
        for path in glob.glob(os.path.join(_paths.ROOT, ".github", "workflows", "*.yml")):
            with open(path, encoding="utf-8") as f:
                self.assertNotIn("uses: actions/upload-artifact", f.read(), path)


class HeldPost(unittest.TestCase):
    def test_a_card_that_was_not_stored_is_reported(self):
        client, post = mock.Mock(), mock.Mock(platform="Threads")
        with mock.patch.object(main, "build_record", return_value={}), mock.patch.object(main, "_detach_screenshot"):
            client.held_add.return_value = {"ok": False}
            self.assertFalse(main._park_for_check(client, post, {}, {}, None, False))
            client.held_add.return_value = {"ok": True}
            self.assertTrue(main._park_for_check(client, post, {}, {}, None, False))
            self.assertTrue(main._park_for_check(client, post, {}, {}, None, True))

    def test_the_targets_panel_gets_the_handle_to_use(self):
        ups = main.sweep_status_updates({"targets": [{"brand": "B", "platform": "Threads", "error": "no post links found", "opened": 1}],
                                         "handle_checks": [{"brand": "B", "platform": "Threads", "note": "profile redirects to @b.my"}]},
                                        [{"name": "B", "handles": {"Threads": "b"}}])
        self.assertEqual(ups[0]["sweep_note"], "profile redirects to @b.my; no post links found")


if __name__ == "__main__":
    unittest.main()
