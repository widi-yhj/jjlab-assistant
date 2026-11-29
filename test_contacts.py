# 합성 연락처로 중복·이전 검증·이름 검색의 모호성 처리를 확인한다.
import unittest
from contacts import PREFIX, ORIGIN, find, index, origin, plan, verify


def contact(cid, name, numbers):
    return {"_id": cid, "lookup": str(cid), "display_name": name, "rows":
            [{"mimetype": PREFIX + "name", "data1": name}] +
            [{"mimetype": PREFIX + "phone_v2", "data1": n} for n in numbers]}


class ContactTests(unittest.TestCase):
    def test_normalized_number_does_not_create_duplicate(self):
        a, b = contact(1, "시험", ["+82 10-0000-0001"]), contact(9, "시험", ["01000000001"])
        result, skipped = plan({"contacts": [a]}, {"contacts": [b]})
        self.assertEqual((len(result["contacts"]), skipped), (0, 1))

    def test_same_name_different_number_is_preserved(self):
        a, b = contact(1, "시험", ["01000000001"]), contact(2, "시험", ["01000000002"])
        data = index({"contacts": [a, b]})
        self.assertTrue(find(data, "시험")["needs_clarification"])
        self.assertEqual(len(plan({"contacts": [a]}, {"contacts": [b]})[0]["contacts"]), 1)

    def test_exact_name_wins_over_partial_and_empty_query_fails(self):
        data = index({"contacts": [contact(1, "시험", ["01000000001"]), contact(2, "시험 담당", ["01000000002"])]})
        self.assertFalse(find(data, "시험")["needs_clarification"])
        with self.assertRaises(ValueError):
            find(data, " ")

    def test_retry_origin_is_idempotent_and_verification_finds_missing_phone(self):
        source = contact(1, "시험", ["01000000001", "01000000002"])
        target = contact(7, "시험", ["01000000001"])
        target["rows"].append({"mimetype": ORIGIN, "data1": origin(source)})
        self.assertEqual(plan({"contacts": [source]}, {"contacts": [target]})[1], 1)
        self.assertEqual(verify({"contacts": [source]}, {"contacts": [target]})["missing_numbers"], 1)
        self.assertTrue(find(index({"contacts": [source]}), "시험")["needs_clarification"])

    def test_groups_remap_ids_and_phone_state_is_not_copied(self):
        a, b = contact(1, "시험", []), contact(2, "시험", [])
        for c, gid in [(a, 30), (b, 80)]:
            c["rows"].append({"mimetype": PREFIX + "group_membership", "data1": gid, "group_title": "시험모임"})
        a["rows"].append({"mimetype": PREFIX + "rcs_data", "data1": "network state"})
        self.assertEqual(plan({"contacts": [a]}, {"contacts": [b]})[1], 1)


if __name__ == "__main__":
    unittest.main()
