import os
import logging
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from zeep import Client
from zeep.helpers import serialize_object
from zeep.transports import Transport
from requests import Session


BASE_URL = "https://api.rossko.ru/service/v2.1"

CONNECT_TIMEOUT = 15
OPERATION_TIMEOUT = 30

logger = logging.getLogger(__name__)


class RosskoNotConfigured(RuntimeError):
    pass


class RosskoAPIError(RuntimeError):
    pass


# ---------------------------------------------------------
# SOAP CLIENT
# ---------------------------------------------------------

@lru_cache(maxsize=2)
def get_soap_client(service_name):
    session = Session()

    transport = Transport(
        session=session,
        timeout=CONNECT_TIMEOUT,
        operation_timeout=OPERATION_TIMEOUT,
    )

    wsdl = f"{BASE_URL}/{service_name}?wsdl"

    return Client(
        wsdl=wsdl,
        transport=transport,
    )


# ---------------------------------------------------------
# CONVERSION HELPERS
# ---------------------------------------------------------

def to_dict(value):
    if value is None:
        return {}

    if isinstance(value, dict):
        return value

    try:
        result = serialize_object(
            value,
            target_cls=dict,
        )
    except Exception:
        return {}

    return result if isinstance(result, dict) else {}


def get_value(data, *names, default=None):
    if not isinstance(data, dict):
        return default

    wanted = {
        str(name).lower()
        for name in names
    }

    for key, value in data.items():
        if str(key).lower() in wanted:
            return value

    return default


def as_list(value):
    if value is None:
        return []

    if isinstance(value, list):
        return value

    if isinstance(value, tuple):
        return list(value)

    return [value]


def get_items(data, container_name, item_name):
    data = to_dict(data)

    container = get_value(
        data,
        container_name,
    )

    if container is None:
        return []

    container = to_dict(container)

    if container:
        items = get_value(
            container,
            item_name,
        )

        if items is not None:
            return as_list(items)

    return as_list(
        get_value(
            data,
            container_name,
        )
    )


def find_result(data, result_name):
    data = to_dict(data)

    result = get_value(
        data,
        result_name,
    )

    if result is not None:
        return to_dict(result)

    for value in data.values():

        if isinstance(value, (dict, list, tuple)):
            if isinstance(value, (list, tuple)):
                for item in value:
                    result = find_result(
                        item,
                        result_name,
                    )

                    if result:
                        return result

            else:
                result = find_result(
                    value,
                    result_name,
                )

                if result:
                    return result

    return {}


# ---------------------------------------------------------
# NUMBER PARSING
# ---------------------------------------------------------

def parse_number(value):
    if value is None or isinstance(value, bool):
        return None

    try:
        normalized = (
            str(value)
            .strip()
            .replace(",", ".")
            .replace(" ", "")
        )

        if not normalized:
            return None

        number = Decimal(normalized)

        if not number.is_finite():
            return None

        return number

    except (
        InvalidOperation,
        ValueError,
        TypeError,
    ):
        return None


def parse_count(value):
    number = parse_number(value)

    if number is None or number < 0:
        return 0

    return int(number)


def parse_days(value):
    number = parse_number(value)

    if number is None or number < 0:
        return None

    return int(number)


def success_value(value):
    if isinstance(value, bool):
        return value

    if isinstance(value, (int, float)):
        return value == 1

    if isinstance(value, str):
        return value.strip().lower() in {
            "1",
            "true",
            "yes",
            "success",
            "ok",
        }

    return False


def clean_text(value):
    if value is None:
        return None

    value = str(value).strip()

    return value or None


# ---------------------------------------------------------
# CLASSIFICATION
# ---------------------------------------------------------

def normalize_query_type(query_type):
    value = str(query_type or "").strip().lower()

    if value in {"oem", "article", "артикул"}:
        return "oem"

    if value in {"name", "название", "part_name"}:
        return "name"

    return "unknown"


AUTOMAKER_BRANDS = {
    "acura", "alfa romeo", "aston martin", "audi", "bentley", "bmw",
    "buick", "cadillac", "changan", "chery", "chevrolet", "chrysler",
    "citroen", "dacia", "daewoo", "daihatsu", "dodge", "dongfeng",
    "ds", "faw", "fiat", "ford", "geely", "genesis", "gmc", "great wall",
    "haval", "hino", "honda", "hyundai", "infiniti", "isuzu", "iveco",
    "jac", "jaguar", "jeep", "kia", "lada", "lamborghini", "land rover",
    "lexus", "lincoln", "mahindra", "マツダ", "maserati", "mazda",
    "mercedes-benz", "mercedes benz", "mg", "mini", "mitsubishi", "nissan",
    "opel", "peugeot", "polestar", "pontiac", "porsche", "ram", "renault",
    "rivian", "rover", "saab", "scion", "seat", "skoda", "smart", "subaru",
    "suzuki", "tesla", "toyota", "volkswagen", "volvo", "vw", "зиc",
    "газ", "уаз",
}


