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

    def test_snake_case_part_name_and_status_keys_are_normalized(self):
        payload = {
            "data": {
                "parts": [
                    {
                        "part_number": "04152-31090",
                        "part_name": "Фильтр масляный",
                        "fitment_status": "catalogue-candidate",
                    },
                    {
                        "oem_article": "90915-YZZE1",
                        "description": "Масляный фильтр",
                        "match_status": "vin-confirmed",
                    },
                    {
                        "genuine_part_number": "17801-0H050",
                        "label": "Воздушный фильтр",
                    },
                ]
            }
        }
        rows = extract_oem_candidates(payload)
        self.assertEqual(
            [row["article"] for row in rows],
            ["04152-31090", "90915-YZZE1", "17801-0H050"],
        )
        self.assertEqual(rows[0]["name"], "Фильтр масляный")
        self.assertEqual(rows[0]["fitment_status"], "catalogue-candidate")
        self.assertEqual(rows[1]["fitment_status"], "vin-confirmed")

    def test_does_not_promote_arbitrary_numbers(self):
        payload = {"data": {"year": 2018, "price": 1272.04, "count": 2}}
        self.assertEqual(extract_oem_candidates(payload), [])

    def test_rejects_short_or_invalid_values(self):
        payload = {"parts": [{"partNumber": "12"}, {"partNumber": "###"}]}
        self.assertEqual(extract_oem_candidates(payload), [])


if __name__ == "__main__":
    unittest.main()
