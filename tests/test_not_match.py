"""tools/not_match.py: confident matches only. A wrong NOT number is worse than a blank one."""
import unittest
from tools import not_match as nm

PRODUCTS = [
    ("NOT230805974K", "Eucerin Spotless Brightening Booster Serum", "BEIERSDORF (MALAYSIA) SDN BHD"),
    ("NOT210106153K", "URIAGE Eau Thermale", "BETIME MARKETING SDN. BHD"),
    ("NOT260204191K", "Cerave Invisible Hydrating Sunscreen For Body And Face SPF 50+", "LOREAL MALAYSIA SDN. BHD."),
    ("NOT250701094K", "Nutox Lifte Youth Micro Active Serum", "TOHTONKU SDN. BHD."),
    ("NOT990101111K", "Cream", "SOME SDN BHD"),
    ("NOT260606001K", "Eucerin Spotless Brightening Lotion", "BEIERSDORF (MALAYSIA) SDN BHD"),
    ("NOT250301001K", "ABC Matte Lipstick Rose (A01)", "ABC SDN BHD"),
    ("NOT250301002K", "ABC Matte Lipstick Rose (A02)", "ABC SDN BHD"),
    ("NOT260101001K", "Eucerin Eye Cream Special", "BEIERSDORF (MALAYSIA) SDN BHD"),
    ("NOT210404318K", "Uriage Bariederm Cica-Daily Serum", "BETIME MARKETING SDN. BHD"),
    ("NOT250101001K", "Eucerin Sun Serum Oil Control Fluid SPF50+ PA++++", "BEIERSDORF (MALAYSIA) SDN BHD"),
    ("NOT250101002K", "Eucerin Sun Serum Oil Control Fluid SPF30 PA+++", "BEIERSDORF (MALAYSIA) SDN BHD"),
]
ENTRIES, IDX = nm.build_index(PRODUCTS)


def run(L, brand="Eucerin", date="2026-10-01", plat="Instagram"):
    return nm.match_one({"L": L, "brand": brand, "date": date, "plat": plat}, ENTRIES, IDX)


class NotMatch(unittest.TestCase):
    def test_exact_with_accent_and_case(self):
        r = run("Uriage Eau Thermale", "Uriage")
        self.assertEqual((r["tier"], r["no"]), ("exact", "NOT210106153K"))
        r = run("Nutox LIFTÉ YOUTH Micro Active Serum", "Nutox")
        self.assertEqual((r["tier"], r["no"]), ("exact", "NOT250701094K"))

    def test_a_form_word_that_differs_is_not_a_match(self):
        # the lotion in the complaint must not take the serum's number
        r = run("Eucerin Spotless Brightening Lotion")
        self.assertEqual(r["no"], "NOT260606001K")
        r = run("Eucerin Spotless Brightening Cream")
        self.assertIsNone(r["tier"])

    def test_category_range_or_several_products_never_match(self):
        for L in ("Eucerin Spotless range", "eye cream (category referenced; no specific brand)",
                  "Eucerin Spotless Brightening Booster Serum; Eucerin Eye Cream Special", "Eucerin"):
            self.assertIsNone(run(L)["tier"], L)

    def test_a_doctor_account_needs_an_exact_name(self):
        r = run("Cerave Invisible Hydrating Sunscreen SPF 50+", "dr_ingky")
        self.assertIsNone(r["tier"])           # contained but not exact
        r = run("Eucerin Spotless Brightening Booster Serum", "dr_ingky")
        self.assertEqual(r["tier"], "exact")

    def test_a_generic_entry_is_not_taken_for_a_short_name(self):
        self.assertIsNone(run("Cream", "dr_ingky")["tier"])

    def test_one_product_under_several_numbers_is_held(self):
        r = run("ABC Matte Lipstick Rose", "ABC")
        self.assertEqual(r["tier"], "hold")
        self.assertIn("several numbers", r["why"])

    def test_notified_after_the_post_is_held(self):
        r = run("Eucerin Spotless Brightening Booster Serum", date="2023-01-10")
        self.assertEqual(r["tier"], "hold")
        self.assertIn("after the post", r["why"])
        r = run("Eucerin Spotless Brightening Booster Serum", date="2023-08-20")
        self.assertEqual(r["tier"], "exact")

    def test_brand_gate_other_brands_same_words(self):
        # "Cica Daily Serum" from Cetaphil must not take Uriage's entry
        r = run("Cica Daily Serum", "Cetaphil")
        self.assertIsNone(r["tier"])

    def test_a_different_spf_is_a_different_product(self):
        # long names share more than 80% of their words; the SPF number still decides
        r = run("Eucerin Sun Serum Oil Control Fluid SPF50+ PA++++ 50ml")
        self.assertEqual(r["no"], "NOT250101001K")
        r = run("Eucerin Sun Serum Oil Control Fluid SPF40 PA++++")
        self.assertIsNone(r["tier"])

    def test_pack_size_is_not_a_difference(self):
        r = run("Eucerin Sun Serum Oil Control Fluid SPF30 PA+++ 100ml")
        self.assertEqual(r["no"], "NOT250101002K")

    def test_not_month(self):
        self.assertEqual(nm.not_month("NOT230805974K"), (2023, 8))
        self.assertIsNone(nm.not_month("tiada"))