def normalize_brand(brand):
    return " ".join(str(brand or "").strip().casefold().replace("ё", "е").split())


def is_automaker(brand):
    return normalize_brand(brand) in AUTOMAKER_BRANDS


def original_classification(brand):
    return {
        "classification": "original",
        "classification_label": "Оригинал OEM",
        "classification_reason": (
            "Артикул ROSSKO совпадает с запрошенным OEM, "
            "а бренд распознан как автопроизводитель."
        ),
        "classification_source": "ROSSKO exact OEM + automaker brand",
        "is_original": True,
        "manufacturer_type": "automaker",
    }


def automaker_cross_classification():
    return {
        "classification": "oem_cross",
        "classification_label": "OEM-кросс автопроизводителя",
        "classification_reason": (
            "Кросс-номер выпущен автопроизводителем, но ROSSKO "
            "не предоставил подтверждение, что это официальная замена "
            "исходного OEM или что деталь подходит конкретному автомобилю."
        ),
        "classification_source": "ROSSKO cross reference",
        "is_original": False,
        "manufacturer_type": "automaker",
    }


def unknown_classification():
    return {
        "classification": "unknown",
        "classification_label": "Не определено",
        "classification_reason": (
            "Производитель не распознан как автопроизводитель "
            "или недостаточно данных для классификации."
        ),
        "classification_source": None,
        "is_original": None,
        "manufacturer_type": "unknown",
    }


def analog_classification():
    return {
        "classification": "analog",
        "classification_label": "Аналог — кросс ROSSKO",
        "classification_reason": (
            "Позиция получена в списке кросс-номеров ROSSKO. "
            "Это не является подтверждением совместимости "
            "с конкретным автомобилем."
        ),
        "classification_source": "ROSSKO cross reference",
        "is_original": False,
        "manufacturer_type": "aftermarket_or_unknown",
    }



# ---------------------------------------------------------
# VERIFIED OEM RELATIONSHIP EVIDENCE
# ---------------------------------------------------------

TOYOTA_04152_PREVIOUS_VERSION_EVIDENCE = {
    "target_article": "04152-YZZA1",
    "previous_versions": ("04152-31090", "04152-31110"),
    "source": "Каталог Genuine Toyota — Previous Version(s)",
    "source_url": (
        "https://autoparts.parkwaytoyota.com/products/product/"
        "replaceable-element-oil-filter-04152yzza1"
    ),
}


def apply_oem_relationship_evidence(result, oem_reference=None):
    """Attach narrowly scoped Toyota catalogue evidence without asserting VIN fitment."""
    evidence = TOYOTA_04152_PREVIOUS_VERSION_EVIDENCE
    target = evidence["target_article"]
    previous_versions = set(evidence["previous_versions"])
    article = str(result.get("article") or "").strip().upper()
    reference = str(oem_reference or "").strip().upper()

    if normalize_brand(result.get("brand")) != "toyota":
        return result
    if article not in previous_versions | {target}:
        return result
    if reference not in previous_versions | {target}:
        return result
    if article == reference:
        return result

    result.update({
        "classification": "oem_cross",
        "classification_label": "OEM-кросс с подтверждённой связью Toyota",
        "classification_reason": (
            f"Каталог Genuine Toyota для {target} указывает Previous Version(s): "
            f"{', '.join(evidence['previous_versions'])}. Это подтверждает "
            "каталожную связь указанных OEM-номеров, но не подтверждает "
            "применимость к конкретному VIN."
        ),
        "classification_source": evidence["source"],
        "oem_relationship_status": "manufacturer_previous_version",
        "oem_relationship_target_article": target,
        "oem_relationship_related_articles": list(evidence["previous_versions"]),
        "oem_relationship_source_url": evidence["source_url"],
        "is_original": False,
        "manufacturer_type": "automaker",
        "fitment_verified": False,
        "fitment": "Совместимость с конкретным автомобилем требует проверки",
    })
    return result


# ---------------------------------------------------------
# ROSSKO CLIENT
# ---------------------------------------------------------

