#!/usr/bin/env python3
"""Slack to Obsidian - Fetch, summarize, and save Slack messages."""

import sys
import os
import time
from pathlib import Path
from dotenv import load_dotenv

from db import SeenDB
from slack import SlackClient
from step_log import step_log
from vault import VaultWriter
from slack_output import PerChannelSlackWriter
from target_channels import (
    channels_from_mapping,
    mapping_files_ready,
    read_mapping,
    read_target,
    read_users_mapping,
    resolve_targets,
    write_mapping,
    write_target,
    write_users_mapping,
    user_map_from_members,
)
from llm_adapters.claude import ClaudeAdapter
from llm_adapters.ollama import OllamaAdapter

REPO_ROOT = Path(__file__).resolve().parent.parent


def get_llm_adapter(user_map=None):
    """Get LLM adapter based on LLM_PROVIDER env var."""
    provider = os.getenv("LLM_PROVIDER", "claude").lower()
    rate_limit = int(os.getenv("RATE_LIMIT_SEC", "10"))

    if provider == "ollama":
        return OllamaAdapter(user_map=user_map)
    else:
        return ClaudeAdapter(rate_limit_sec=rate_limit, user_map=user_map)


def use_llm_enabled() -> bool:
    """True only when USE_LLM=true in .env."""
    return os.getenv("USE_LLM", "false").lower() == "true"


def resolve_slack_output_dir(vault_path: str) -> Path:
    """Vault-side SLACK_OUTPUT: VAULT_PATH/SLACK_OUTPUT (or absolute SLACK_OUTPUT)."""
    raw = os.getenv("SLACK_OUTPUT", "SLACK_OUTPUT")
    p = Path(raw)
    if p.is_absolute():
        return p
    return Path(vault_path) / p


def repo_slack_output_dir() -> Path:
    """Repo-side SLACK_OUTPUT: always <project>/SLACK_OUTPUT."""
    raw = os.getenv("SLACK_OUTPUT", "SLACK_OUTPUT")
    p = Path(raw)
    if p.is_absolute():
        return p
    return REPO_ROOT / p


def collect_thread_timestamps(messages: list) -> list:
    out = []
    for m in messages:
        out.append(m["ts"])
        for r in m.get("replies", []):
            out.append(r["ts"])
    return out


def filter_messages_with_unseen(messages: list, unseen_ts: list) -> list:
    unseen = set(unseen_ts)
    out = []
    for m in messages:
        if m["ts"] in unseen:
            out.append(m)
            continue
        if any(r["ts"] in unseen for r in m.get("replies", [])):
            out.append(m)
    return out


def filter_messages_by_activity_cutoff(messages: list, cutoff_epoch: float) -> list:
    """Giữ thread/tin top-level nếu parent hoặc bất kỳ reply có ts >= cutoff_epoch (epoch Unix)."""
    out = []
    for m in messages:
        parent_ts = float(m["ts"])
        replies = m.get("replies") or []
        if parent_ts >= cutoff_epoch:
            out.append(m)
            continue
        if any(float(r["ts"]) >= cutoff_epoch for r in replies):
            out.append(m)
    return out


def _slack_debug() -> bool:
    return os.getenv("SLACK_DEBUG", "").lower() in ("1", "true", "yes")


def _refresh_channel_user_map() -> bool:
    """True → luôn gọi API channels + users (bỏ qua cache file)."""
    return os.getenv("REFRESH_CHANNEL_USER_MAP", "").lower() in ("1", "true", "yes", "on")


def _use_cached_channel_user_maps(mapping_yml: Path, users_mapping_yml: Path) -> bool:
    """SKIP_CHANNEL_USER_FETCH=true và có đủ file mapping hợp lệ → không gọi conversations.list / users.list."""
    if os.getenv("SKIP_CHANNEL_USER_FETCH", "false").lower() not in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return False
    ch = read_mapping(mapping_yml)
    um = read_users_mapping(users_mapping_yml)
    if not ch or not um:
        return False
    return True


