"""Strict extraction of OEM candidates from SoloCatalog lookup payloads.

The public API docs describe lookup modes but do not publish a fixed response
schema. Only explicit part-number field names are accepted; arbitrary numeric
values are never promoted to OEM numbers.
"""
import re

# Keys are stored in the same canonical form produced by _key(): lowercase,
# with punctuation and underscores removed.
_PART_KEYS = {
    "article",
    "partnumber",
    "oem",
    "oemnumber",
    "oemarticle",
    "genuinepartnumber",
}
_CONTAINER_KEYS = {
    "data", "result", "results", "parts", "items", "matches",
    "candidates", "partlist", "partslist", "records", "catalogue",
    "catalog", "lookup", "response",
}
_STATUS_KEYS = {"fitmentstatus", "matchstatus"}
_NAME_KEYS = {"name", "description", "partname", "label"}


def _key(value):
    return re.sub(r"[^a-z0-9]", "", str(value).lower())


def _valid_article(value):
    if not isinstance(value, (str, int)):
        return None
    article = str(value).strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9./_-]{2,39}", article):
        return None
    return article


def extract_oem_candidates(payload):
    """Return deduplicated [{article, name, fitment_status}] candidates."""
    found = {}
    visited = set()

    def walk(node):
        if isinstance(node, dict):
            identity = id(node)
            if identity in visited:
                return
            visited.add(identity)

            normalized = {_key(k): v for k, v in node.items()}
            article = None
            for key in _PART_KEYS:
                if key in normalized:
                    article = _valid_article(normalized[key])
                    if article:
                        break

            if article:
                name = next(
                    (str(normalized[k]).strip() for k in _NAME_KEYS
                     if normalized.get(k) not in (None, "")),
                    None,
                )
                status = next(
                    (str(normalized[k]).strip().lower() for k in _STATUS_KEYS
                     if normalized.get(k) not in (None, "")),
                    None,
                )
                status = status if status in {"vin-confirmed", "catalogue-candidate"} else None
                found.setdefault(article, {
                    "article": article,
                    "name": name,
                    "fitment_status": status,
                    "original_name": normalized.get("originalname"),
                    "match_type": normalized.get("matchtype"),
                    "figure": normalized.get("figure"),
                    "figure_number": normalized.get("figurenumber"),
                    "callout": normalized.get("callout"),
                    "quantity": normalized.get("quantity"),
                })

            for key, value in node.items():
                if _key(key) in _CONTAINER_KEYS or isinstance(value, (dict, list)):
                    walk(value)

        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(payload)
    return list(found.values())
