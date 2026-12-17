"""Conservative part-category intent filters for engine/transmission oil filters."""
import re


ENGINE_OIL_FILTER = "engine_oil_filter"
TRANSMISSION_OIL_FILTER = "transmission_oil_filter"
UNKNOWN_PART_CATEGORY = "unknown"


def classify_oil_filter_intent(text):
    value = str(text or "").casefold().replace("ё", "е")
    # Do not interpret an explicit negation ("не фильтр АКПП")
    # as a transmission-filter request.
    transmission_text = re.sub(
        r"не\s+(?:фильтр\s+)?(?:акпп|мкпп|кпп|вариатор|трансмисс\w*|atf|cvt|dct|dsg)",
        "",
        value,
    )
    transmission = bool(re.search(
        r"акпп|мкпп|кпп|вариатор|трансмисс|трансмиссион|"
        r"коробк\w* передач|atf|\bcvt\b|\bdct\b|\bdsg\b|"
        r"automatic transmission|transmission filter|gearbox",
        transmission_text,
    ))
    engine = bool(re.search(
        r"двс|двигател\w*|моторн\w*|engine|"
        r"engine oil|oil filter|filter\s*,?\s*oil|"
        r"масл\w* фильтр|фильтр\w*\s+масл\w*",
        value,
    ))
    if transmission:
        return TRANSMISSION_OIL_FILTER
    if engine:
        return ENGINE_OIL_FILTER
    return UNKNOWN_PART_CATEGORY



FILTER_ELEMENT = "filter_element"
RELATED_COMPONENT = "related_component"
TRANSMISSION_FILTER_COMPONENT = "transmission_filter_component"
UNKNOWN_COMPONENT = "unknown"


def classify_oil_filter_component(name=None, original_name=None):
    """Classify a catalogue row by its role in an oil-filter assembly."""
    value = " ".join(str(item or "") for item in (name, original_name))
    value = value.casefold().replace("ё", "е")

    # Valve-body / transmission strainers are distinct from engine-oil
    # filter elements, even when the catalogue calls them "oil filters".
    transmission_filter = re.search(
        r"гидроблок\w*|\bvalve\s*body\b|"
        r"\btransmission\b|\bgearbox\b|акпп|коробк\w* передач",
        value,
    )
    if transmission_filter and re.search(
        r"фильтр\w*|filter|strainer|сетчат\w*",
        value,
    ):
        return TRANSMISSION_FILTER_COMPONENT

    # Mesh strainers and complete/sub-assemblies are not automatically
    # treated as replaceable filter elements.
    assembly_or_strainer = re.search(
        r"сетчат\w*|\bstrainer\b|\bmesh\s+filter\b|"
        r"\bfilter\s+assy\b|\bfilter\s+assembly\b|"
        r"фильтр\w*.{0,45}в\s+сборе|"
        r"в\s+сборе.{0,45}фильтр\w*|"
        r"подсборк\w*|\bsub[- ]?assy\b",
        value,
    )
    if assembly_or_strainer:
        return RELATED_COMPONENT

    related = re.search(
        r"\b(?:cap|cap assy|cover|plug|drain plug|gasket|o-ring|oring|seal)\b|"
        r"крышк\w*|сливн\w*\s+пробк\w*|пробк\w*|"
        r"прокладк\w*|уплотнител\w*|кольц\w*",
        value,
    )
    if related:
        return RELATED_COMPONENT

    element = re.search(
        r"\belement(?:\s+kit)?\b|\bfilter element\b|"
        r"фильтрующ\w*\s+элемент\w*|"
        r"элемент\w*.{0,45}маслян\w*\s+фильтр|"
        r"маслян\w*\s+фильтр.{0,45}элемент\w*",
        value,
    )
    if element:
        return FILTER_ELEMENT

    return UNKNOWN_COMPONENT


def select_oil_filter_oem_candidates(candidates, query):
    """
    Return (primary, related, unclassified). For an explicit engine-oil-filter
    request, only positively identified filter elements may be sent to ROSSKO.
    Other query categories retain their existing candidate behavior.
    """
    if classify_oil_filter_intent(query) != ENGINE_OIL_FILTER:
        return list(candidates or []), [], []

    primary, related, unclassified = [], [], []
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        item = dict(candidate)
        role = classify_oil_filter_component(
            item.get("name"), item.get("original_name")
        )
        item["catalog_component_role"] = role
        if role == FILTER_ELEMENT:
            primary.append(item)
        elif role in {RELATED_COMPONENT, TRANSMISSION_FILTER_COMPONENT}:
            related.append(item)
        else:
            unclassified.append(item)
    return primary, related, unclassified


def filter_oil_filter_results(results, query):
    requested = classify_oil_filter_intent(query)
    output = []

    for original in results:
        if not isinstance(original, dict):
            continue
        item = dict(original)
        text_parts = [
            item.get("name"),
            item.get("article"),
            item.get("brand"),
            item.get("description"),
            item.get("oem_lookup_name"),
            item.get("oem_lookup_original_name"),
        ]
        for stock in item.get("stocks") or []:
            if isinstance(stock, dict):
                text_parts.extend([stock.get("description"), stock.get("extra")])

        main_text = " ".join(
            str(value) for value in text_parts if value is not None
        )
        found = classify_oil_filter_intent(main_text)

        # OEM-only searches have no part description in the query. In that
        # case, infer the requested category only from an explicit result or
        # catalogue description, never from the article number or brand.
        effective_intent = requested
        if effective_intent == UNKNOWN_PART_CATEGORY:
            effective_intent = found
        if effective_intent not in {ENGINE_OIL_FILTER, TRANSMISSION_OIL_FILTER}:
            output.append(item)
            continue

        if found != UNKNOWN_PART_CATEGORY and found != effective_intent:
            continue

        item["part_category"] = found
        item["part_category_intent"] = effective_intent
        item["part_category_check"] = (
            "Категория соответствует типу запрошенной детали."
            if found == effective_intent
            else "Категория детали не определена по описанию; требуется проверка."
        )

        analogs = item.get("analogs")
        if isinstance(analogs, list):
            filtered_analogs = []
            for analog_original in analogs:
                if not isinstance(analog_original, dict):
                    continue
                analog = dict(analog_original)
                analog_text = " ".join(
                    str(analog.get(key) or "")
                    for key in ("name", "article", "brand", "description")
                )
                analog_category = classify_oil_filter_intent(analog_text)
                if (
                    analog_category != UNKNOWN_PART_CATEGORY
                    and analog_category != effective_intent
                ):
                    continue
                analog["part_category"] = analog_category
                analog["part_category_intent"] = effective_intent
                analog["part_category_check"] = (
                    "Категория соответствует типу запрошенной детали."
                    if analog_category == effective_intent
                    else "Категория детали не определена по описанию; требуется проверка."
                )
                filtered_analogs.append(analog)
            item["analogs"] = filtered_analogs
            item["analogs_count"] = len(filtered_analogs)
        output.append(item)
    return output
