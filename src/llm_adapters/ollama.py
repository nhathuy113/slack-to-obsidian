"""Ollama LLM adapter using OpenAI-compatible API."""

import os
import time
from typing import List, Dict, Any

import httpx

from .base import LLMAdapter


class OllamaAdapter(LLMAdapter):
    """Ollama adapter for summarizing Slack messages."""

    def __init__(
        self,
        base_url: str = None,
        model: str = None,
        user_map=None,
    ):
        super().__init__(user_map=user_map)
        base = base_url or os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
        # Ensure /v1 suffix for OpenAI-compatible API
        self.base_url = base.rstrip("/")
        if not self.base_url.endswith("/v1"):
            self.base_url += "/v1"
        self.model = model or os.getenv("OLLAMA_MODEL", "llama3.2")
        self._http_timeout = float(os.getenv("OLLAMA_HTTP_TIMEOUT_SEC", "1800"))

    def summarize(self, messages: List[Dict[str, Any]], channel_name: str) -> str:
        """Summarize Slack messages using Ollama."""
        if not messages:
            return "No new messages."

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

        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = httpx.post(
                    f"{self.base_url}/chat/completions",
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 1024
                    },
                    timeout=self._http_timeout,
                )
                response.raise_for_status()
                data = response.json()
                return data["choices"][0]["message"]["content"]
            except (httpx.RemoteProtocolError, httpx.ConnectError) as e:
                if attempt < max_retries - 1:
                    wait = (attempt + 1) * 10
                    print(f"Ollama error: {e}. Retrying in {wait}s...")
                    time.sleep(wait)
                else:
                    raise
