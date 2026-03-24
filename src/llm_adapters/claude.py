"""Claude LLM adapter using Anthropic SDK."""

import os
import time
from typing import List, Dict, Any

import anthropic

from .base import LLMAdapter


class ClaudeAdapter(LLMAdapter):
    """Claude adapter for summarizing Slack messages."""

    def __init__(
        self,
        api_key: str = None,
        model: str = "claude-sonnet-4-20250514",
        rate_limit_sec: int = 10,
        user_map=None,
    ):
        super().__init__(user_map=user_map)
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError("ANTHROPIC_API_KEY is required")

        self.client = anthropic.Anthropic(api_key=self.api_key)
        self.model = model
        self.rate_limit_sec = rate_limit_sec
        self._last_call_time = 0

    def _wait_for_rate_limit(self) -> None:
        """Wait if necessary to respect rate limit."""
        elapsed = time.time() - self._last_call_time
        if elapsed < self.rate_limit_sec:
            time.sleep(self.rate_limit_sec - elapsed)

    def summarize(self, messages: List[Dict[str, Any]], channel_name: str) -> str:
        """Summarize Slack messages using Claude."""
        if not messages:
            return "No new messages."

        self._wait_for_rate_limit()

        formatted = self.format_messages(messages)

        prompt = f"""Summarize the following Slack messages from #{channel_name}.
Focus on:
- Key decisions made
- Action items
- Important announcements
- Notable discussions

Be concise but capture all important information.

Messages:
{formatted}

Summary:"""

        response = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}]
        )

        self._last_call_time = time.time()

        return response.content[0].text
