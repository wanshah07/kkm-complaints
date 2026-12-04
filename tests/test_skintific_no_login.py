"""
Skintific without a login (4 Dec 2026): hashtags read through Apify, advertisements found by keyword in Meta's Ad Library,
a doctor in the Targets tab judged as a doctor, and the login rest guard leaving a no-login run alone.
"""
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests import _paths  # noqa: F401
import ad_keyword as ak
import apify_reader as ar
import ig_hashtag as ih
import login_rest as lr
import scraper as sc
from tests.test_apify_reader import FakeApify, feed, item

ROOT = Path(__file__).resolve().parent.parent
CFG = {"run": {}, "platforms": {"Instagram": {"profile_url": "https://www.instagram.com/{handle}/"}}}


class ApifyHashtag(unittest.TestCase):
    def test_posts_under_a_hashtag_come_back_once_each(self):
        http = FakeApify([item("AAAAAAAAAAA", "dr_one"), item("AAAAAAAAAAA", "dr_one"), item("BBBBBBBBBBB", "shop"), {"error": "x"}])
        f = feed(http, [])
        posts = f.hashtag_posts("#SkintificMY", 30)
        self.assertEqual([p.code for p in posts], ["AAAAAAAAAAA", "BBBBBBBBBBB"])
        self.assertEqual(http.bodies[0], {"hashtags": ["skintificmy"], "resultsLimit": 30})
        self.assertTrue(any(c[1].startswith("acts/apify~instagram-hashtag-scraper/") for c in http.calls))

    def test_a_failed_run_is_not_served_and_says_why(self):
        f = feed(FakeApify(status="FAILED"), [])
        self.assertIsNone(f.hashtag_posts("skintificmy", 10))
        self.assertIn("FAILED", f.why_not("#skintificmy"))

    def test_the_run_budget_and_a_disabled_feed_stop_it(self):
        http = FakeApify([item("AAAAAAAAAAA", "a")], usd=0.7)
        f = feed(http, [], max_usd=0.6)
        self.assertIsNotNone(f.hashtag_posts("one", 5))            # this call spends the budget
        self.assertIsNone(f.hashtag_posts("two", 5))
        self.assertIn("budget", f.why_not("#two"))
        self.assertEqual(len(http.bodies), 1)                       # the second tag started no run
        g = feed(FakeApify([item("AAAAAAAAAAA", "a")]), [])
        g.disabled = "Apify refused the token (HTTP 401)"
        self.assertIsNone(g.hashtag_posts("one", 5))

    def test_a_feed_with_no_account_plan_is_allowed_for_hashtags_only(self):
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "t", "APIFY_MODE": "auto"}), \
                mock.patch.object(ar.ApifyFeed, "check_plan", lambda self: None):
            self.assertIsNone(ar.ApifyFeed.from_env([]))
            self.assertIsNotNone(ar.ApifyFeed.from_env([], allow_empty=True))
        with mock.patch.dict(os.environ, {"APIFY_TOKEN": "", "APIFY_MODE": "auto"}):
            self.assertIsNone(ar.ApifyFeed.from_env([], allow_empty=True))


