"""Abstract base class for LLM adapters."""

from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional

from slack_format import format_slack_ts_vnt, resolve_mentions, user_label


class LLMAdapter(ABC):
    """Abstract base class for LLM adapters."""

    def __init__(self, user_map: Optional[Dict[str, Dict[str, str]]] = None) -> None:
        self._user_map: Dict[str, Dict[str, str]] = user_map or {}

    @abstractmethod
    def summarize(self, messages: List[Dict[str, Any]], channel_name: str) -> str:
        """Summarize a list of Slack messages.

        Args:
            messages: List of Slack message objects
            channel_name: Name of the channel

        Returns:
            Summary string
        """
        pass

    def format_messages(self, messages: List[Dict[str, Any]]) -> str:
        """Format messages for the LLM prompt (Channel / Thread + thụt 4 space cho reply)."""
        um = self._user_map
        ind = "    "
        formatted = []
        for msg in messages:
            user = msg.get("user", "unknown")
            text = resolve_mentions(msg.get("text", ""), um)
            ts = format_slack_ts_vnt(str(msg.get("ts", "")))
            replies = msg.get("replies") or []
            root = "Thread" if replies else "Channel"
            formatted.append(f"[{root}] [{user_label(user, um)}] ({ts}): {text}")
            for reply in replies:
                ru = reply.get("user", "unknown")
                rt = resolve_mentions(reply.get("text", ""), um)
                rts = format_slack_ts_vnt(str(reply.get("ts", "")))
                rul = user_label(ru, um)
                head = f"{ind}↳ [Thread] [{rul}] ({rts}): "
                if not rt:
                    formatted.append(head.rstrip())
                    continue
                lines = rt.splitlines()
                formatted.append(head + lines[0])
                for line in lines[1:]:
                    formatted.append(ind + line)
        return "\n".join(formatted)
