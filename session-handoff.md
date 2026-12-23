# Session Handoff

## Current Objective

- Goal: F11 S1, the web app (look only) beside Telegram (feat-002, spec #22, ADR 0003)
- Current status: built and reviewed on `feat/002-web-app-s1`, PR open; production runs `4775d0c` (feat-008, schema 4)
- Branch: `feat/002-web-app-s1`

## Completed This Session

- [x] feat-008 Tóm tắt merged (#21) and live `4775d0c`; docs PR #20 merged
- [x] F11 re-scoped to a web app (ADR 0003 supersedes 0001); system-design §5.6; prototype (Claude design canvas) confirmed; spec #22; docs PR #23 merged
- [x] feat-002 implemented: migration 5 (web_login_tokens, web_sessions), `WebSessions`, read model `app/webread.py`, pure rules `domain/webmath.py`, routes `app/webapp.py`, Jinja2 templates `web_templates/`; /web and /dangxuat; URL buttons and no link previews in the Telegram adapter
- [x] Pages checked in a browser at phone and desktop width, light and dark
- [x] Two-axis code review; fixed: 6 month pills without data, Chuyển nội bộ filter totals, Cần xem lại matches the Khác filter (uncategorised rows too), badge tone and pace colour from the domain, Gợi ý footer/Bước tiếp from summary constants, logout off the event loop, /dangxuat copy per spec, no referrer

## Decisions to confirm with the owner

- Plain links + GET forms instead of htmx (no JavaScript, no vendored library)
- "Đã dùng hết" when spent equals the limit (spec: red Vượt); past-month badge "Cao/Thấp hơn tháng trước X%" / "Ngang tháng trước"
- Gợi ý page drops the bot's "Đổi giờ hoặc tắt: /tomtat" footer
- Link previews off for every bot message, not only /web
- Be Vietnam Pro from Google Fonts (no referrer sent); self-host later if wanted

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 383 tests; mypy strict 47 files (feat-002 branch) |
| Wheel has templates | `uv build --wheel` + `unzip -l` | 10 files under web_templates | |
| Live (feat-008) | SSH crm-vps | `4775d0c`, schema 4, menu has tomtat | 2026-12-23 |

## Next Steps

1. Owner reviews and merges the feat-002 PR (squash)
2. Owner redeploys in Coolify (migration 5), then runs `set-telegram-webhook` for the menu (web, dangxuat); check the live image tag and schema 5 over SSH
3. Try /web on the phone; check the first 21:00 Tóm tắt
4. Grill F11 S2 (manage transactions), then S3 (settings)
