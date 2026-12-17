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
        r"не\\s+(?:фильтр\\s+)?(?:акпп|мкпп|кпп|вариатор|трансмисс\\w*|atf|cvt|dct|dsg)",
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
        r"engine oil|масл\w* фильтр",
        value,
    ))
    if transmission:
        return TRANSMISSION_OIL_FILTER
    if engine:
        return ENGINE_OIL_FILTER
    return UNKNOWN_PART_CATEGORY


def filter_oil_filter_results(results, query):
    requested = classify_oil_filter_intent(query)
    if requested not in {ENGINE_OIL_FILTER, TRANSMISSION_OIL_FILTER}:
        return results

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
        ]
        for stock in item.get("stocks") or []:
            if isinstance(stock, dict):
                text_parts.extend([stock.get("description"), stock.get("extra")])
        found = classify_oil_filter_intent(" ".join(
            str(value) for value in text_parts if value is not None
        ))
        if found != UNKNOWN_PART_CATEGORY and found != requested:
            continue

        item["part_category"] = found
        item["part_category_intent"] = requested
        item["part_category_check"] = (
            "Категория соответствует типу запрошенной детали."
            if found == requested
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
                if analog_category != UNKNOWN_PART_CATEGORY and analog_category != requested:
                    continue
                analog["part_category"] = analog_category
                analog["part_category_intent"] = requested
                analog["part_category_check"] = (
                    "Категория соответствует типу запрошенной детали."
                    if analog_category == requested
                    else "Категория детали не определена по описанию; требуется проверка."
                )
                filtered_analogs.append(analog)
            item["analogs"] = filtered_analogs
            item["analogs_count"] = len(filtered_analogs)
        output.append(item)
    return output
