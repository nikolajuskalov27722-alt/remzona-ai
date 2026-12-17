import unittest

from rossko import RosskoClient


class RosskoClassificationTests(unittest.TestCase):
    def setUp(self):
        self.client = RosskoClient("test-key-1", "test-key-2")

    def test_exact_oem_from_automaker_is_original(self):
        result = self.client._normalize_part(
            {
                "partnumber": "04152-31090",
                "brand": "Toyota",
                "name": "Фильтр масляный (вставка)",
            },
            "04152-31090",
            "oem",
        )

        self.assertEqual(result["classification"], "original")
        self.assertEqual(result["classification_label"], "Оригинал OEM")
        self.assertEqual(
            result["classification_source"],
            "ROSSKO exact OEM + automaker brand",
        )

    def test_automaker_cross_is_not_promoted_to_original_or_analog(self):
        result = self.client._normalize_part(
            {
                "partnumber": "04152-31090",
                "brand": "Toyota",
                "name": "Фильтр масляный (вставка)",
                "crosses": {
                    "Part": [
                        {
                            "partnumber": "04152-31110",
                            "brand": "Toyota",
                            "name": "Фильтр масляный (вставка)",
                        }
                    ]
                },
            },
            "04152-31090",
            "oem",
        )

        cross = result["analogs"][0]
        self.assertEqual(cross["classification"], "oem_cross")
        self.assertEqual(
            cross["classification_label"],
            "OEM-кросс автопроизводителя",
        )
        self.assertFalse(cross["is_original"])
        self.assertFalse(cross["fitment_verified"])
        self.assertIn("официальная замена", cross["classification_reason"])

    def test_aftermarket_cross_remains_analog(self):
        result = self.client._normalize_part(
            {
                "partnumber": "04152-31090",
                "brand": "Toyota",
                "name": "Фильтр масляный (вставка)",
                "crosses": {
                    "Part": [
                        {
                            "partnumber": "11-2132",
                            "brand": "NGN",
                            "name": "Вставка фильтра масляного",
                        }
                    ]
                },
            },
            "04152-31090",
            "oem",
        )

        cross = result["analogs"][0]
        self.assertEqual(cross["classification"], "analog")
        self.assertEqual(cross["classification_label"], "Аналог — кросс ROSSKO")
        self.assertFalse(cross["fitment_verified"])

    def test_exact_article_from_unknown_brand_is_not_original(self):
        result = self.client._normalize_part(
            {
                "partnumber": "04152-31090",
                "brand": "Unknown Supplier",
                "name": "Фильтр",
            },
            "04152-31090",
            "oem",
        )

        self.assertEqual(result["classification"], "unknown")
        self.assertIsNone(result["is_original"])


if __name__ == "__main__":
    unittest.main()
