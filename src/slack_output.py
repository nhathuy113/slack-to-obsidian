"""Raw Slack output: mỗi channel một file `<name>__messages.md` + `_fetch_run.md` (log run)."""

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

# Phải trùng pattern xóa đầu run — tránh xóa nhầm llm_messages.md (chỉ *__messages.md).
_CHANNEL_FILE_SUFFIX = "__messages.md"


def _safe_channel_filename_segment(name: str) -> str:
    """Tên channel Slack hợp lệ; tránh ký tự path không an toàn."""
    bad = '<>:"/\\|?*\x00'
    out = "".join("_" if c in bad else c for c in (name or "").strip())
    return out or "unknown"


class PerChannelSlackWriter:
    """Ghi raw theo từng channel + file `_fetch_run.md` cho log run."""

    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)
        self.run_log_name = "_fetch_run.md"

    def begin_run(self) -> None:
        """Tạo thư mục, xóa *__messages.md run trước, ghi header run mới."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for p in self.output_dir.glob(f"*{_CHANNEL_FILE_SUFFIX}"):
            try:
                p.unlink()
            except OSError:
                pass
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
    ) -> None:
        """Ghi toàn bộ nội dung một channel vào một file (run này)."""
        path = self.channel_file_path(channel_name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# #{channel_name} ({message_count} messages)\n\n")
            for msg in messages:
                user = msg.get("user", "unknown")
                text = msg.get("text", "")
                ts = msg.get("ts", "")
                f.write(f"**[{user}]** ({ts})\n{text}\n\n")
                for reply in msg.get("replies", []):
                    ru = reply.get("user", "unknown")
                    rt = reply.get("text", "")
                    rts = reply.get("ts", "")
                    f.write(f"  ↳ **[{ru}]** ({rts})\n{rt}\n\n")
            f.write("---\n\n")
