import unittest

from app.domain.contracts import DEMOS, OTHER_POLICY, POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.lexicon import recognize
from app.domain.workflow import apply


class FanPatternSearch(unittest.TestCase):
    def test_workshop_demos(self):
        for query, expected in DEMOS:
            items = evaluate(query, RECORDS, POLICY, {})["items"]
            self.assertEqual(items[0]["id"] if items else None, expected)

    def test_pinyin_diacritics_and_script_equivalent(self):
        for phrase in ("TUÁN HUĀ", "团花", "Ｔｕａｎ　Ｈｕａ"):
            self.assertEqual(evaluate({"text": phrase}, RECORDS, POLICY, {})["items"][0]["id"], "FS-100")

    def test_longest_alias_recognized(self):
        terms, uncovered = recognize("留边 深描金", {"edge": ["留边"], "gold": ["描金"], "heavy-gold": ["深描金"]})
        self.assertEqual([term["term"] for term in terms], ["edge", "heavy-gold"])
        self.assertEqual(uncovered, [])

    def test_restricted_motif_never_leaked(self):
        out = evaluate({"text": "团花 描金 不对称"}, RECORDS, POLICY, {"role": "publisher"})
        self.assertTrue(out["items"])
        self.assertNotIn("FS-140", [row["id"] for row in out["items"]])

    def test_coverage_and_idempotent_lookup(self):
        payload = {"text": "团花 fleck contour", "lookup": "class-7"}
        result = apply("record_lookup", payload, RECORDS, POLICY, {})
        log = result["changes"][0]
        self.assertEqual(log["uncovered"], ["fleck contour"])
        repeated = apply("record_lookup", payload, RECORDS + [log], POLICY, {})
        self.assertNotIn("changes", repeated)

    def test_copies_keep_the_original_rows_coverage(self):
        single = evaluate({"text": "团花 quartz"}, RECORDS, POLICY, {})
        self.assertEqual(single["coverage"], 0.5)
        copies = evaluate({"text": "团花 quartz " * 4}, RECORDS, POLICY, {})
        self.assertEqual(copies["coverage"], single["coverage"])
        richer = evaluate({"text": "团花 quartz 留边"}, RECORDS, POLICY, {})
        self.assertEqual(richer["coverage"], round(2 / 3, 4))

    def test_strip_items_land_on_exactly_one_side(self):
        payload = {"strip": "课堂三条", "items": ["团花", "蓝舟", "团花配蓝舟"]}
        plan = apply("plan_strip", payload, RECORDS, POLICY, {})["response"]
        self.assertEqual(plan["coverage"], round(1 / 3, 4))
        self.assertFalse(plan["open"])
        self.assertEqual([entry["item"] for entry in plan["ready"]], ["团花"])
        self.assertEqual(plan["ready"][0]["images"], ["FS-100"])
        pending = {entry["item"]: entry for entry in plan["pending"]}
        self.assertEqual(set(pending), {"蓝舟", "团花配蓝舟"})
        self.assertEqual(pending["蓝舟"], {"item": "蓝舟", "unverified": ["蓝舟"]})
        self.assertEqual(pending["团花配蓝舟"]["motifs"], ["round-floral"])
        self.assertEqual(pending["团花配蓝舟"]["unverified"], ["蓝舟"])
        sides = [entry["item"] for entry in plan["ready"] + plan["pending"]]
        self.assertEqual(sorted(sides), sorted(payload["items"]))

    def test_strip_opens_only_when_over_half_ready(self):
        half = apply("plan_strip", {"items": ["团花", "蓝舟"]}, RECORDS, POLICY, {})["response"]
        self.assertEqual((half["coverage"], half["open"]), (0.5, False))
        over = apply("plan_strip", {"items": ["团花", "留边", "蓝舟"]}, RECORDS, POLICY, {})["response"]
        self.assertEqual((over["coverage"], over["open"]), (round(2 / 3, 4), True))
        self.assertEqual(over["ready"][1]["images"], ["FS-100", "FS-180"])

    def test_verified_motif_without_base_image_stays_pending(self):
        plan = apply("plan_strip", {"items": ["不对称", "团花"]}, RECORDS, POLICY, {})["response"]
        pending = {entry["item"]: entry for entry in plan["pending"]}
        self.assertEqual(pending["不对称"],
                         {"item": "不对称", "motifs": ["broken-symmetry"], "missing_images": ["broken-symmetry"]})
        self.assertEqual((plan["coverage"], plan["open"]), (0.5, False))

    def test_strip_plan_is_idempotent_and_registers_clues(self):
        payload = {"strip": "课堂三条", "items": ["团花", "蓝舟", "团花配蓝舟"]}
        first = apply("plan_strip", payload, RECORDS, POLICY, {})
        log = first["changes"][0]
        self.assertEqual(log["unverified"], ["蓝舟"])
        self.assertEqual(log["pending"], ["蓝舟", "团花配蓝舟"])
        repeated = apply("plan_strip", payload, RECORDS + [log], POLICY, {})
        self.assertNotIn("changes", repeated)

    def test_strip_rejects_bad_item_lists(self):
        for items in (None, [], ["团花"] * 25, ["", "团花"], ["团花", 7]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                apply("plan_strip", {"items": items}, RECORDS, POLICY, {})

    def test_lone_word_alias_must_be_distinctive(self):
        context = {"role": "editor"}
        with self.assertRaises(ValueError):
            apply("approve_alias", {"term": "reserved-edge", "alias": "ab"}, RECORDS, POLICY, context)
        result = apply("approve_alias", {"term": "reserved-edge", "alias": "quartz"}, RECORDS, POLICY, context)
        self.assertTrue(result["response"]["changed"])
        after = evaluate({"text": "团花 quartz"}, RECORDS, result["policy"], {})
        self.assertEqual(after["uncovered"], [])
        self.assertEqual(after["coverage"], 1.0)

    def test_alias_conflict_and_activation(self):
        context = {"role": "editor"}
        with self.assertRaises(ValueError):
            apply("approve_alias", {"term": "diagonal", "alias": "TUÁN HUĀ"}, RECORDS, POLICY, context)
        result = apply("approve_alias", {"term": "diagonal", "alias": "角线折样"}, RECORDS, POLICY, context)
        after = evaluate({"text": "角线折样"}, RECORDS, result["policy"], {})
        self.assertEqual(after["items"][0]["reference_image_id"], "REF-YQ-110-02")

    def test_stricter_policy_and_material(self):
        self.assertEqual(evaluate({"text": "团花"}, RECORDS, OTHER_POLICY, {})["items"], [])
        self.assertEqual(evaluate({"text": "团花", "paper": "cotton"}, RECORDS, POLICY, {})["items"], [])
