"""Abstract base class for LLM adapters."""

from abc import ABC, abstractmethod
from typing import List, Dict, Any


class LLMAdapter(ABC):
    """Abstract base class for LLM adapters."""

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
        """Format messages for the LLM prompt."""
        formatted = []
        for msg in messages:
            user = msg.get("user", "unknown")
            text = msg.get("text", "")
            formatted.append(f"[{user}]: {text}")
            for reply in msg.get("replies", []):
                ru = reply.get("user", "unknown")
                rt = reply.get("text", "")
                formatted.append(f"  ↳ [{ru}]: {rt}")
        return "\n".join(formatted)