class RosskoClient:

    def __init__(self, key1, key2):
        self.key1 = key1
        self.key2 = key2

    @classmethod
    def from_env(cls):

        key1 = os.getenv("ROSSKO_KEY1")
        key2 = os.getenv("ROSSKO_KEY2")

        if not key1 or not key2:
            raise RosskoNotConfigured(
                "Не заданы ROSSKO_KEY1 и ROSSKO_KEY2 в Render."
            )

        return cls(
            key1.strip(),
            key2.strip(),
        )

    # -----------------------------------------------------
    # DELIVERY SETTINGS
    # -----------------------------------------------------

    def get_pickup_delivery_id(self):

        try:
            client = get_soap_client(
                "GetCheckoutDetails"
            )

            response = client.service.GetCheckoutDetails(
                KEY1=self.key1,
                KEY2=self.key2,
            )

            result = find_result(
                response,
                "CheckoutDetailsResult",
            )

            if not result:
                result = to_dict(response)

            success = get_value(
                result,
                "success",
                default=False,
            )

            if not success_value(success):
                message = get_value(
                    result,
                    "message",
                    default="Не удалось получить настройки ROSSKO.",
                )

                raise RosskoAPIError(str(message))

            deliveries = get_items(
                result,
                "DeliveryType",
                "delivery",
            )

            for raw_delivery in deliveries:

                delivery = to_dict(raw_delivery)

                name = str(
                    get_value(
                        delivery,
                        "name",
                        default="",
                    )
                ).lower()

                if "самовывоз" in name:

                    delivery_id = get_value(
                        delivery,
                        "id",
                    )

                    if delivery_id:
                        return str(delivery_id)

            raise RosskoAPIError(
                "В настройках ROSSKO не найден вариант самовывоза."
            )

        except RosskoAPIError:
            raise

        except Exception as error:

            logger.exception(
                "ROSSKO GetCheckoutDetails error"
            )

            raise RosskoAPIError(
                f"Ошибка получения настроек ROSSKO: {error}"
            ) from error

    # -----------------------------------------------------
    # SEARCH
    # -----------------------------------------------------

    def search(self, query, query_type=None):

        query = str(query).strip()
        normalized_query_type = normalize_query_type(
            query_type
        )

        if len(query) < 2:
            raise ValueError(
                "Поисковый запрос слишком короткий."
            )

        try:

            delivery_id = (
                self.get_pickup_delivery_id()
            )

            client = get_soap_client(
                "GetSearch"
            )

            response = client.service.GetSearch(
                KEY1=self.key1,
                KEY2=self.key2,
                text=query,
                delivery_id=delivery_id,
            )

            result = find_result(
                response,
                "SearchResult",
            )

            if not result:
                result = to_dict(response)

            success = get_value(
                result,
                "success",
                default=False,
            )

            message = get_value(
                result,
                "message",
                default="",
            )

            if not success_value(success):

                raise RosskoAPIError(
                    str(
                        message
                        or "ROSSKO не выполнил поиск."
                    )
                )

            parts = get_items(
                result,
                "PartsList",
                "Part",
            )

            normalized = []

            for raw_part in parts:

                part = self._normalize_part(
                    raw_part,
                    query,
                    normalized_query_type,
                )

                if part.get("article"):
                    normalized.append(part)

            return normalized

        except (
            RosskoAPIError,
            ValueError,
        ):
            raise

        except Exception as error:

            logger.exception(
                "ROSSKO search error"
            )

            raise RosskoAPIError(
                f"Ошибка поиска ROSSKO: {error}"
            ) from error

    # -----------------------------------------------------
    # STOCK NORMALIZATION
    # -----------------------------------------------------

    def _normalize_stocks(self, part):

        stocks = get_items(
            part,
            "stocks",
            "stock",
        )

        normalized = []

        for raw_stock in stocks:

            stock = to_dict(raw_stock)

            if not stock:
                continue

            price_value = parse_number(
                get_value(
                    stock,
                    "price",
                )
            )

            count = parse_count(
                get_value(
                    stock,
                    "count",
                    default=0,
                )
            )

            delivery_days = parse_days(
                get_value(
                    stock,
                    "delivery",
                )
            )

            normalized.append({

                "stock_id": clean_text(
                    get_value(
                        stock,
                        "id",
                    )
                ),

                "price": (
                    float(price_value)
                    if price_value is not None
                    else None
                ),

                "count": count,

                "delivery_days": delivery_days,

                "multiplicity": parse_count(
                    get_value(
                        stock,
                        "multiplicity",
                        default=1,
                    )
                ),

                "type": parse_count(
                    get_value(
                        stock,
                        "type",
                        default=0,
                    )
                ),

                "extra": parse_count(
                    get_value(
                        stock,
                        "extra",
                        default=0,
                    )
                ),

                "description": clean_text(
                    get_value(
                        stock,
                        "description",
                    )
                ),

                "delivery_start": clean_text(
                    get_value(
                        stock,
                        "deliveryStart",
                    )
                ),

                "delivery_end": clean_text(
                    get_value(
                        stock,
                        "deliveryEnd",
                    )
                ),

            })

        return normalized

    # -----------------------------------------------------
    # AVAILABILITY AND PRICE
    # -----------------------------------------------------

    def _stock_summary(self, stocks):

        prices = [
            stock["price"]
            for stock in stocks
            if stock["price"] is not None
        ]

        available = [
            stock
            for stock in stocks
            if stock["count"] > 0
        ]

        total_count = sum(
            stock["count"]
            for stock in stocks
        )

        delivery_values = [
            stock["delivery_days"]
            for stock in available
            if stock["delivery_days"] is not None
        ]

        if total_count > 0:

            availability = (
                f"В наличии: {total_count}"
            )

        elif stocks:

            availability = (
                "Нет подтверждённого остатка"
            )

        else:

            availability = (
                "Данные об остатках не предоставлены"
            )

        return {

            "price": (
                min(prices)
                if prices
                else None
            ),

            "availability": availability,

            "stock_count": total_count,

            "has_stock": total_count > 0,

            "delivery_days": (
                min(delivery_values)
                if delivery_values
                else None
            ),

        }

    # -----------------------------------------------------
    # ANALOGS
    # -----------------------------------------------------

    def _normalize_analog(
        self,
        raw_part,
        oem_reference=None,
    ):

        part = to_dict(raw_part)

        stocks = self._normalize_stocks(
            part
        )

        summary = self._stock_summary(
            stocks
        )

        result = {

            "article": clean_text(
                get_value(
                    part,
                    "partnumber",
                )
            ),

            "brand": clean_text(
                get_value(
                    part,
                    "brand",
                )
            ),

            "name": clean_text(
                get_value(
                    part,
                    "name",
                    default="Без названия",
                )
            ),

            "price": summary["price"],

            "availability": summary["availability"],

            "stock_count": summary["stock_count"],

            "has_stock": summary["has_stock"],

            "delivery_days": summary["delivery_days"],

            "stocks": stocks,

            "fitment": (
                "Совместимость требует проверки"
            ),

            "fitment_verified": False,

            "oem_reference": oem_reference,

            "oem_article": None,

            "supplier": "ROSSKO",

            "supplier_source": "ROSSKO",

        }

        if is_automaker(result.get("brand")):
            result.update(automaker_cross_classification())
        else:
            result.update(analog_classification())

        apply_oem_relationship_evidence(
            result,
            oem_reference=oem_reference,
        )
        return result

    # -----------------------------------------------------
    # MAIN PART
    # -----------------------------------------------------

    def _normalize_part(
        self,
        raw_part,
        query,
        query_type=None,
    ):

        part = to_dict(raw_part)

        stocks = self._normalize_stocks(
            part
        )

        summary = self._stock_summary(
            stocks
        )

        crosses = get_items(
            part,
            "crosses",
            "Part",
        )

        normalized_query_type = normalize_query_type(
            query_type
        )

        # Исходный запрос сохраняется отдельно.
        # Сам по себе OEM-запрос не доказывает,
        # что найденный производитель является OEM.
        oem_reference = (
            query
            if normalized_query_type == "oem"
            else None
        )

        analogs = []

        for raw_cross in crosses:

            analog = self._normalize_analog(
                raw_cross,
                oem_reference=oem_reference,
            )

            if analog.get("article"):
                analogs.append(analog)

        result = {

            "name": clean_text(
                get_value(
                    part,
                    "name",
                    default="Без названия",
                )
            ),

            "article": clean_text(
                get_value(
                    part,
                    "partnumber",
                )
            ),

            "brand": clean_text(
                get_value(
                    part,
                    "brand",
                )
            ),

            "guid": clean_text(
                get_value(
                    part,
                    "guid",
                )
            ),

            "price": summary["price"],

            "availability": summary["availability"],

            "stock_count": summary["stock_count"],

            "has_stock": summary["has_stock"],

            "delivery_days": summary["delivery_days"],

            "stocks": stocks,

            "analogs": analogs,

            "analogs_count": len(analogs),

            "fitment": (
                "Совместимость требует проверки"
            ),

            "fitment_verified": False,

            "status": "Получено от ROSSKO",

            "searched_for": query,

            "query_type": normalized_query_type,

            "oem_reference": oem_reference,

            "oem_article": None,

            "supplier": "ROSSKO",

            "supplier_source": "ROSSKO",

        }

        # Оригинал подтверждаем только при точном совпадении
        # артикула с OEM-запросом и распознанном автопроизводителе.
        exact_oem = (
            normalized_query_type == "oem"
            and normalize_brand(result.get("article"))
            == normalize_brand(query)
        )
        if exact_oem and is_automaker(result.get("brand")):
            result.update(original_classification(result.get("brand")))
        else:
            result.update(unknown_classification())

        return result


# ---------------------------------------------------------
# PUBLIC SEARCH FUNCTION
# ---------------------------------------------------------

def search_rossko(query, query_type=None):

    client = RosskoClient.from_env()

    return client.search(
        query,
        query_type=query_type,
    )