class HashtagFromApify(unittest.TestCase):
    def reader(self, **kw):
        h = ih.InstagramHashtag(CFG, tempfile.mkdtemp(), ["skintificmy"], exclude_words=["skintific"], **kw)
        h.shots = []
        h._apify_evidence = lambda ctx, brand, handle, ap, post: h.shots.append(ap.code)
        h._context = lambda *a, **k: mock.Mock()
        return h

    def posts(self, *rows):
        return [ar.normalise_item({**item(code, owner), "caption": cap}) for code, owner, cap in rows]

    def info(self):
        return {"links": 0, "opened": 0, "known": 0, "official": 0, "not_my": 0, "error": None}

    def test_official_known_and_foreign_posts_get_no_picture(self):
        h = self.reader(malaysia="strict", keep_owners={"dr_in_targets"})
        h.known_urls = {"https://instagram.com/old_one/p/kkkkkkkkkkk"}
        with mock.patch.object(ih, "_pace", lambda *a, **k: None):
            got = h._from_apify(mock.Mock(), "skintificmy", self.posts(
                ("AAAAAAAAAAA", "skintific.my", "our new serum #skintificmy"),
                ("KKKKKKKKKKK", "old_one", "already filed #skintificmy"),
                ("BBBBBBBBBBB", "toko_jakarta", "serum bagus banget, gratis ongkir ke seluruh Indonesia Rp 99.000"),
                ("CCCCCCCCCCC", "dr_in_targets", "my routine"),
                ("DDDDDDDDDDD", "someone_my", "love it #skintificmy, beli di Watsons Malaysia")), self.info(), set(), None)
        by = {p.url.rstrip("/").split("/")[-1]: p for p in got}
        self.assertNotIn("KKKKKKKKKKK", by)                                  # known: never read again
        self.assertTrue(by["AAAAAAAAAAA"].not_owned)                         # the official account
        self.assertTrue(by["BBBBBBBBBBB"].not_owned)                         # not Malaysian
        self.assertFalse(by["CCCCCCCCCCC"].not_owned)                        # a Targets account is kept whatever it says
        self.assertFalse(by["DDDDDDDDDDD"].not_owned)
        self.assertEqual(sorted(h.shots), ["CCCCCCCCCCC", "DDDDDDDDDDD"])    # pictures only for what is reviewed
        self.assertEqual(by["DDDDDDDDDDD"].owner, "someone_my")
        self.assertTrue(any("Apify" in n for n in by["DDDDDDDDDDD"].notes))

    def test_the_cap_and_a_post_seen_under_an_earlier_tag(self):
        h = self.reader(max_posts=1)
        seen = set()
        rows = self.posts(("AAAAAAAAAAA", "a_my", "x #skintificmy"), ("BBBBBBBBBBB", "b_my", "y #skintificmy"))
        with mock.patch.object(ih, "_pace", lambda *a, **k: None):
            first = h._from_apify(mock.Mock(), "one", rows, self.info(), seen, None)
            again = h._from_apify(mock.Mock(), "two", rows, self.info(), seen, None)
        self.assertEqual(len(first), 1)                                      # the cap
        self.assertEqual([p.url.rstrip("/").split("/")[-1] for p in again], ["BBBBBBBBBBB"])   # A is not read twice


