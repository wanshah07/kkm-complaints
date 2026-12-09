"""tools/shot_match.py: which entries the model may choose from, how its answer is read, and what may become a hit."""
import unittest

from tests import _paths  # noqa: F401
import not_match as nm
import shot_match as sm

PRODUCTS = [
    ("NOT240908513K", "Eau Thermale Avene Very High Protection Ultra Fluid Perfect Tone SPF50+", "ALLIANCE COSMETICS SDN. BHD."),
    ("NOT240908514K", "Eau Thermale Avene Very High Protection Ultra Fluid Invisible SPF50+", "ALLIANCE COSMETICS SDN. BHD."),
    ("NOT260305664K", "Eucerin Omega Ato-Calming Face Cream", "BEIERSDORF (MALAYSIA) SDN. BHD."),
    ("NOT260305665K", "Eucerin Omega Ato-Calming Body Lotion", "BEIERSDORF (MALAYSIA) SDN. BHD."),
    ("NOT261100001K", "Eucerin Spotless Brightening Night Cream", "BEIERSDORF (MALAYSIA) SDN. BHD."),
    ("NOT250901234K", "Some Other Brand Totally Different Thing", "OTHER SDN. BHD."),
]
ENTRIES, IDX = nm.build_index(PRODUCTS)


def row(brand, L, date="2026-09-10", plat="Instagram"):
    return {"id": "x", "date": date, "brand": brand, "plat": plat, "L": L}


class Candidates(unittest.TestCase):
    def test_offers_only_real_entries_sharing_two_words(self):
        opts = sm.near_entries(row("Eucerin", "Eucerin Omega Ato cream"), ENTRIES, IDX)
        names = [e["product"] for e in opts]
        self.assertIn("Eucerin Omega Ato-Calming Face Cream", names)
        self.assertNotIn("Some Other Brand Totally Different Thing", names)

    def test_a_named_brand_must_be_in_the_entry(self):
        opts = sm.near_entries(row("Eucerin", "Ultra Fluid Invisible SPF50+"), ENTRIES, IDX)
        self.assertEqual(opts, [])          # Eucerin is not Avene

    def test_category_or_brand_only_names_get_no_list(self):
        self.assertEqual(sm.near_entries(row("Eucerin", "Eucerin"), ENTRIES, IDX), [])
        self.assertEqual(sm.near_entries(row("Eucerin", "Eucerin Omega range / Ato cream"), ENTRIES, IDX), [])

    def test_never_more_than_the_limit_and_no_duplicates(self):
        many = [("NOT26%08dK" % i, "Eucerin Omega Ato Calming Face Cream %d" % i, "BEIERSDORF") for i in range(20)]
        e, ix = nm.build_index(many)
        self.assertLessEqual(len(sm.near_entries(row("Eucerin", "Eucerin Omega Ato Calming Face Cream"), e, ix)), sm.MAX_OPTIONS)


