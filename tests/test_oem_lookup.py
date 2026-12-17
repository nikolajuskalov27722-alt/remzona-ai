import unittest

from oem_lookup import extract_oem_candidates


class ExtractOemCandidatesTests(unittest.TestCase):
    def test_nested_parts_and_deduplication(self):
        payload = {
            "status": "ok",
            "data": {
                "results": [
                    {"partNumber": "04152-31090", "name": "Oil filter",
                     "fitmentStatus": "vin-confirmed"},
                    {"article": "04152-31090", "name": "Oil filter"},
                    {"oem_number": "90915-YZZE1", "description": "Filter"},
                ]
            }
        }
        rows = extract_oem_candidates(payload)
        self.assertEqual(
            [row["article"] for row in rows],
            ["04152-31090", "90915-YZZE1"],
        )
        self.assertEqual(rows[0]["fitment_status"], "vin-confirmed")

    def test_does_not_promote_arbitrary_numbers(self):
        payload = {"data": {"year": 2018, "price": 1272.04, "count": 2}}
        self.assertEqual(extract_oem_candidates(payload), [])

    def test_rejects_short_or_invalid_values(self):
        payload = {"parts": [{"partNumber": "12"}, {"partNumber": "###"}]}
        self.assertEqual(extract_oem_candidates(payload), [])


if __name__ == "__main__":
    unittest.main()