class AdKeywordPure(unittest.TestCase):
    def test_keywords(self):
        self.assertEqual(ak.clean_keywords(["Skintific", "skintific"]), ["skintific"])
        self.assertEqual(ak.clean_keywords("skintific my, Skintific PDRN"), ["skintific my", "skintific pdrn"])
        self.assertEqual(ak.clean_keywords(" , "), [])

    def test_official_pages_are_recognised_by_name_or_handle(self):
        self.assertTrue(ak.is_official_advertiser("Skintific Malaysia", [], ["skintific"]))
        self.assertTrue(ak.is_official_advertiser("Some Name", ["skintific.my"], ["skintific"]))
        self.assertFalse(ak.is_official_advertiser("Klinik Dr Aina", ["klinikdraina"], ["skintific"]))
        self.assertFalse(ak.is_official_advertiser("Skintific Malaysia", ["skintific.my"], []))

    def test_cards_keep_the_advertiser_and_its_page(self):
        text = "Active\nLibrary ID: 123456789012345\nStarted running on Nov 21, 2026\nPlatforms\nKlinik Dr Aina\nSponsored\nSkintific serum, doctor recommended"
        cards = ak.cards_from_raw([{"id": "123456789012345", "text": text, "pages": ["klinikdraina"]},
                                   {"id": "123456789012345", "text": text, "pages": ["klinikdraina"]}])
        self.assertEqual(len(cards), 1)
        c = cards[0]
        self.assertEqual((c["id"], c["advertiser"], c["started"], c["pages"]), ("123456789012345", "Klinik Dr Aina", "2026-11-21", ["klinikdraina"]))
        self.assertIn("doctor recommended", c["body"])

    def test_an_advertiser_in_targets_keeps_its_row_name_and_type(self):
        a = ak.AdKeyword(CFG, tempfile.mkdtemp(), ["skintific"], page_rows={"KlinikDrAina": {"name": "Dr Aina", "type": "Doctor"}})
        self.assertEqual(a._who({"advertiser": "Klinik Dr Aina", "pages": ["klinikdraina"]}), ("Dr Aina", "Doctor"))
        self.assertEqual(a._who({"advertiser": "Kedai Cantik", "pages": ["kedaicantik"]}), ("Kedai Cantik", ak.ADVERTISER_TYPE))
        self.assertEqual(a.plan(), [("ads:skintific", "Facebook", "skintific")])

    # the advertiser lines the first dry run really read (run 47269126929, 4 Dec 2026)
    def reader(self, **kw):
        return ak.AdKeyword(CFG, tempfile.mkdtemp(), ["skintific"], exclude_words=["skintific"], **kw)

    def card(self, advertiser, body="New serum, shop now"):
        return {"advertiser": advertiser, "pages": [], "body": body}

    def test_the_official_pages_are_dropped(self):
        a = self.reader()
        for name in ("SKINTIFICMalay", "Skintific -Malaysia", "Skintific MY with Skintific -Malaysia"):
            self.assertEqual(a.screen(self.card(name))[0], "official", name)

    def test_a_creators_partnership_advertisement_is_kept_and_named_after_the_creator(self):
        a = self.reader()
        for name, creator in (("luqman_kim with Skintific -Malaysia", "luqman_kim"), ("hanissyazrinaa with SKINTIFICMalay", "hanissyazrinaa"),
                              ("JEBAT_NURFAKHRRULLAH with Skintific-MY-Store", "JEBAT_NURFAKHRRULLAH"), ("junielism with SKINTIFICmy", "junielism")):
            self.assertEqual(a.screen(self.card(name))[0], "keep", name)
            self.assertEqual(a._who(self.card(name)), (creator, ak.PARTNER_TYPE))

    def test_another_countrys_partnership_is_not_malaysian(self):
        a = self.reader()
        for name in ("star with Skintific TWN", "e.shao_417 with Skintific TWN", "someone with Skintific ID", "x with Skintific Indonesia"):
            self.assertEqual(a.screen(self.card(name))[0], "not_my", name)
        self.assertTrue(ak.page_is_foreign("Skintific TWN"))
        self.assertFalse(ak.page_is_foreign("Skintific -Malaysia"))
        self.assertFalse(ak.page_is_foreign("Skintific-MY-Store"))
        self.assertFalse(ak.page_is_foreign("SKINTIFICmy"))

    def test_a_doctor_in_targets_is_judged_as_a_doctor_and_always_kept(self):
        a = self.reader(page_rows={"Dr_Luqman": {"name": "Dr Luqman", "type": "Doctor"}})
        c = self.card("dr_luqman with Skintific TWN", body="gratis ongkir ke seluruh Indonesia, serum bagus banget Rp 99.000")
        self.assertEqual(a.screen(c)[0], "keep")
        self.assertEqual(a._who(c), ("Dr Luqman", "Doctor"))

    def test_retailers_and_chinese_language_pages_are_kept(self):
        a = self.reader()
        for name in ("Watsons", "BIG PHARMACY", "Guardian Health & Beauty", "省钱kaki", "MyDeals"):
            self.assertEqual(a.screen(self.card(name))[0], "keep", name)
            self.assertEqual(a._who(self.card(name)), (name, ak.ADVERTISER_TYPE))

    def test_words_that_show_another_country_drop_the_card(self):
        a = self.reader()
        self.assertEqual(a.screen(self.card("Toko Cantik", "gratis ongkir ke seluruh Indonesia, serum bagus banget Rp 99.000"))[0], "not_my")
        self.assertEqual(a.screen(self.card("Kedai Cantik", "no country words at all"))[0], "keep")       # the Library said Malaysia
        self.assertEqual(self.reader(malaysia="strict").screen(self.card("Kedai Cantik", "no country words at all"))[0], "not_my")

    def test_a_name_that_only_contains_with_is_not_a_partnership(self):
        a = self.reader()
        c = self.card("Beauty with Love")
        self.assertEqual(a._who(c), ("Beauty with Love", ak.ADVERTISER_TYPE))
        self.assertEqual(ak.split_partner("Watsons"), ("Watsons", ""))

    def test_the_search_is_limited_to_the_country(self):
        self.assertIn("country=MY", sc.AD_LIBRARY_SEARCH.format(country="MY", q="skintific"))
        self.assertIn("search_type=keyword_unordered", sc.AD_LIBRARY_SEARCH)