def main():
    load_dotenv(REPO_ROOT / ".env")
    load_dotenv(REPO_ROOT / "src" / ".env")
    step_log("[step] main: dotenv loaded (repo + src/.env)")

    use_llm = use_llm_enabled()

    # Config
    vault_path = os.getenv("VAULT_PATH", "/home/huynn/Documents/Obsidian Vault")
    slack_sub = os.getenv("SLACK_OUTPUT", "SLACK_OUTPUT")
    # Raw: per-channel `<name>__messages.md` (không còn một file messages.md gộp)
    raw_messages_name = os.getenv("RAW_MESSAGES_FILE", "messages.md")
    raw_rel = str(Path(slack_sub) / raw_messages_name).replace("\\", "/")

    # LLM file (never same path as raw)
    llm_output_file = os.getenv("LLM_OUTPUT_FILE") or os.getenv("OUTPUT_FILE") or "SLACK_OUTPUT/llm_messages.md"
    llm_norm = llm_output_file.replace("\\", "/").lstrip("/")
    if llm_norm == raw_rel:
        llm_output_file = str(Path(slack_sub) / "llm_messages.md")
        print(f"Note: LLM output -> {llm_output_file} (trùng raw; dùng llm_messages).", file=sys.stderr)

    # Paths
    vault_out_dir = resolve_slack_output_dir(vault_path)
    repo_out_dir = repo_slack_output_dir()

    target_yml = repo_out_dir / "channels_target.yml"
    mapping_yml = repo_out_dir / "channels_mapping.yml"
    users_mapping_yml = repo_out_dir / "users_mapping.yml"

    # Init components
    db = SeenDB() if use_llm else None
    slack = SlackClient()
    vault_llm = VaultWriter(vault_path, llm_output_file)

    # Two writers: vault + repo (mỗi channel một file *__messages.md)
    vault_writer = PerChannelSlackWriter(str(vault_out_dir))
    repo_writer = PerChannelSlackWriter(str(repo_out_dir))
    for w in (vault_writer, repo_writer):
        w.begin_run()
    step_log("[step] main: PerChannelSlackWriter.begin_run OK")

    # ---- Channel list + user map: luôn ưu tiên file mapping; chỉ API khi REFRESH hoặc thiếu mapping ----
    if _refresh_channel_user_map() or not mapping_files_ready(
        mapping_yml, users_mapping_yml
    ):
        for w in (vault_writer, repo_writer):
            w.write_status("Fetching channels...")
        step_log("[step] main: conversations.list (get_channels) START")
        all_channels = slack.get_channels(starred_first=True)
        step_log(f"[step] main: conversations.list DONE count={len(all_channels)}")
        print(f"Found {len(all_channels)} channels (membership)")

        write_mapping(mapping_yml, all_channels)
        step_log(f"[step] main: write_mapping OK path={mapping_yml}")

        for w in (vault_writer, repo_writer):
            w.write_status("Fetching users (users.list)...")
        step_log("[step] main: users.list START")
        all_users = slack.get_all_users()
        step_log(f"[step] main: users.list DONE members={len(all_users)}")
        write_users_mapping(users_mapping_yml, all_users)
        step_log(f"[step] main: write_users_mapping OK path={users_mapping_yml}")
        user_map = user_map_from_members(all_users)
        print(f"Loaded {len(user_map)} user(s) for display mapping.")
    else:
        name_to_id = read_mapping(mapping_yml)
        all_channels = channels_from_mapping(name_to_id)
        user_map = read_users_mapping(users_mapping_yml)
        step_log(
            f"[step] main: mapping files — dùng "
            f"{mapping_yml.name} ({len(all_channels)} ch) + {users_mapping_yml.name} ({len(user_map)} users)"
        )
        for w in (vault_writer, repo_writer):
            w.write_status(
                "channels_mapping.yml + users_mapping.yml (không gọi conversations.list / users.list)."
            )
        print(
            f"Mapping: {len(all_channels)} channel(s), "
            f"{len(user_map)} user(s) — không list workspace."
        )

    llm = get_llm_adapter(user_map) if use_llm else None
    if use_llm:
        print(f"Using LLM: {llm.__class__.__name__}")
    else:
        print("LLM off (set USE_LLM=true to enable).")

    if use_llm:
        vault_llm.write_header()

    # ---- Resolve targets ----
    step_log(f"[step] main: read_target path={target_yml}")
    channel_run_mode = os.getenv("CHANNEL_RUN_MODE", "whitelist-fetch_daily")
    target_data = read_target(target_yml)
    first_run = not target_data or (
        not target_data.get("whitelist-fetch_daily") and not target_data.get("critical-fetch_all")
    )

    if first_run:
        write_target(target_yml, all_channels)
        target_data = read_target(target_yml)
        print(f"Lần đầu: tạo {target_yml} với {len(all_channels)} channel(s) trong whitelist.")

    targets = resolve_targets(target_data, all_channels, run_mode=channel_run_mode)
    step_log(f"[step] main: resolve_targets DONE n={len(targets)}")

    print(
        f"CHANNEL_RUN_MODE={channel_run_mode!r} → "
        f"{len(targets)} channel(s) "
        f"(blacklist-ignore_fetch loại {len(target_data.get('blacklist-ignore_fetch', []))})"
    )
    for w in (vault_writer, repo_writer):
        w.write_status(
            f"Run mode: {channel_run_mode} (all | whitelist-fetch_daily | critical-fetch_all)."
        )

    channel_dicts = [t.channel for t in targets]
    for w in (vault_writer, repo_writer):
        w.write_channels(channel_dicts)

    if not use_llm:
        for w in (vault_writer, repo_writer):
            w.write_status("LLM disabled — raw only (USE_LLM!=true).")

    # ---- Per-channel fetch ----
    lookback_days = max(1, int(os.getenv("WHITELIST_HISTORY_LOOKBACK_DAYS", "14")))
    activity_sec = max(60, int(os.getenv("WHITELIST_ACTIVITY_WINDOW_SEC", "86400")))
    activity_cutoff = time.time() - activity_sec
    whitelist_history_oldest = str(time.time() - float(lookback_days * 86400))

    for ct in targets:
        channel = ct.channel
        mode = ct.mode
        channel_id = channel["id"]
        channel_name = channel["name"]

        if mode == "whitelist-fetch_daily":
            oldest = whitelist_history_oldest
        else:
            oldest = None

        if _slack_debug():
            print(
                f"[DEBUG] fetch start: #{channel_name} mode={mode} "
                f"channel_id={channel_id} oldest={oldest!r}"
            )

        step_log(
            f"[step] main: channel #{channel_name} START mode={mode} id={channel_id}"
        )
        messages = slack.get_messages(channel_id, oldest=oldest)
        step_log(
            f"[step] main: channel #{channel_name} get_messages OK parents={len(messages)}"
        )
        if not messages:
            if _slack_debug():
                print(
                    f"[DEBUG] skip (no plain messages): #{channel_name} channel_id={channel_id}"
                )
            step_log(f"[step] main: channel #{channel_name} SKIP (no plain messages)")
            continue

        if mode == "whitelist-fetch_daily":
            messages_out = filter_messages_by_activity_cutoff(messages, activity_cutoff)
            step_log(
                f"[step] main: channel #{channel_name} filter activity {activity_sec}s "
                f"→ export={len(messages_out)}"
            )
        else:
            messages_out = messages

        if not messages_out:
            print(
                f"#{channel_name} [{mode}]: 0 trong cửa sổ hoạt động "
                f"({activity_sec}s) sau {len(messages)} parents đã fetch — skip ghi file"
            )
            continue

        tag = f"[{mode}]"

        step_log(f"[step] main: channel #{channel_name} write_channel_messages START")
        for w in (vault_writer, repo_writer):
            w.write_channel_messages(
                channel_name, len(messages_out), messages_out, user_map=user_map
            )
        step_log(f"[step] main: channel #{channel_name} write_channel_messages DONE")

        if use_llm:
            all_ts = collect_thread_timestamps(messages_out)
            unseen_ts = db.filter_unseen(channel_id, all_ts)
            if unseen_ts:
                unseen_messages = filter_messages_with_unseen(messages_out, unseen_ts)
                print(
                    f"#{channel_name} {tag}: {len(unseen_messages)} thread(s) mới (LLM); "
                    f"raw export {len(messages_out)} (activity {activity_sec}s)"
                )
                print(f"Summarizing #{channel_name}...")
                summary = llm.summarize(unseen_messages, channel_name)
                vault_llm.append(channel_name, summary)
                db.mark_many_seen(channel_id, collect_thread_timestamps(unseen_messages))
            else:
                print(
                    f"#{channel_name} {tag}: 0 thread mới (LLM); "
                    f"raw export {len(messages_out)} (activity {activity_sec}s)"
                )
        else:
            if mode == "whitelist-fetch_daily":
                print(
                    f"#{channel_name} {tag}: raw export {len(messages_out)} top-level "
                    f"(lookback {lookback_days}d parents={len(messages)}; "
                    f"activity {activity_sec}s)"
                )
            else:
                print(
                    f"#{channel_name} {tag}: raw export {len(messages_out)} top-level "
                    f"(parents fetched={len(messages)}, full history)"
                )

    if db:
        db.close()
    step_log("[step] main: finished all channels")
    print("Done!")


if __name__ == "__main__":
    try:
        main()
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nInterrupted")
        sys.exit(0)
