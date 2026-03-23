# Slack to Obsidian — Agent Instructions

## Mục tiêu
Fetch Slack (channel + thread), dedup SQLite, ghi **raw** vào **cả repo lẫn Obsidian vault**; tùy chọn summarize bằng **Claude** / **Ollama**. Danh sách channel quản lý qua `channels_target.yml` (whitelist-fetch_daily / critical-fetch_all / blacklist-ignore_fetch).

## Stack
- Python 3.10+
- slack-sdk (`xoxp-` user token)
- httpx (Ollama adapter)
- anthropic (Claude adapter)
- pyyaml (channel YAML files)
- python-dotenv
- SQLite (`seen.db`)

## Cấu trúc thư mục
```
slack-to-obsidian/
├── main.py
├── requirements.txt
├── seen.db
├── .env.example
├── SLACK_OUTPUT/                    # repo-side output
│   ├── _fetch_run.md               # log run (status + list channel)
│   ├── <channel>__messages.md      # raw từng channel (mirror vault)
│   ├── channels_target.yml         # user: whitelist-fetch_daily / …
│   └── channels_mapping.yml        # auto-gen: name → channel ID
└── src/
    ├── slack.py
    ├── db.py
    ├── vault.py
    ├── slack_output.py
    ├── target_channels.py
    └── llm_adapters/
        ├── base.py
        ├── claude.py
        └── ollama.py
```

## Output (ghi ra 2 nơi)

### Repo (`{project}/SLACK_OUTPUT/`)
| File | Nội dung |
|------|----------|
| `_fetch_run.md` | Header run + status + danh sách channel được sync |
| `<channel_name>__messages.md` | Raw message + thread cho channel đó (mỗi run xóa `*__messages.md` cũ rồi ghi lại các channel có tin mới) |
| `channels_target.yml` | **User sửa:** whitelist-fetch_daily / critical-fetch_all / blacklist-ignore_fetch (tên channel) |
| `channels_mapping.yml` | **Auto-gen:** tên channel → channel ID |

### Vault (`{VAULT_PATH}/SLACK_OUTPUT/`)
| File | Nội dung |
|------|----------|
| `_fetch_run.md` | Giống repo |
| `<channel_name>__messages.md` | Giống repo |
| `llm_messages.md` | Chỉ khi `USE_LLM=true` |

## channels_target.yml

```yaml
whitelist-fetch_daily:
  - general           # fetch tin nhắn 1 ngày gần nhất
  - project-updates

critical-fetch_all:
  - important-channel  # fetch toàn bộ (không giới hạn thời gian)

blacklist-ignore_fetch:
  - random             # bỏ qua hoàn toàn
  - lunch-orderin
```

- **whitelist-fetch_daily**: `oldest = now - 24h`
- **critical-fetch_all**: không giới hạn `oldest`
- **blacklist-ignore_fetch**: skip
- **Không nằm trong list nào**: skip
- **Lần đầu** (chưa có file / file rỗng): tạo file, tất cả channel → whitelist

## channels_mapping.yml (auto-gen)

```yaml
# Auto-generated: channel name → channel ID
general: C0ABC123
project-updates: C0DEF456
```

Tự động cập nhật mỗi lần chạy. Không cần sửa tay.

## Config (.env)
| Biến | Ý nghĩa |
|------|---------|
| `SLACK_TOKEN` | User token `xoxp-` |
| `VAULT_PATH` | Đường dẫn vault Obsidian |
| `SLACK_OUTPUT` | Tên folder (cả repo lẫn vault) |
| `RAW_MESSAGES_FILE` | Legacy (collision với LLM path); raw thực tế là `*__messages.md` |
| `USE_LLM` | `true` → gọi LLM; `false` → chỉ raw |
| `LLM_PROVIDER` | `claude` hoặc `ollama` |
| `LLM_OUTPUT_FILE` | File LLM summaries (relative to vault) |
| `ANTHROPIC_API_KEY` | Khi provider=claude |
| `OLLAMA_BASE_URL`, `OLLAMA_MODEL` | Khi provider=ollama |
| `OLLAMA_HTTP_TIMEOUT_SEC` | Timeout Ollama HTTP (mặc định 1800 = 30p) |
| `RATE_LIMIT_SEC` | Giữa các call Claude |
| `SLACK_RATE_LIMIT_MAX_RETRIES` | Max retry khi Slack 429 (mặc định 30) |
| `SLACK_RATE_LIMIT_RETRY_AFTER_FALLBACK` | Fallback giây chờ nếu thiếu Retry-After (mặc định 30) |
| `CHANNEL_RUN_MODE` | `all` (mặc định) — chạy cả hai nhánh; `whitelist-fetch_daily` hoặc `daily` — chỉ daily; `critical-fetch_all` hoặc `critical` — chỉ critical |

## Logic chính
1. `load_dotenv`, init SQLite, Slack client, 2 `PerChannelSlackWriter` (vault + repo), LLM (nếu bật).
2. `conversations.list` (starred first) → membership.
3. Auto-gen `channels_mapping.yml`.
4. Đọc `channels_target.yml` → resolve names → channel dicts + mode (theo `CHANNEL_RUN_MODE`).
   - Lần đầu: tạo file, tất cả vào whitelist-fetch_daily.
5. Với mỗi channel (whitelist-fetch_daily / critical-fetch_all) sau khi lọc run mode:
   - `conversations.history` (whitelist-fetch_daily: `oldest=now-24h`; critical-fetch_all: không giới hạn)
   - Thread: `reply_count > 0` → `conversations.replies`
6. Dedup (parent + reply ts).
7. Ghi raw → **cả vault lẫn repo**: `_fetch_run.md` + mỗi channel `<name>__messages.md`.
8. Nếu `USE_LLM=true`: summarize → `llm_messages.md` (vault only).
9. Mark seen.

## Chạy
```bash
cd ~/slack-to-obsidian
python3 main.py
```

## Lỗi thường gặp
- SlackApiError / scope: kiểm tra token và scopes.
- Claude: thiếu `ANTHROPIC_API_KEY`.
- Ollama: `ollama serve` chưa chạy.
- SQLite: xóa `seen.db` nếu cần fetch lại (mất dedup state).
- Channel name sai trong `channels_target.yml`: xem `channels_mapping.yml` để lấy tên đúng.

## TODO
- [ ] cron job
- [ ] webhook (phase 2)