class RestGuard(unittest.TestCase):
    NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)

    def run_(self, ago, minutes, title="KKM complaint scraper"):
        s = self.NOW - timedelta(minutes=ago)
        f = "%Y-%m-%dT%H:%M:%SZ"
        return {"status": "completed", "run_started_at": s.strftime(f), "updated_at": (s + timedelta(minutes=minutes)).strftime(f),
                "display_title": title}

    def test_a_no_login_run_is_not_counted_against_the_login(self):
        runs = [self.run_(600, 120), self.run_(200, 110, "KKM ads keyword - skintific (no login)")]
        iv = lr.used_intervals(runs, self.NOW)
        self.assertEqual(len(iv), 1)                                         # only the real sweep
        self.assertTrue(lr.decide(iv, self.NOW)["ok"])                       # 120 of 200, rested
        both = lr.used_intervals([self.run_(600, 120), self.run_(200, 110)], self.NOW)
        self.assertFalse(lr.decide(both, self.NOW)["ok"])                    # the same two as login runs: over budget

    def test_an_ad_keyword_run_is_never_held_back(self):
        r = lr.decide(lr.used_intervals([self.run_(30, 20)], self.NOW), self.NOW, event="workflow_dispatch", bypass=True)
        self.assertTrue(r["ok"])
        self.assertIn("does not use the login", r["reason"])


class Wiring(unittest.TestCase):
    wf = (ROOT / ".github" / "workflows" / "scraper.yml").read_text(encoding="utf-8")

    def test_the_input_reaches_the_command_and_a_scheduled_run_has_none(self):
        self.assertNotIn("schedule", re.search(r"IN_AD_KEYWORD: (.*)", self.wf).group(1))
        self.assertIn('ARGS+=(--ad-keyword "${K[@]}")', self.wf)

    def test_the_title_marks_a_no_login_run_and_the_guard_lets_it_through(self):
        title = re.search(r"^run-name: (.*)$", self.wf, re.M).group(1)
        self.assertEqual(title.count(lr.NO_LOGIN_MARK), 2)                   # the keyword run and the hashtag run
        self.assertIn("inputs.ad_keyword", title)
        self.assertIn("inputs.hashtag", title)
        self.assertTrue(title.rstrip(" }").endswith("'KKM complaint scraper'"))   # every other run keeps its name
        bypass = re.search(r"BYPASS: (.*)", self.wf).group(1)
        self.assertIn("github.event.inputs.ad_keyword", bypass)
        self.assertIn("github.event.inputs.hashtag", bypass)

    def test_a_hashtag_run_on_github_cannot_use_the_login(self):
        # the title promises "no login", so the variable that turns the login fallback on must not reach the job
        self.assertNotIn("IG_HASHTAG_LOGIN:", self.wf)
        with mock.patch.dict(os.environ, {"IG_HASHTAG_LOGIN": ""}):
            self.assertFalse(ih.login_fallback())
        with mock.patch.dict(os.environ, {"IG_HASHTAG_LOGIN": "1"}):
            self.assertTrue(ih.login_fallback())

    def test_main_accepts_the_flag_and_tells_the_reviewer_who_posted(self):
        src = (ROOT / "scraper" / "main.py").read_text(encoding="utf-8")
        self.assertIn('"--ad-keyword"', src)
        self.assertIn("owner_types.get(str(k).lower())", src)                 # a Targets doctor under a hashtag is judged as one