class FullDateCheck(unittest.TestCase):
    """8 Dec 2026, row 8988: NOT260805567K was notified 2026-08-20, the post went up 2026-08-16. Same month, so the
    month check let it through and it had to be taken back by hand. The day decides it when date_notif is in the
    number's own month (the first notification); a date_notif in another year is a renewal and says nothing."""
    P = [
        ("NOT260805567K", "SKINTIFIC NIACINAMIDE BRIGHTENING DAILY MASK", "MY GOLD INTI SDN. BHD.", "2026-08-20"),
        ("NOT260706602K", "Aveeno Skin Relief Moisturizing Lotion", "JNTL (MALAYSIA) SDN. BHD.", "2026-07-22"),
        ("NOT221107299K", "Safi Hijabista Bodycare Dry & Fresh Antibacterial Deo Roll On", "WIPRO UNZA (MALAYSIA) SDN. BHD.",
         "2026-11-26"),
        ("NOT260406671K", "SKINTIFIC PDRN RADIANCE BRIGHT SERUM SPRAY", "MY GOLD INTI SDN. BHD.", "2026-04-23"),
        ("NOT260810001K", "Testbrand Calm Repair Day Cream", "TEST SDN BHD", ""),
    ]

    def setUp(self):
        self.e, self.ix = nm.build_index(self.P)

    def m(self, L, brand, date):
        return nm.match_one({"L": L, "brand": brand, "date": date, "plat": "Instagram"}, self.e, self.ix)

    def test_same_month_but_notified_after_the_post_is_held(self):
        r = self.m("Skintific Niacinamide Brightening Daily Mask", "Skintific", "2026-08-16")
        self.assertEqual(r["tier"], "hold")
        self.assertIn("2026-08-20", r["why"])
        r = self.m("Aveeno Skin Relief Moisturizing Lotion", "Aveeno", "2026-07-01")
        self.assertEqual(r["tier"], "hold")

    def test_same_month_notified_before_the_post_matches(self):
        r = self.m("Skintific Niacinamide Brightening Daily Mask", "Skintific", "2026-08-25")
        self.assertEqual((r["tier"], r["no"]), ("exact", "NOT260805567K"))

    def test_a_renewal_date_after_the_post_does_not_hold_an_old_number(self):
        r = self.m("Safi Hijabista Bodycare Dry & Fresh Antibacterial Deo Roll On", "SAFI", "2026-11-14")
        self.assertEqual((r["tier"], r["no"]), ("exact", "NOT221107299K"))

    def test_earlier_month_matches_and_later_month_is_held(self):
        r = self.m("Skintific PDRN Radiance Bright Serum Spray", "Skintific", "2026-08-16")
        self.assertEqual((r["tier"], r["no"]), ("exact", "NOT260406671K"))
        r = self.m("Skintific PDRN Radiance Bright Serum Spray", "Skintific", "2026-03-30")
        self.assertEqual(r["tier"], "hold")

    def test_same_month_without_a_date_is_not_held_as_before(self):
        r = self.m("Testbrand Calm Repair Day Cream", "Testbrand", "2026-08-02")
        self.assertEqual(r["tier"], "exact")

    def test_the_day_check_never_breaks_a_tie(self):
        # row 7890, 10 Dec 2026: one product under two companies, the newer number notified after the post. Ruling the
        # newer one out must NOT hand the row the older company's number: a transfer may have ended the old one.
        e, ix = nm.build_index([
            ("NOT230201205K", "SimplySiti Dermagic Max Triple Intensive Serum", "SIMPLY SS TRADING SDN. BHD.", "2025-02-10"),
            ("NOT260806801K", "SimplySiti Dermagic Max Triple Intensive Serum", "BEAUSITI SDN. BHD.", "2026-08-28")])
        r = nm.match_one({"L": "Dermagic Max Intensive Serum", "brand": "SimplySiti", "date": "2026-08-17",
                          "plat": "Instagram"}, e, ix)
        self.assertEqual(r["tier"], "hold")
        self.assertIn("tie", r["why"])

    def test_three_field_products_still_build(self):
        e, ix = nm.build_index([("NOT230805974K", "Eucerin Spotless Brightening Booster Serum", "BEIERSDORF")])
        self.assertEqual(e[0]["dn"], "")

    def test_shot_match_accept_uses_the_same_rule(self):
        from tools import shot_match as sm
        entry = self.e[0]
        ok, why = sm.accept(entry, "Skintific Niacinamide Brightening Daily Mask", "2026-08-16", [entry],
                            nm.brand_tokens_of("Skintific", "Instagram"))
        self.assertFalse(ok)
        self.assertIn("2026-08-20", why)


if __name__ == "__main__":
    unittest.main()
