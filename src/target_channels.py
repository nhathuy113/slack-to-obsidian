"""Channel targeting: channels_target.yml (whitelist-fetch_daily / critical-fetch_all / blacklist)
and channels_mapping.yml (name ↔ id, auto-generated)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, NamedTuple

import yaml


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

class ChannelTarget(NamedTuple):
    channel: Dict[str, Any]
    mode: str  # "whitelist-fetch_daily" | "critical-fetch_all"


def _normalize_run_mode(run_mode: str) -> tuple[str, ...]:
    """Trả về tuple thứ tự mode cần chạy. Raise ValueError nếu sai."""
    rm = (run_mode or "all").strip().lower()
    if rm in ("all", ""):
        return ("critical-fetch_all", "whitelist-fetch_daily")
    if rm in ("whitelist-fetch_daily", "whitelist_daily", "daily"):
        return ("whitelist-fetch_daily",)
    if rm in ("critical-fetch_all", "critical"):
        return ("critical-fetch_all",)
    raise ValueError(
        f"CHANNEL_RUN_MODE không hợp lệ: {run_mode!r}. "
        "Dùng: all | whitelist-fetch_daily | critical-fetch_all "
        "(alias: daily | critical)"
    )


# ---------------------------------------------------------------------------
# channels_mapping.yml  (auto-generated: name → id)
# ---------------------------------------------------------------------------

def read_mapping(path: Path) -> Dict[str, str]:
    """name → id dict."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if k and v}


def write_mapping(path: Path, channels: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mapping = {c["name"]: c["id"] for c in channels}
    content = yaml.dump(mapping, default_flow_style=False, allow_unicode=True, sort_keys=True)
    path.write_text(
        "# Auto-generated: channel name → channel ID.  Không cần sửa tay.\n" + content,
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# channels_target.yml  (user-editable)
# ---------------------------------------------------------------------------

_KEYS = ("whitelist-fetch_daily", "critical-fetch_all", "blacklist-ignore_fetch")

_DEFAULT_TARGET = """\
# Sửa file này để chọn channel cần sync.
# - whitelist-fetch_daily: fetch tin nhắn 1 ngày gần nhất.
# - critical-fetch_all:    fetch toàn bộ tin nhắn (không giới hạn thời gian).
# - blacklist-ignore_fetch: bỏ qua hoàn toàn.
# Channel không nằm trong list nào sẽ bị bỏ qua.

whitelist-fetch_daily: []

critical-fetch_all: []

blacklist-ignore_fetch: []
"""


def read_target(path: Path) -> Dict[str, List[str]]:
    """Return dict keyed by _KEYS — all channel names."""
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, List[str]] = {}
    for key in _KEYS:
        val = raw.get(key)
        if isinstance(val, list):
            out[key] = [str(v).strip() for v in val if str(v).strip()]
        else:
            out[key] = []
    return out


def write_target(path: Path, channels: List[Dict[str, Any]]) -> None:
    """Lần đầu: tất cả channel → whitelist-fetch_daily."""
    path.parent.mkdir(parents=True, exist_ok=True)
    names = [c["name"] for c in channels]
    data = {
        "whitelist-fetch_daily": names,
        "critical-fetch_all": [],
        "blacklist-ignore_fetch": [],
    }
    header = (
        "# Sửa file này để chọn channel cần sync.\n"
        "# - whitelist-fetch_daily: fetch tin nhắn 1 ngày gần nhất.\n"
        "# - critical-fetch_all:    fetch toàn bộ tin nhắn (không giới hạn thời gian).\n"
        "# - blacklist-ignore_fetch: bỏ qua hoàn toàn.\n"
        "# Channel không nằm trong list nào sẽ bị bỏ qua.\n\n"
    )
    body = yaml.dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False)
    path.write_text(header + body, encoding="utf-8")


def write_default_target(path: Path) -> None:
    """Write empty template so user can fill in."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_DEFAULT_TARGET, encoding="utf-8")


# ---------------------------------------------------------------------------
# Resolve names → channels with mode
# ---------------------------------------------------------------------------

def resolve_targets(
    target: Dict[str, List[str]],
    all_channels: List[Dict[str, Any]],
    run_mode: str = "all",
) -> List[ChannelTarget]:
    """Map names from channels_target.yml → channel dicts + mode.

    ``run_mode``: ``all`` | ``whitelist-fetch_daily`` | ``critical-fetch_all`` (xem _normalize_run_mode).

    Blacklisted channels are excluded.  Unknown names warned on stderr.
    """
    by_name = {c["name"]: c for c in all_channels}
    blacklist = set(target.get("blacklist-ignore_fetch", []))
    seen: set = set()
    out: List[ChannelTarget] = []

    for mode in _normalize_run_mode(run_mode):
        for name in target.get(mode, []):
            if name in seen or name in blacklist:
                continue
            seen.add(name)
            ch = by_name.get(name)
            if ch:
                out.append(ChannelTarget(channel=ch, mode=mode))
            else:
                print(
                    f"Warning: #{name} không có trong workspace, bỏ qua.",
                    file=sys.stderr,
                )
    return out
