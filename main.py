#!/usr/bin/env python3
"""Slack to Obsidian - Fetch, summarize, and save Slack messages."""

import sys
import os
import time
from pathlib import Path
from dotenv import load_dotenv

from src.db import SeenDB
from src.slack import SlackClient
from src.vault import VaultWriter
from src.slack_output import PerChannelSlackWriter
from src.target_channels import (
    read_mapping,
    read_target,
    resolve_targets,
    write_mapping,
    write_target,
)
from src.llm_adapters.claude import ClaudeAdapter
from src.llm_adapters.ollama import OllamaAdapter


def get_llm_adapter():
    """Get LLM adapter based on LLM_PROVIDER env var."""
    provider = os.getenv("LLM_PROVIDER", "claude").lower()
    rate_limit = int(os.getenv("RATE_LIMIT_SEC", "10"))

    if provider == "ollama":
        return OllamaAdapter()
    else:
        return ClaudeAdapter(rate_limit_sec=rate_limit)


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
    return Path(os.getenv("SLACK_OUTPUT", "SLACK_OUTPUT"))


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


def mark_thread_seen(messages: list) -> list:
    out = []
    for m in messages:
        out.append(m["ts"])
        for r in m.get("replies", []):
            out.append(r["ts"])
    return out


def main():
    load_dotenv()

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

    # Init components
    db = SeenDB()
    slack = SlackClient()
    vault_llm = VaultWriter(vault_path, llm_output_file)

    # Two writers: vault + repo (mỗi channel một file *__messages.md)
    vault_writer = PerChannelSlackWriter(str(vault_out_dir))
    repo_writer = PerChannelSlackWriter(str(repo_out_dir))
    for w in (vault_writer, repo_writer):
        w.begin_run()

    llm = get_llm_adapter() if use_llm else None
    if use_llm:
        print(f"Using LLM: {llm.__class__.__name__}")
    else:
        print("LLM off (set USE_LLM=true to enable).")

    if use_llm:
        vault_llm.write_header()

    # ---- Fetch all channels from Slack ----
    for w in (vault_writer, repo_writer):
        w.write_status("Fetching channels...")
    all_channels = slack.get_channels(starred_first=True)
    print(f"Found {len(all_channels)} channels (membership)")

    # Always (re)generate mapping
    write_mapping(mapping_yml, all_channels)

    # ---- Resolve targets ----
    channel_run_mode = os.getenv("CHANNEL_RUN_MODE", "all")
    target_data = read_target(target_yml)
    first_run = not target_data or (
        not target_data.get("whitelist-fetch_daily") and not target_data.get("critical-fetch_all")
    )

    if first_run:
        write_target(target_yml, all_channels)
        target_data = read_target(target_yml)
        print(f"Lần đầu: tạo {target_yml} với {len(all_channels)} channel(s) trong whitelist.")

    targets = resolve_targets(target_data, all_channels, run_mode=channel_run_mode)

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
    whitelist_oldest = str(time.time() - 86400)  # 24h ago

    for ct in targets:
        channel = ct.channel
        mode = ct.mode
        channel_id = channel["id"]
        channel_name = channel["name"]

        oldest = whitelist_oldest if mode == "whitelist-fetch_daily" else None
        messages = slack.get_messages(channel_id, oldest=oldest)
        if not messages:
            continue

        # Dedup
        all_ts = collect_thread_timestamps(messages)
        unseen_ts = db.filter_unseen(channel_id, all_ts)
        if not unseen_ts:
            continue

        unseen_messages = filter_messages_with_unseen(messages, unseen_ts)
        tag = f"[{mode}]"
        print(f"#{channel_name} {tag}: {len(unseen_messages)} new thread(s) / messages")

        # Write raw → both locations (mỗi channel một file)
        for w in (vault_writer, repo_writer):
            w.write_channel_messages(channel_name, len(unseen_messages), unseen_messages)

        # LLM
        if use_llm:
            print(f"Summarizing #{channel_name}...")
            summary = llm.summarize(unseen_messages, channel_name)
            vault_llm.append(channel_name, summary)

        db.mark_many_seen(channel_id, mark_thread_seen(unseen_messages))

    db.close()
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
