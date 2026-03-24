"""Raw Slack output: mỗi channel một file `<name>__messages.md` + `_fetch_run.md` (log run)."""

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from slack_format import format_slack_ts_vnt, resolve_mentions, user_label

_CHANNEL_FILE_SUFFIX = "__messages.md"

_LABEL_CHANNEL = "Channel"
_LABEL_THREAD = "Thread"
# Thread replies: thụt 4 space cho cả dòng tiêu đề lẫn từng dòng nội dung.
_THREAD_INDENT = "    "


def _safe_channel_filename_segment(name: str) -> str:
    """Tên channel Slack hợp lệ; tránh ký tự path không an toàn."""
    bad = '<>:"/\\|?*\x00'
    out = "".join("_" if c in bad else c for c in (name or "").strip())
    return out or "unknown"


def _write_thread_reply_block(
    f,
    user_display: str,
    ts: str,
    body: str,
) -> None:
    """Một reply trong thread: 4 space + ↳ header; mọi dòng body cùng thụt 4 space."""
    line1 = f"↳ **[{_LABEL_THREAD}]** **[{user_display}]** ({ts})"
    f.write(_THREAD_INDENT + line1 + "\n")
    if body:
        for line in body.splitlines():
            f.write(_THREAD_INDENT + line + "\n")
    f.write("\n")


class PerChannelSlackWriter:
    """Ghi raw theo từng channel + file `_fetch_run.md` cho log run."""

    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)
        self.run_log_name = "_fetch_run.md"

    def begin_run(self) -> None:
        """Tạo thư mục, ghi header run mới.

        Không xóa ``*__messages.md`` — mỗi channel chỉ bị ghi đè khi run có fetch
        channel đó; file các channel khác giữ nguyên.
        """
        self.output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        (self.output_dir / self.run_log_name).write_text(
            f"# Slack fetch — {ts}\n\n",
            encoding="utf-8",
        )

    def _append_run_log(self, text: str) -> None:
        path = self.output_dir / self.run_log_name
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)

    def write_status(self, status: str) -> None:
        self._append_run_log(f"> {status}\n\n")

    def write_channels(self, channels: List[Dict[str, Any]]) -> None:
        self._append_run_log(f"## Found {len(channels)} channels\n\n")
        for ch in channels:
            self._append_run_log(f"- #{ch['name']}\n")
        self._append_run_log("\n---\n\n")

    def channel_file_path(self, channel_name: str) -> Path:
        base = _safe_channel_filename_segment(channel_name)
        return self.output_dir / f"{base}{_CHANNEL_FILE_SUFFIX}"

    def write_channel_messages(
        self,
        channel_name: str,
        message_count: int,
        messages: List[Dict[str, Any]],
        user_map: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> None:
        """Ghi toàn bộ nội dung một channel vào một file (run này)."""
        um = user_map or {}
        path = self.channel_file_path(channel_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(
                f"# {_LABEL_CHANNEL} — #{channel_name} ({message_count} messages)\n\n"
            )
            for msg in messages:
                user = msg.get("user", "unknown")
                text = resolve_mentions(msg.get("text", ""), um)
                ts = format_slack_ts_vnt(str(msg.get("ts", "")))
                replies = msg.get("replies") or []
                root_label = _LABEL_THREAD if replies else _LABEL_CHANNEL
                ud = user_label(user, um)
                f.write(f"**[{root_label}]** **[{ud}]** ({ts})\n{text}\n\n")
                for reply in replies:
                    ru = reply.get("user", "unknown")
                    rt = resolve_mentions(reply.get("text", ""), um)
                    rts = format_slack_ts_vnt(str(reply.get("ts", "")))
                    _write_thread_reply_block(f, user_label(ru, um), rts, rt)
            f.write("---\n\n")
