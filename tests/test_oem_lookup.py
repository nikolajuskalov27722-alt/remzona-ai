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


    def test_actual_solocatalog_vin_oil_filter_response(self):
        payload = {
            "vehicle": {
                "vin": "5TDYK3DC8DS290235",
                "manufacturer": "Toyota",
                "model": "SIENNA",
                "year": 2013,
                "engine": "2GRFE",
            },
            "total": 3,
            "results": [
                {
                    "partNumber": "04152-31090",
                    "name": "Комплект элемента масляного фильтра",
                    "originalName": "ELEMENT KIT, OIL FILTER",
                    "callout": "04152",
                    "quantity": 1,
                    "figure": "Масляный фильтр",
                    "figureNumber": "11502",
                    "matchType": "text",
                    "remark": None,
                },
                {
                    "partNumber": "15620-31060",
                    "name": "Крышка масляного фильтра в сборе",
                    "originalName": "CAP ASSY, OIL FILTER",
                    "callout": "15620",
                    "quantity": 1,
                    "figure": "Масляный фильтр",
                    "figureNumber": "11502",
                    "matchType": "text",
                    "remark": None,
                },
                {
                    "partNumber": "15643-31050",
                    "name": "Сливная пробка масляного фильтра",
                    "originalName": "PLUG, OIL FILTER DRAIN",
                    "callout": "15643",
                    "quantity": 1,
                    "figure": "Масляный фильтр",
                    "figureNumber": "11502",
                    "matchType": "text",
                    "remark": None,
                },
            ],
            "searchedAs": ["oil filter"],
            "note": "Text search result; not an explicit fitment confirmation.",
        }
        rows = extract_oem_candidates(payload)
        self.assertEqual(
            [row["article"] for row in rows],
            ["04152-31090", "15620-31060", "15643-31050"],
        )
        self.assertEqual(
            rows[0]["name"],
            "Комплект элемента масляного фильтра",
        )
        self.assertEqual(rows[0]["original_name"], "ELEMENT KIT, OIL FILTER")
        self.assertEqual(rows[0]["match_type"], "text")
        self.assertEqual(rows[0]["figure_number"], "11502")
        self.assertIsNone(rows[0]["fitment_status"])
        self.assertTrue(all(row["fitment_status"] is None for row in rows))

    def test_does_not_promote_arbitrary_numbers(self):
        payload = {"data": {"year": 2018, "price": 1272.04, "count": 2}}
        self.assertEqual(extract_oem_candidates(payload), [])

    def test_rejects_short_or_invalid_values(self):
        payload = {"parts": [{"partNumber": "12"}, {"partNumber": "###"}]}
        self.assertEqual(extract_oem_candidates(payload), [])


if __name__ == "__main__":
    unittest.main()