class Schedule(unittest.TestCase):
    """Wan, 4 Dec 2026: 'weekly hashtag, daily ads, target partnership ads', then 'skintific ads run weekly to save apify'."""
    watch = (ROOT / ".github" / "workflows" / "skintific-watch.yml").read_text(encoding="utf-8")
    scraper = (ROOT / ".github" / "workflows" / "scraper.yml").read_text(encoding="utf-8")

    def test_two_weekly_schedules_and_each_maps_to_its_run(self):
        crons = re.findall(r"- cron: '([^']+)'", self.watch)
        self.assertEqual(crons, ["41 4 * * 1", "17 5 * * 1"])                 # Mondays only, both
        which = re.search(r"WHICH: (.*)", self.watch).group(1)
        self.assertIn("github.event.schedule == '17 5 * * 1' && 'hashtag'", which)
        self.assertIn("github.event.schedule == '41 4 * * 1' && 'ads'", which)

    def test_it_starts_the_scraper_and_reads_nothing_itself(self):
        self.assertEqual(self.watch.count("gh workflow run scraper.yml"), 2)
        self.assertIn('-f ad_keyword="$KEYWORD" -f exclude_owner="$OFFICIAL"', self.watch)
        self.assertIn('-f hashtag="$HASHTAGS" -f malaysia=strict -f exclude_owner="$OFFICIAL" -f focus="$KEYWORD"', self.watch)
        self.assertIn("actions: write", self.watch)
        self.assertNotIn("secrets.", self.watch)                              # no secret is needed to start a run
        self.assertNotIn("playwright", self.watch)

    def test_a_no_login_run_has_its_own_queue(self):
        group = re.search(r"^concurrency:\n  group: (.*)$", self.scraper, re.M).group(1)
        self.assertIn("(inputs.ad_keyword || inputs.hashtag) && 'kkm-no-login'", group)
        self.assertTrue(group.rstrip(" }").endswith("'kkm-complaint-scraper'"))   # the sweep keeps its own group

    def test_the_status_check_does_not_wait_for_a_no_login_run(self):
        st = (ROOT / ".github" / "workflows" / "platform-status.yml").read_text(encoding="utf-8")
        self.assertIn('contains("(no login)") | not', st)


class CostFloor(unittest.TestCase):
    def test_a_run_that_reports_no_cost_still_counts_against_the_budget(self):
        http = FakeApify([item("AAAAAAAAAAA", "a"), item("BBBBBBBBBBB", "b"), item("CCCCCCCCCCC", "c")], usd=0.0)
        f = feed(http, [])
        self.assertEqual(len(f.hashtag_posts("one", 30)), 3)
        self.assertAlmostEqual(f.spent_usd, 0.009)                            # 3 posts at the measured US$0.003
        g = feed(FakeApify([item(c * 11, "a") for c in "ABCDEFGHIJ"], usd=0.0), [], max_usd=0.02)
        self.assertIsNotNone(g.hashtag_posts("one", 30))                      # 10 posts: about US$0.03, over the 0.02 budget
        self.assertIsNone(g.hashtag_posts("two", 30))
        self.assertIn("budget", g.why_not("#two"))

    def test_a_reported_cost_above_the_floor_is_kept(self):
        f = feed(FakeApify([item("AAAAAAAAAAA", "a")], usd=0.078), [])
        f.hashtag_posts("one", 30)
        self.assertAlmostEqual(f.spent_usd, 0.078)


class TokenLink(unittest.TestCase):
    def test_the_dashboard_links_to_a_prefilled_token_form(self):
        page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        url = re.search(r"const PLAT_TOKEN_URL = '([^']+)'", page).group(1)
        self.assertTrue(url.startswith("https://github.com/settings/personal-access-tokens/new?"))
        self.assertIn("actions=write", url)                                   # the one permission the button needs
        self.assertNotIn("contents=", url)                                    # and nothing else
        self.assertIn("how.href = PLAT_TOKEN_URL", page)


if __name__ == "__main__":
    unittest.main()
