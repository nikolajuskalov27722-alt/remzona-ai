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
            "OEM-кросс с подтверждённой связью Toyota",
        )
        self.assertFalse(cross["is_original"])
        self.assertFalse(cross["fitment_verified"])
        self.assertIn("Previous Version(s)", cross["classification_reason"])
        self.assertIn("не подтверждает применимость", cross["classification_reason"])

    def test_toyota_previous_version_relationship_uses_catalog_evidence(self):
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
                        },
                        {
                            "partnumber": "04152-YZZA1",
                            "brand": "Toyota",
                            "name": "Фильтр масляный (вставка)",
                        },
                    ]
                },
            },
            "04152-31090",
            "oem",
        )

        by_article = {item["article"]: item for item in result["analogs"]}
        for article in ("04152-31110", "04152-YZZA1"):
            cross = by_article[article]
            self.assertEqual(cross["classification"], "oem_cross")
            self.assertEqual(
                cross["classification_label"],
                "OEM-кросс с подтверждённой связью Toyota",
            )
            self.assertEqual(
                cross["oem_relationship_status"],
                "manufacturer_previous_version",
            )
            self.assertEqual(
                cross["oem_relationship_target_article"],
                "04152-YZZA1",
            )
            self.assertFalse(cross["fitment_verified"])
            self.assertIn("не подтверждает применимость", cross["classification_reason"])

    def test_toyota_previous_version_evidence_does_not_apply_to_other_brands(self):
        result = self.client._normalize_analog(
            {
                "partnumber": "04152-YZZA1",
                "brand": "Aftermarket Brand",
                "name": "Oil filter",
            },
            oem_reference="04152-31090",
        )
        self.assertEqual(result["classification"], "analog")
        self.assertNotIn("oem_relationship_status", result)

    def test_previous_version_evidence_does_not_reclassify_known_aftermarket_brands(self):
        brands = (
            "NGN",
            "MECAFILTER",
            "LYNXauto",
            "SUFIX",
            "Micro",
            "Azumi",
            "GoodWill",
            "Brave",
            "Luzar",
            "Mann",
        )
        for brand in brands:
            with self.subTest(brand=brand):
                result = self.client._normalize_analog(
                    {
                        "partnumber": "04152-YZZA1",
                        "brand": brand,
                        "name": "Фильтр масляный (вставка)",
                    },
                    oem_reference="04152-31090",
                )
                self.assertEqual(result["classification"], "analog")
                self.assertFalse(result["fitment_verified"])
                self.assertNotIn("oem_relationship_status", result)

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
