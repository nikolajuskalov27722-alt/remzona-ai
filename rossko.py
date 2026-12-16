
import os
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from zeep import Client
from zeep.helpers import serialize_object
from zeep.transports import Transport


BASE_URL = "https://api.rossko.ru/service/v2.1"


class RosskoNotConfigured(RuntimeError):
    pass


class RosskoAPIError(RuntimeError):
    pass


@lru_cache(maxsize=2)
def get_soap_client(service_name):
    wsdl = f"{BASE_URL}/{service_name}?wsdl"
    transport = Transport(
        timeout=20,
        operation_timeout=30,
    )
    return Client(
        wsdl=wsdl,
        transport=transport,
    )


def to_dict(value):
    if value is None:
        return {}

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

    wanted = {str(name).lower() for name in names}

    for key, value in data.items():
        if str(key).lower() in wanted:
            return value

    return default


def get_items(data, container_name, item_name):
    container = get_value(data, container_name)

    if container is None:
        return []

    if isinstance(container, list):
        return container

    if isinstance(container, dict):
        items = get_value(container, item_name)

        if items is None:
            return []

        return items if isinstance(items, list) else [items]

    return []


def find_result(data, result_name):
    data = to_dict(data)

    result = get_value(data, result_name)

    if result is not None:
        return to_dict(result)

    for value in data.values():
        if isinstance(value, dict):
            result = find_result(value, result_name)

            if result:
                return result

    return {}


def parse_number(value):
    if value is None or isinstance(value, bool):
        return None

    try:
        normalized = str(value).strip().replace(",", ".")

        if not normalized:
            return None

        number = Decimal(normalized)

        if not number.is_finite():
            return None

        return number

    except (InvalidOperation, ValueError, TypeError):
        return None


def parse_count(value):
    number = parse_number(value)

    if number is None or number < 0:
        return 0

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

        return cls(key1, key2)

    def get_pickup_delivery_id(self):
        try:
            client = get_soap_client("GetCheckoutDetails")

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
                "Success",
                default=False,
            )

            if not success_value(success):
                message = get_value(
                    result,
                    "message",
                    "Message",
                    default="Не удалось получить настройки ROSSKO.",
                )
                raise RosskoAPIError(str(message))

            deliveries = get_items(
                result,
                "DeliveryType",
                "delivery",
            )

            for delivery in deliveries:
                delivery = to_dict(delivery)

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
            raise RosskoAPIError(
                f"Ошибка получения настроек ROSSKO: {error}"
            ) from error

    def search(self, query):
        query = str(query).strip()

        if len(query) < 2:
            raise ValueError(
                "Поисковый запрос слишком короткий."
            )

        try:
            delivery_id = self.get_pickup_delivery_id()

            client = get_soap_client("GetSearch")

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
                "Success",
                default=False,
            )

            if not success_value(success):
                message = get_value(
                    result,
                    "message",
                    "Message",
                    default="ROSSKO не выполнил поиск.",
                )
                raise RosskoAPIError(str(message))

            parts = get_items(
                result,
                "PartsList",
                "Part",
            )

            return [
                self._normalize_part(part, query)
                for part in parts
            ]

        except (RosskoAPIError, ValueError):
            raise

        except Exception as error:
            raise RosskoAPIError(
                f"Ошибка поиска ROSSKO: {error}"
            ) from error

    def _normalize_part(self, raw_part, query):
        part = to_dict(raw_part)

        stocks = get_items(
            part,
            "stocks",
            "stock",
        )

        normalized_stocks = []

        for raw_stock in stocks:
            stock = to_dict(raw_stock)

            count = parse_count(
                get_value(
                    stock,
                    "count",
                    default=0,
                )
            )

            price_value = parse_number(
                get_value(stock, "price")
            )

            normalized_stocks.append({
                "stock_id": get_value(stock, "id"),
                "price": (
                    float(price_value)
                    if price_value is not None
                    else None
                ),
                "count": count,
                "delivery_days": get_value(
                    stock,
                    "delivery",
                ),
                "description": get_value(
                    stock,
                    "description",
                ),
                "extra": get_value(
                    stock,
                    "extra",
                ),
            })

        available = [
            stock
            for stock in normalized_stocks
            if stock["count"] > 0
        ]

        prices = [
            stock["price"]
            for stock in available
            if stock["price"] is not None
        ]

        total_count = sum(
            stock["count"]
            for stock in normalized_stocks
        )

        if total_count > 0:
            availability = f"В наличии: {total_count}"
        else:
            availability = "Нет подтверждённого остатка"

        crosses = get_items(
            part,
            "crosses",
            "Part",
        )

        analogs = []

        for raw_cross in crosses:
            cross = to_dict(raw_cross)

            analogs.append({
                "article": get_value(
                    cross,
                    "partnumber",
                ),
                "brand": get_value(
                    cross,
                    "brand",
                ),
                "name": get_value(
                    cross,
                    "name",
                ),
                "fitment_verified": False,
            })

        brand = get_value(
            part,
            "brand",
        )

        return {
            "name": get_value(
                part,
                "name",
                default="Без названия",
            ),
            "article": get_value(
                part,
                "partnumber",
            ),
            "brand": brand,
            "price": min(prices) if prices else None,
            "availability": availability,
            "stock_count": total_count,
            "has_stock": total_count > 0,
            "analogs": analogs,
            "analogs_count": len(analogs),
            "fitment": "Совместимость требует проверки",
            "fitment_verified": False,
            "status": "Получено от ROSSKO",
            "searched_for": query,
            "query_type": "rossko",
            "stocks": normalized_stocks,
        }
