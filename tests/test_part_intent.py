import unittest

from part_intent import (
    ENGINE_OIL_FILTER,
    TRANSMISSION_OIL_FILTER,
    classify_oil_filter_intent,
    filter_oil_filter_results,
    FILTER_ELEMENT,
    RELATED_COMPONENT,
    TRANSMISSION_FILTER_COMPONENT,
    UNKNOWN_COMPONENT,
    classify_oil_filter_component,
    select_oil_filter_oem_candidates,
)


class OilFilterIntentTests(unittest.TestCase):

    def test_classifies_mesh_oil_strainer_subassembly_as_related(self):
        self.assertEqual(
            classify_oil_filter_component(
                "Сетчатый масляный фильтр в сборе (подсборка)",
                "OIL STRAINER SUB-ASSY",
            ),
            RELATED_COMPONENT,
        )

    def test_classifies_valve_body_mesh_filter_as_transmission_component(self):
        self.assertEqual(
            classify_oil_filter_component(
                "Сетчатый масляный фильтр гидроблока в сборе",
                "STRAINER ASSY, VALVE BODY",
            ),
            TRANSMISSION_FILTER_COMPONENT,
        )

    def test_live_solocatalog_mesh_filter_oems_are_never_primary_engine_filters(self):
        candidates = [
            {
                "article": "15104-31120",
                "name": "Сетчатый масляный фильтр в сборе (подсборка)",
                "original_name": "OIL STRAINER SUB-ASSY",
            },
            {
                "article": "35330-33050",
                "name": "Сетчатый масляный фильтр гидроблока в сборе",
                "original_name": "STRAINER ASSY, VALVE BODY",
            },
        ]
        primary, related, unknown = select_oil_filter_oem_candidates(
            candidates, "Масляный фильтр двигателя"
        )
        self.assertEqual(primary, [])
        self.assertEqual(
            [row["article"] for row in related],
            ["15104-31120", "35330-33050"],
        )
        self.assertEqual(
            [row["catalog_component_role"] for row in related],
            [RELATED_COMPONENT, TRANSMISSION_FILTER_COMPONENT],
        )
        self.assertEqual(unknown, [])

    def test_classifies_live_solocatalog_filter_element(self):
        self.assertEqual(
            classify_oil_filter_component(
                "Комплект элемента масляного фильтра",
                "ELEMENT KIT, OIL FILTER",
            ),
            FILTER_ELEMENT,
        )

    def test_classifies_live_solocatalog_filter_cap_as_related(self):
        self.assertEqual(
            classify_oil_filter_component(
                "Крышка масляного фильтра в сборе",
                "CAP ASSY, OIL FILTER",
            ),
            RELATED_COMPONENT,
        )

    def test_classifies_live_solocatalog_drain_plug_as_related(self):
        self.assertEqual(
            classify_oil_filter_component(
                "Сливная пробка масляного фильтра",
                "PLUG, OIL FILTER DRAIN",
            ),
            RELATED_COMPONENT,
        )

    def test_keeps_oil_filter_gasket_and_o_ring_as_related_components(self):
        self.assertEqual(
            classify_oil_filter_component("Прокладка масляного фильтра", "GASKET, OIL FILTER"),
            RELATED_COMPONENT,
        )
        self.assertEqual(
            classify_oil_filter_component("Кольцо уплотнительное", "O-RING"),
            RELATED_COMPONENT,
        )

    def test_unknown_catalog_name_is_not_promoted_to_filter_element(self):
        self.assertEqual(
            classify_oil_filter_component("Узел масляного фильтра", "OIL FILTER ASSY"),
            UNKNOWN_COMPONENT,
        )

    def test_only_filter_element_is_selected_for_rossko_engine_filter_search(self):
        candidates = [
            {"article": "04152-31090", "name": "Комплект элемента масляного фильтра",
             "original_name": "ELEMENT KIT, OIL FILTER"},
            {"article": "15620-31060", "name": "Крышка масляного фильтра в сборе",
             "original_name": "CAP ASSY, OIL FILTER"},
            {"article": "15643-31050", "name": "Сливная пробка масляного фильтра",
             "original_name": "PLUG, OIL FILTER DRAIN"},
            {"article": "90301-79006", "name": "Кольцо уплотнительное",
             "original_name": "O-RING"},
            {"article": "96723-35028", "name": "Прокладка крышки фильтра",
             "original_name": "GASKET"},
        ]
        primary, related, unknown = select_oil_filter_oem_candidates(
            candidates, "Масляный фильтр двигателя (ДВС), не фильтр АКПП"
        )
        self.assertEqual([row["article"] for row in primary], ["04152-31090"])
        self.assertEqual(
            [row["article"] for row in related],
            ["15620-31060", "15643-31050", "90301-79006", "96723-35028"],
        )
        self.assertEqual(unknown, [])

    def test_related_only_candidates_never_become_primary_filter_queries(self):
        candidates = [
            {"article": "15620-31060", "name": "Крышка масляного фильтра",
             "original_name": "CAP ASSY, OIL FILTER"},
            {"article": "15643-31050", "name": "Сливная пробка масляного фильтра",
             "original_name": "PLUG, OIL FILTER DRAIN"},
        ]
        primary, related, unknown = select_oil_filter_oem_candidates(
            candidates, "Масляный фильтр двигателя"
        )
        self.assertEqual(primary, [])
        self.assertEqual([row["article"] for row in related],
                         ["15620-31060", "15643-31050"])
        self.assertEqual(unknown, [])
    def test_unknown_oil_filter_candidate_is_not_sent_to_rossko(self):
        candidates = [{"article": "X-123", "name": "Узел фильтра"}]
        primary, related, unknown = select_oil_filter_oem_candidates(
            candidates, "Масляный фильтр двигателя"
        )
        self.assertEqual(primary, [])
        self.assertEqual(related, [])
        self.assertEqual([row["article"] for row in unknown], ["X-123"])

    def test_non_engine_filter_query_keeps_existing_candidate_flow(self):
        candidates = [{"article": "35330-33050", "name": "Фильтр АКПП"}]
        primary, related, unknown = select_oil_filter_oem_candidates(
            candidates, "Фильтр масляный АКПП Toyota"
        )
        self.assertEqual(primary, candidates)
        self.assertEqual(related, [])
        self.assertEqual(unknown, [])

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
        self.assertEqual(filtered[0]["part_category"], ENGINE_OIL_FILTER)
        self.assertIn("соответствует", filtered[0]["part_category_check"])

    def test_classifies_live_rossko_oil_filter_names_as_engine_oil_filter(self):
        names = [
            "Фильтр масляный (вставка)",
            "Вставка фильтра масляного",
            "Фильтр масляный вставка",
            "Фильтр масляный (картридж)",
            "Фильтр масляный",
        ]
        for name in names:
            with self.subTest(name=name):
                self.assertEqual(
                    classify_oil_filter_intent(name),
                    ENGINE_OIL_FILTER,
                )

    def test_marks_main_and_analogs_as_engine_oil_filter_category(self):
        rows = [{
            "article": "04152-31090",
            "name": "Фильтр масляный (вставка)",
            "analogs": [
                {"article": "11-2132", "name": "Вставка фильтра масляного"},
                {"article": "LO-123", "name": "Фильтр масляный (картридж)"},
                {"article": "SP-1056", "name": "Фильтр масляный (картридж)"},
            ],
        }]
        filtered = filter_oil_filter_results(
            rows, "Масляный фильтр двигателя (ДВС), не фильтр АКПП"
        )
        self.assertEqual(filtered[0]["part_category"], ENGINE_OIL_FILTER)
        self.assertEqual(
            [row["part_category"] for row in filtered[0]["analogs"]],
            [ENGINE_OIL_FILTER, ENGINE_OIL_FILTER, ENGINE_OIL_FILTER],
        )

    def test_oem_only_search_infers_engine_filter_category_from_result_and_analogs(self):
        rows = [{
            "article": "04152-31090",
            "name": "Фильтр масляный (вставка)",
            "oem_lookup_name": "Комплект элемента масляного фильтра",
            "oem_lookup_original_name": "ELEMENT KIT, OIL FILTER",
            "analogs": [
                {"article": "11-2132", "name": "Вставка фильтра масляного"},
                {"article": "ELH4451", "name": "Фильтр масляный вставка"},
                {"article": "LO-123", "name": "Фильтр масляный (картридж)"},
                {"article": "35330-33050", "name": "Фильтр АКПП"},
            ],
        }]
        filtered = filter_oil_filter_results(rows, "04152-31090")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["part_category"], ENGINE_OIL_FILTER)
        self.assertIn("соответствует", filtered[0]["part_category_check"])
        self.assertEqual(
            [row["article"] for row in filtered[0]["analogs"]],
            ["11-2132", "ELH4451", "LO-123"],
        )
        for analog in filtered[0]["analogs"]:
            self.assertEqual(analog["part_category"], ENGINE_OIL_FILTER)
            self.assertIn("соответствует", analog["part_category_check"])

    def test_oem_only_search_uses_catalog_name_when_supplier_name_is_ambiguous(self):
        rows = [{
            "article": "04152-31090",
            "name": "Фильтр",
            "oem_lookup_name": "Комплект элемента масляного фильтра",
            "oem_lookup_original_name": "ELEMENT KIT, OIL FILTER",
            "analogs": [
                {"article": "LO-123", "name": "Фильтр масляный (картридж)"},
            ],
        }]
        filtered = filter_oil_filter_results(rows, "04152-31090")
        self.assertEqual(filtered[0]["part_category"], ENGINE_OIL_FILTER)
        self.assertEqual(filtered[0]["analogs"][0]["part_category"], ENGINE_OIL_FILTER)

    def test_keeps_unknown_description_but_marks_for_review(self):
        rows = [{"article": "X-1", "name": "Фильтр"}]
        filtered = filter_oil_filter_results(rows, "Масляный фильтр двигателя")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["part_category"], "unknown")
        self.assertIn("требуется проверка", filtered[0]["part_category_check"])


if __name__ == "__main__":
    unittest.main()
