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
├── SLACK_OUTPUT/                    # repo-side output
│   ├── _fetch_run.md               # log run (status + list channel)
│   ├── <channel>__messages.md      # raw từng channel (mirror vault)
│   ├── channels_target.yml         # user: whitelist-fetch_daily / …
│   ├── channels_mapping.yml        # auto-gen: name → channel ID
│   └── users_mapping.yml           # auto-gen: user ID → name / real_name / display_name
└── src/
    ├── main.py
    ├── requirements.txt
    ├── .env.example
    ├── seen.db                     # (khi USE_LLM=true; tạo tại cwd repo)
    ├── slack.py
    ├── db.py
    ├── vault.py
    ├── slack_output.py
    ├── slack_format.py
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
| `<channel_name>__messages.md` | Raw: header `# Channel — #name (n)`; tin gốc không thread → `**[Channel]**`; có thread → `**[Thread]**`; reply thread thụt 4 space (cả nội dung nhiều dòng) + `↳` |
| `channels_target.yml` | **User sửa:** whitelist-fetch_daily / critical-fetch_all / blacklist-ignore_fetch (tên channel) |
| `channels_mapping.yml` | **Auto-gen:** tên channel → channel ID |
| `users_mapping.yml` | **Auto-gen:** Slack user ID → `name` / `real_name` / `display_name` (từ `users.list`) |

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

- **whitelist-fetch_daily**: `conversations.history` với `oldest = now − WHITELIST_HISTORY_LOOKBACK_DAYS` (mặc định 14 ngày); sau đó **chỉ** ghi các thread/tin có parent hoặc reply với `ts` trong `WHITELIST_ACTIVITY_WINDOW_SEC` (mặc định 86400 = 24h rolling); mỗi thread xuất **full** reply.
- **critical-fetch_all**: không giới hạn `oldest` (full history paginate); không lọc theo 24h.
- **blacklist-ignore_fetch**: skip
- **Không nằm trong list nào**: skip
- **Lần đầu** (chưa có file / file rỗng): tạo file, tất cả channel → whitelist

## channels_mapping.yml (auto-gen)

```yaml
# Auto-generated: channel name → channel ID
general: C0ABC123
project-updates: C0DEF456
```

Ghi đè khi lần đầu thiếu mapping hoặc `REFRESH_CHANNEL_USER_MAP=true`. Khi đã có file và không refresh, chỉ đọc — không gọi `conversations.list`. Không cần sửa tay.

## users_mapping.yml (auto-gen)

- Nguồn: `users.list` (cần scope **`users:read`** trên token).
- Dùng để hiển thị tên thay cho `U…` trong header và `<@U…>` trong nội dung; timestamp message (`ts`) được format **dd/mm/yyyy HH:mm:ss** múi giờ **Asia/Ho_Chi_Minh** (24h, có giây). Không dùng AM/PM (tránh nhầm với đồng hồ 24h).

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
| `CHANNEL_RUN_MODE` | Mặc định `whitelist-fetch_daily` — chỉ daily; `all` — cả critical + daily; `critical-fetch_all` — chỉ critical |
| `REFRESH_CHANNEL_USER_MAP` | `true` — luôn gọi `conversations.list` + `users.list`, ghi đè mapping. `false` (mặc định): nếu `channels_mapping.yml` **và** `users_mapping.yml` đều có dữ liệu thì **chỉ đọc file**, không list workspace |
| `WHITELIST_HISTORY_LOOKBACK_DAYS` | Daily: độ sâu `history` tính bằng ngày (mặc định 14) |
| `WHITELIST_ACTIVITY_WINDOW_SEC` | Daily: chỉ export thread/tin có hoạt động trong N giây gần nhất (mặc định 86400) |
| `SLACK_DEBUG` | `true` → log `[DEBUG]` từ tầng Slack fetch |
| `SLACK_STEP_LOG` | `true` (mặc định) → log `[step]` từng bước `main` + Slack (`history` từng trang, `replies` từng thread); `false` → tắt |

## Logic chính
1. `load_dotenv`, init SQLite, Slack client, 2 `PerChannelSlackWriter` (vault + repo).
2. **Mapping:** Nếu `REFRESH_CHANNEL_USER_MAP` không bật **và** `channels_mapping.yml` + `users_mapping.yml` đều có dữ liệu → đọc hai file (không gọi `conversations.list` / `users.list`). Ngược lại → `conversations.list` (starred first) → ghi `channels_mapping.yml`; `users.list` → ghi `users_mapping.yml`.
3. LLM (nếu bật), `write_header` vault.
4. Đọc `channels_target.yml` → resolve names (theo `channels_mapping.yml`) → channel dicts + mode (theo `CHANNEL_RUN_MODE`).
   - Lần đầu: tạo file, tất cả channel từ mapping → whitelist-fetch_daily.
5. Với mỗi channel (whitelist-fetch_daily / critical-fetch_all) sau khi lọc run mode:
   - `conversations.history` (paginate cursor): whitelist — `oldest = now − lookback days`; critical — không `oldest`.
   - Thread: `reply_count > 0` → `conversations.replies` (full trong thread).
   - Whitelist: lọc chỉ giữ thread/tin có hoạt động trong `WHITELIST_ACTIVITY_WINDOW_SEC`; nếu rỗng → không ghi file channel đó.
6. Dedup (SQLite) chỉ cho **LLM** (`USE_LLM=true`): `filter_unseen` trên batch **đã export**; `mark_seen` sau summarize thành công.
7. Ghi raw → **cả vault lẫn repo**: `_fetch_run.md` + `<name>__messages.md` = batch đã lọc (ghi đè); không xóa `*__messages.md` channel khác ở đầu run.
8. Nếu `USE_LLM=true`: summarize (unseen trong batch export) → `llm_messages.md` (vault only).
9. Mark seen: các `ts` trong batch đã summarize (LLM).

## Chạy
```bash
cd ~/slack-to-obsidian
pip install -r src/requirements.txt
python3 src/main.py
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