class Answers(unittest.TestCase):
    def test_a_pick_needs_a_number_in_range_and_a_quote(self):
        self.assertEqual(sm.parse_choice('{"pick": 2, "quote": "Omega Ato Face Cream", "seen_in": "package"}', 3), (1, "Omega Ato Face Cream"))
        self.assertIsNone(sm.parse_choice('{"pick": 2, "quote": "", "seen_in": "package"}', 3)[0])
        self.assertIsNone(sm.parse_choice('{"pick": 9, "quote": "x y", "seen_in": "package"}', 3)[0])
        self.assertIsNone(sm.parse_choice('{"pick": 0, "quote": "", "seen_in": "none"}', 3)[0])
        self.assertIsNone(sm.parse_choice('{"pick": 1, "quote": "a b", "seen_in": "none"}', 3)[0])
        self.assertIsNone(sm.parse_choice("not json at all", 3)[0])
        self.assertIsNone(sm.parse_choice('{"pick": "two", "quote": "a b"}', 3)[0])

    def test_json_inside_prose_is_still_read(self):
        self.assertEqual(sm.parse_choice('Sure!\n{"pick": 1, "quote": "x y", "seen_in": "caption"} done', 2)[0], 0)

    def test_reading_one_product(self):
        self.assertEqual(sm.parse_reading('{"products":[{"name":"Nuuha HA Serum Sunscreen SPF50","seen_in":"package"}],"main":0}'), "Nuuha HA Serum Sunscreen SPF50")
        self.assertEqual(sm.parse_reading('{"products":[{"name":"A B"}],"main":-1}'), "A B")

    def test_several_products_without_a_main_one_is_not_a_reading(self):
        self.assertEqual(sm.parse_reading('{"products":[{"name":"A B"},{"name":"C D"}],"main":-1}'), "")
        self.assertEqual(sm.parse_reading('{"products":[],"main":-1}'), "")
        self.assertEqual(sm.parse_reading("???"), "")
        self.assertEqual(sm.parse_reading('{"products":[{"name":"A B"},{"name":"C D"}],"main":1}'), "C D")


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.face = ENTRIES[2]
        self.body = ENTRIES[3]
        self.bt = nm.brand_tokens_of("Eucerin", "Instagram")

    def test_a_quote_that_settles_it_is_accepted(self):
        ok, _ = sm.accept(self.face, "Eucerin Omega Ato-Calming Face Cream", "2026-09-10", [self.face, self.body], self.bt)
        self.assertTrue(ok)

    def test_a_quote_that_fits_two_options_is_refused(self):
        ok, why = sm.accept(self.face, "Eucerin Omega Ato-Calming", "2026-09-10", [self.face, self.body], self.bt)
        self.assertFalse(ok)

    def test_a_quote_that_covers_little_of_the_name_is_refused(self):
        ok, why = sm.accept(self.face, "Eucerin cream", "2026-09-10", [self.face], self.bt)
        self.assertFalse(ok)
        self.assertIn("covers too little", why)

    def test_a_modifier_the_entry_lacks_is_refused(self):
        # "Hyseac 3-Regul+" is not "Hyseac 3-Regul"; "Intense Repairing Serum" is not "Cica-Daily Serum"
        e = nm.build_index([("NOT210106162K", "URIAGE Hyseac 3-Regul", "URIAGE")])[0][0]
        ok, why = sm.accept(e, "Hyseac 3-Regul+ Global Anti-Blemish Care", "2026-09-10", [e], nm.brand_tokens_of("Uriage", "Instagram"))
        self.assertFalse(ok)
        e2 = nm.build_index([("NOT210404318K", "Uriage Bariederm Cica-Daily Serum", "URIAGE")])[0][0]
        ok, why = sm.accept(e2, "Uriage Cica Daily Intense Repairing Serum", "2026-09-10", [e2], nm.brand_tokens_of("Uriage", "Instagram"))
        self.assertFalse(ok)
        self.assertIn("intense", why)

    def test_a_number_the_entry_lacks_is_refused(self):
        e = nm.build_index([("NOT250101111K", "Cerave Invisible Hydrating Sunscreen SPF 30", "CERAVE")])[0][0]
        ok, why = sm.accept(e, "CeraVe Invisible Hydrating Sunscreen SPF 50", "2026-09-10", [e], nm.brand_tokens_of("CeraVe", "Instagram"))
        self.assertFalse(ok)

    def test_notified_after_the_post_is_refused(self):
        night = ENTRIES[4]
        ok, why = sm.accept(night, "Eucerin Spotless Brightening Night Cream", "2026-09-10", [night], self.bt)
        self.assertFalse(ok)
        self.assertIn("notified after", why)
        ok, _ = sm.accept(night, "Eucerin Spotless Brightening Night Cream", "2026-12-01", [night], self.bt)
        self.assertTrue(ok)


class Rows(unittest.TestCase):
    def base(self, **kw):
        r = {"ID": "KKM-1", "Status": "New", "Brand": "Eucerin", "Screenshot Link": "https://drive.google.com/file/d/1abc/view",
             "Jenis Aduan": "Iklan Kosmetik", "Nombor Notifikasi": "", "Remarks": "", "Nama Kosmetik": ""}
        r.update(kw)
        return r

    def test_open_cosmetic_row_with_a_screenshot(self):
        self.assertTrue(sm.is_candidate_row(self.base()))

    def test_everything_else_is_left_alone(self):
        for kw in ({"Status": "Dismissed"}, {"Status": "Complete"}, {"KKM Feedback": "replied"}, {"Jenis Aduan": "Makanan (BKKM)"},
                   {"Nombor Notifikasi": "NOT240908513K"}, {"Brand": "Valorith"}, {"Remarks": "about Facerinna"},
                   {"Nama Kosmetik": "Lumixpert Serum"}, {"Screenshot Link": ""}):
            self.assertFalse(sm.is_candidate_row(self.base(**kw)), kw)

    def test_drive_id(self):
        self.assertEqual(sm.drive_id("https://drive.google.com/file/d/1Sx4A_h-Z/view"), "1Sx4A_h-Z")
        self.assertEqual(sm.drive_id("https://drive.google.com/open?id=ABC123&x=1"), "ABC123")
        self.assertIsNone(sm.drive_id(""))


