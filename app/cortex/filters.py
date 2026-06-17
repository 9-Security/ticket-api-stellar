"""Filter helpers aligned with Cortex XDR public API request_data shape."""

from __future__ import annotations

from enum import Enum
from typing import Any


def filter_item(field: str, operator: str, value: Any) -> dict[str, Any]:
    return {"field": field, "operator": operator, "value": _normalize_filter_value(value)}


def filter_gte_lte(field: str, value: Any, *, gte: bool) -> dict[str, Any]:
    return filter_item(field, "gte" if gte else "lte", value)


def filter_eq_neq(field: str, value: Any, *, equal: bool) -> dict[str, Any]:
    return filter_item(field, "eq" if equal else "neq", value)


def filter_in_contains(field: str, value: Any, *, contains: bool) -> dict[str, Any]:
    return filter_item(field, "contains" if contains else "in", value)


def build_request_data(
    *,
    filters: list[dict[str, Any]] | None = None,
    sort: dict[str, Any] | None = None,
    search_from: int | None = None,
    search_to: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    inner: dict[str, Any] = {}
    if filters:
        inner["filters"] = filters
    if sort is not None:
        inner["sort"] = sort
    if search_from is not None:
        inner["search_from"] = search_from
    if search_to is not None:
        inner["search_to"] = search_to
    if extra:
        inner.update(extra)
    return {"request_data": inner}


def _normalize_filter_value(value: Any) -> Any:
    if isinstance(value, list):
        return [_normalize_filter_value(v) for v in value]
    if isinstance(value, Enum):
        return value.value
    return value
