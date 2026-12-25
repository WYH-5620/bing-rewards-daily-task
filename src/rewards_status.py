from __future__ import annotations

import math
from typing import Any


class RewardsStatusError(Exception):
    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason


def _number(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _truth(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"true", "1", "yes"}


def parse_rewards_snapshot(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise RewardsStatusError("format", "账号状态响应格式异常")
    info = data.get("userInfo") or {}
    if not data.get("isRewardsUser") or info.get("errorCode"):
        raise RewardsStatusError("nosession", "微软账号尚未登录")
    promotions = info.get("promotions") or []
    level = next((item for item in promotions if item.get("name") == "level_info"), {})
    level_attrs = level.get("attributes") or {}
    search_candidates = [item for item in promotions if (item.get("attributes") or {}).get("type") == "search"]
    search = None
    if search_candidates:
        promo = search_candidates[0]
        if len(search_candidates) > 1:
            promo = next(
                (
                    item
                    for item in search_candidates
                    if "pc" in str(
                        (item.get("attributes") or {}).get("Classification.Tag") or item.get("name") or ""
                    ).lower()
                    and "mobile" not in str(
                        (item.get("attributes") or {}).get("Classification.Tag") or item.get("name") or ""
                    ).lower()
                ),
                promo,
            )
        attrs = promo.get("attributes") or {}
        progress = _number(attrs.get("progress"))
        maximum = _number(attrs.get("max")) or _number(attrs.get("originalmax"))
        base = _number(
            level_attrs.get("points_per_pc_search") or level_attrs.get("points_per_pc_search_new_levels")
        )
        multiplier = _number(attrs.get("SearchMultiplier"), 1) or 1
        per_search = max(0, base * multiplier)
        total = math.ceil(maximum / per_search) if per_search > 0 and maximum > 0 else 0
        current = min(total, progress // per_search) if per_search > 0 and total > 0 else 0
        remaining = math.ceil(max(0, maximum - progress) / per_search) if per_search > 0 else None
        search = {
            "progress": progress,
            "max": maximum,
            "per_search": per_search,
            "current": current,
            "total": total,
            "remaining": remaining,
            "complete": _truth(attrs.get("complete")) or (maximum > 0 and progress >= maximum),
        }
    return {
        "connected": True,
        "balance": _number(info.get("balance")),
        "today_points": _number(level_attrs.get("todays_points")),
        "search": search,
    }
