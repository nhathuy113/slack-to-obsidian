"""Hiển thị Slack: user label, mention resolve, timestamp → giờ VN (Asia/Ho_Chi_Minh)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Dict

from zoneinfo import ZoneInfo

VNT = ZoneInfo("Asia/Ho_Chi_Minh")

_MENTION_RE = re.compile(r"<@(U[A-Z0-9]+)(?:\|[^>]+)?>")


def user_label(user_id: str, user_map: Dict[str, Dict[str, str]]) -> str:
    """Ưu tiên display_name → real_name → name; không có thì giữ user_id."""
    if not user_id or user_id == "unknown":
        return user_id
    entry = user_map.get(user_id)
    if not entry:
        return user_id
    for key in ("display_name", "real_name", "name"):
        v = (entry.get(key) or "").strip()
        if v:
            return v
    return user_id


def resolve_mentions(text: str, user_map: Dict[str, Dict[str, str]]) -> str:
    """Thay <@U…> / <@U…|handle> bằng @Tên hiển thị."""

    if not text:
        return ""
    if not user_map:
        return text

    def repl(m: re.Match[str]) -> str:
        uid = m.group(1)
        return f"@{user_label(uid, user_map)}"

    return _MENTION_RE.sub(repl, text)


def format_slack_ts_vnt(ts: str) -> str:
    """Slack ts (Unix float string) → dd/mm/yyyy HH:mm:ss, múi giờ VN (24h)."""
    if not ts:
        return ""
    try:
        sec = float(ts)
    except (TypeError, ValueError):
        return str(ts)
    dt = datetime.fromtimestamp(sec, tz=VNT)
    return dt.strftime("%d/%m/%Y %H:%M:%S")
