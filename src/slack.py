"""Slack API client for fetching channels and messages."""

import math
import os
import time

from step_log import step_log
from typing import List, Dict, Any, Optional, Tuple
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError


class SlackClient:
    """Client for fetching Slack channels and messages."""

    def __init__(self, token: str = None):
        self.token = token or os.getenv("SLACK_TOKEN")
        if not self.token:
            raise ValueError("SLACK_TOKEN is required")
        self.client = WebClient(token=self.token)

    def _retry_after_seconds(self, e: SlackApiError) -> Tuple[int, str]:
        """Lấy thời gian chờ từ Slack (không hardcode trừ khi API không gửi gì).

        Thứ tự: JSON ``retry_after`` (Web API chuẩn) → header ``Retry-After`` (mọi kiểu chữ)
        → env ``SLACK_RATE_LIMIT_RETRY_AFTER_FALLBACK``.
        """
        resp = e.response
        data = getattr(resp, "data", None)
        if not isinstance(data, dict):
            data = {}

        # 1) Body — Slack gửi retry_after (giây) khi ratelimited
        if data.get("retry_after") is not None:
            try:
                sec = max(1, int(math.ceil(float(data["retry_after"]))))
                return sec, "json.retry_after"
            except (TypeError, ValueError):
                pass

        # 2) HTTP headers (429 / một số client)
        headers = getattr(resp, "headers", None)
        if isinstance(headers, dict):
            lower = {str(k).lower(): v for k, v in headers.items()}
            for hk in ("retry-after", "x-slack-retry-after"):
                if hk in lower and lower[hk] is not None:
                    try:
                        sec = max(1, int(math.ceil(float(lower[hk]))))
                        return sec, f"header.{hk}"
                    except (TypeError, ValueError):
                        pass

        fb = max(1, int(os.getenv("SLACK_RATE_LIMIT_RETRY_AFTER_FALLBACK", "30")))
        return fb, "fallback"

    def _retry_on_ratelimit(self, func, max_retries: int = None):
        """Retry khi ratelimited — quota thấp cần nhiều lần chờ Retry-After."""
        if max_retries is None:
            max_retries = int(os.getenv("SLACK_RATE_LIMIT_MAX_RETRIES", "30"))
        last_exc: Optional[SlackApiError] = None
        for attempt in range(max_retries):
            try:
                return func()
            except SlackApiError as e:
                last_exc = e
                if e.response["error"] == "ratelimited":
                    wait, src = self._retry_after_seconds(e)
                    print(
                        f"Rate limited. Chờ {wait}s (nguồn: {src})... "
                        f"({attempt + 1}/{max_retries})"
                    )
                    time.sleep(wait)
                else:
                    raise
        assert last_exc is not None
        raise SlackApiError("Max retries exceeded", response=last_exc.response)

    def get_channels(self, starred_first: bool = True) -> List[Dict[str, Any]]:
        """Get all channels the user is a member of, starred first."""
        channels = []
        cursor = None

        try:
            while True:
                response = self._retry_on_ratelimit(
                    lambda: self.client.conversations_list(
                        types="public_channel,private_channel",
                        exclude_archived=True,
                        cursor=cursor
                    )
                )
                channels.extend(response["channels"])
                cursor = response.get("response_metadata", {}).get("next_cursor")
                if not cursor:
                    break
        except SlackApiError as e:
            if e.response["error"] == "missing_scope":
                needed = e.response.get("needed", "unknown")
                raise ValueError(
                    f"Slack token missing scopes. Needed: {needed}\n"
                    "Update permissions at https://api.slack.com/apps"
                ) from e
            raise

        if starred_first:
            starred = self._get_starred_channels()
            starred_ids = {item["channel"] for item in starred if "channel" in item}
            channels.sort(key=lambda c: (c["id"] not in starred_ids, c["name"]))

        return channels

    def get_all_users(self) -> List[Dict[str, Any]]:
        """users.list (paginate) — cần scope ``users:read``."""
        members: List[Dict[str, Any]] = []
        cursor = None
        try:
            while True:
                kwargs: Dict[str, Any] = {"limit": 200}
                if cursor:
                    kwargs["cursor"] = cursor
                kw = dict(kwargs)
                response = self._retry_on_ratelimit(
                    lambda: self.client.users_list(**kw)
                )
                members.extend(response.get("members", []))
                cursor = response.get("response_metadata", {}).get("next_cursor")
                if not cursor:
                    break
        except SlackApiError as e:
            if e.response["error"] == "missing_scope":
                needed = e.response.get("needed", "unknown")
                raise ValueError(
                    f"Slack token missing scopes for users.list. Needed: {needed}\n"
                    "Update permissions at https://api.slack.com/apps"
                ) from e
            raise
        return members

    def _get_starred_channels(self) -> List[Dict[str, Any]]:
        """Get starred items (channels)."""
        try:
            response = self.client.stars_list()
            return [item for item in response.get("items", []) if item.get("type") == "channel"]
        except SlackApiError:
            return []

    @staticmethod
    def _is_plain_message(m: Dict[str, Any]) -> bool:
        return m.get("type") == "message" and "subtype" not in m

    def _get_thread_replies(self, channel_id: str, thread_ts: str) -> List[Dict[str, Any]]:
        """Fetch replies in a thread (excludes parent; same filters as channel history)."""
        out: List[Dict[str, Any]] = []
        cursor = None
        while True:
            kwargs: Dict[str, Any] = {
                "channel": channel_id,
                "ts": thread_ts,
                "limit": 200,
            }
            if cursor:
                kwargs["cursor"] = cursor

            response = self._retry_on_ratelimit(
                lambda: self.client.conversations_replies(**kwargs)
            )
            batch = response.get("messages", [])
            if not batch:
                break
            # First item on first page is the parent message
            if cursor is None and batch[0].get("ts") == thread_ts:
                batch = batch[1:]
            for m in batch:
                if self._is_plain_message(m):
                    out.append(m)
            cursor = response.get("response_metadata", {}).get("next_cursor")
            if not cursor:
                break
        return out

    def get_messages(
        self,
        channel_id: str,
        limit: int = 100,
        oldest: str = None
    ) -> List[Dict[str, Any]]:
        """Fetch messages from a channel; threads include nested ``replies`` lists.

        Paginate ``conversations.history`` đến hết (cursor) để không giới hạn 1 trang.
        """
        try:
            step_log(
                f"[step] slack.get_messages START channel_id={channel_id} "
                f"oldest={oldest!r}"
            )
            messages: List[Dict[str, Any]] = []
            cursor = None
            raw_batch_total = 0
            page = 0
            while True:
                page += 1
                kwargs: Dict[str, Any] = {
                    "channel": channel_id,
                    "limit": limit,
                }
                if oldest:
                    kwargs["oldest"] = oldest
                if cursor:
                    kwargs["cursor"] = cursor
                kw = dict(kwargs)
                step_log(
                    f"[step] slack.conversations.history page={page} channel_id={channel_id} "
                    f"cursor={'set' if cursor else 'none'}"
                )
                response = self._retry_on_ratelimit(
                    lambda: self.client.conversations_history(**kw)
                )
                batch = response.get("messages", [])
                raw_batch_total += len(batch)
                messages.extend([m for m in batch if self._is_plain_message(m)])
                cursor = response.get("response_metadata", {}).get("next_cursor")
                if not cursor:
                    break

            step_log(
                f"[step] slack.conversations.history DONE channel_id={channel_id} "
                f"raw={raw_batch_total} plain={len(messages)} pages={page}"
            )

            if os.getenv("SLACK_DEBUG", "").lower() in ("1", "true", "yes"):
                print(
                    f"[DEBUG] conversations.history done: channel_id={channel_id} "
                    f"raw_msgs={raw_batch_total} plain_msgs={len(messages)} oldest={oldest!r}"
                )

            for m in messages:
                rc = m.get("reply_count") or 0
                try:
                    rc = int(rc)
                except (TypeError, ValueError):
                    rc = 0
                if rc == 0:
                    m["replies"] = []

            thread_parents = [
                m for m in messages if int(m.get("reply_count") or 0) > 0
            ]
            nthr = len(thread_parents)
            step_log(
                f"[step] slack.conversations.replies PLAN channel_id={channel_id} "
                f"threads_with_replies={nthr}"
            )
            for i, m in enumerate(thread_parents, 1):
                ts = m["ts"]
                step_log(
                    f"[step] slack.conversations.replies FETCH {i}/{nthr} "
                    f"channel_id={channel_id} thread_ts={ts}"
                )
                m["replies"] = self._get_thread_replies(channel_id, ts)

            if os.getenv("SLACK_DEBUG", "").lower() in ("1", "true", "yes"):
                print(
                    f"[DEBUG] get_messages return: channel_id={channel_id} "
                    f"top_level={len(messages)} with_thread_replies="
                    f"{sum(1 for x in messages if x.get('replies'))}"
                )
            step_log(
                f"[step] slack.get_messages DONE channel_id={channel_id} "
                f"top_level={len(messages)}"
            )
            return messages

        except SlackApiError as e:
            step_log(
                f"[step] slack.get_messages FAIL channel_id={channel_id} "
                f"SlackApiError={e.response.get('error')!r}"
            )
            err = e.response["error"]
            if err == "channel_not_found":
                if os.getenv("SLACK_DEBUG", "").lower() in ("1", "true", "yes"):
                    print(
                        f"[DEBUG] conversations.history channel_not_found: channel_id={channel_id}"
                    )
                return []
            if os.getenv("SLACK_DEBUG", "").lower() in ("1", "true", "yes"):
                print(
                    f"[DEBUG] conversations.history SlackApiError: channel_id={channel_id} "
                    f"error={err!r}"
                )
            raise
        except Exception as e:
            step_log(
                f"[step] slack.get_messages FAIL channel_id={channel_id} "
                f"{type(e).__name__}: {e!r}"
            )
            raise

    def get_channel_name(self, channel_id: str) -> str:
        """Get channel name by ID."""
        try:
            response = self.client.conversations_info(channel=channel_id)
            return response["channel"]["name"]
        except SlackApiError:
            return channel_id