class Prompts(unittest.TestCase):
    def test_choose_prompt_lists_every_option_and_forbids_guessing(self):
        p = sm.choose_prompt(row("Eucerin", "Omega Ato cream"), ENTRIES[2:4])
        self.assertIn("1. Eucerin Omega Ato-Calming Face Cream", p)
        self.assertIn("2. Eucerin Omega Ato-Calming Body Lotion", p)
        self.assertIn("answer 0", p)
        self.assertIn("Never guess", p)


class PartialResults(unittest.TestCase):
    """9 Dec 2026: two cancelled runs saved nothing. The file is now kept current and a time budget stops the loop."""

    def test_save_results_replaces_the_file_whole(self):
        import json, os, tempfile
        d = tempfile.mkdtemp()
        out = os.path.join(d, "shot_match.json")
        sm.save_results(out, [{"id": "a", "result": "hit"}])
        sm.save_results(out, [{"id": "a", "result": "hit"}, {"id": "b", "result": "no pick"}])
        self.assertEqual([r["id"] for r in json.load(open(out))], ["a", "b"])
        self.assertEqual(os.listdir(d), ["shot_match.json"])          # no .tmp left behind

    def test_main_accepts_a_time_budget_and_writes_what_is_done(self):
        import json, os, tempfile
        from unittest import mock
        d = tempfile.mkdtemp()
        out = os.path.join(d, "o.json")
        rows = [{"ID": f"id{i}", "Date": "2026-09-10", "Brand": "Eucerin", "Platform": "Instagram",
                 "Nama Kosmetik": "Eucerin Omega Ato cream", "Screenshot Link": "x"} for i in range(6)]
        clock = iter([0, 1, 2, 3, 400, 401, 402, 403, 404, 405, 406, 407, 408, 409, 410])

        class _Col(list):
            def to_pylist(self):
                return []
        fake_pq = type("pq", (), {"read_table": staticmethod(lambda p: {"notif_no": _Col(), "product": _Col(), "company": _Col()})})
        fake_pa = type("pa", (), {"parquet": fake_pq})
        with mock.patch.object(sm, "load_rows", lambda c: rows), \
                mock.patch.object(sm, "is_candidate_row", lambda r: True), \
                mock.patch.object(sm, "drive_id", lambda x: "f"), \
                mock.patch.object(sm, "fetch_image", lambda fid, tmp: None), \
                mock.patch.object(sm.time, "sleep", lambda s: None), \
                mock.patch.object(sm.time, "time", lambda: next(clock)), \
                mock.patch.object(sm.urllib.request if hasattr(sm, "urllib") else __import__("urllib.request").request,
                                  "urlretrieve", lambda *a, **k: None), \
                mock.patch.dict("sys.modules", {"pyarrow": fake_pa, "pyarrow.parquet": fake_pq}), \
                mock.patch("uploader.AppsScriptClient", lambda: object()), \
                mock.patch.object(sm, "near_entries", lambda *a, **k: [{"no": "N", "product": "P"}]), \
                mock.patch.object(sm.nm, "match_one", lambda *a, **k: {"why": "no confident entry in the open data"}), \
                mock.patch.object(sm.nm, "build_index", lambda it: ([], {})), \
                mock.patch("sys.argv", ["shot_match", "--mode", "choose", "--max", "6", "--max-minutes", "5", "--out", out]):
            self.assertEqual(sm.main(), 0)
        got = json.load(open(out))
        self.assertTrue(0 < len(got) < 6, got)                      # stopped early, kept what was read


if __name__ == "__main__":
    unittest.main()
