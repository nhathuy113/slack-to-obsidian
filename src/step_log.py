"""Log từng bước pipeline — tắt bằng SLACK_STEP_LOG=false."""

import os


def step_log(msg: str) -> None:
    if os.getenv("SLACK_STEP_LOG", "true").lower() in ("0", "false", "no", "off"):
        return
    print(msg, flush=True)
