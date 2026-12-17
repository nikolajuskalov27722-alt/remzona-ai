import unittest

from part_intent import (
    ENGINE_OIL_FILTER,
    TRANSMISSION_OIL_FILTER,
    classify_oil_filter_intent,
    filter_oil_filter_results,
)


class OilFilterIntentTests(unittest.TestCase):
    def test_detects_engine_oil_filter_request(self):
        self.assertEqual(
            classify_oil_filter_intent("Масляный фильтр двигателя (ДВС), не фильтр АКПП"),
            ENGINE_OIL_FILTER,
        )

    def test_detects_transmission_filter(self):
        self.assertEqual(
            classify_oil_filter_intent("Фильтр масляный АКПП Toyota"),
            TRANSMISSION_OIL_FILTER,
        )

    def test_negated_transmission_phrase_does_not_override_engine(self):
        self.assertEqual(
            classify_oil_filter_intent(
                "Масляный фильтр двигателя (ДВС), не фильтр АКПП"
            ),
            ENGINE_OIL_FILTER,
        )

    def test_removes_transmission_item_from_engine_request(self):
        rows = [
            {"article": "04152-31090", "name": "Фильтр масляный (вставка)"},
            {"article": "35330-33050", "name": "Фильтр АКПП"},
        ]
        filtered = filter_oil_filter_results(
            rows, "Масляный фильтр двигателя (ДВС), не фильтр АКПП"
        )
        self.assertEqual([row["article"] for row in filtered], ["04152-31090"])
        self.assertEqual(filtered[0]["part_category"], "unknown")
        self.assertIn("требуется проверка", filtered[0]["part_category_check"])

    def test_keeps_unknown_description_but_marks_for_review(self):
        rows = [{"article": "X-1", "name": "Фильтр"}]
        filtered = filter_oil_filter_results(rows, "Масляный фильтр двигателя")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["part_category"], "unknown")
        self.assertIn("требуется проверка", filtered[0]["part_category_check"])


if __name__ == "__main__":
    unittest.main()
