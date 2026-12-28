# Session Progress Log

## Current State

**Last Updated:** 2026-12-28
**Active Feature:** feat-013 (backups): only the setup is left. feat-024 F6.7 (#55) is live at `5e2356e` (schema 13) since 2026-12-28, so all of F6 is live. feat-023 F6.6 (#54) is live at `b62f023` (schema 13) since 2026-12-28. The app moved to a new server on 2026-12-28, data included. feat-019 F6.2 (#50) is live at `dac40b7` (schema 12) since 2026-12-28. feat-022 F6.5 (#53) is live at `cb80b68` (schema 11) since 2026-12-28. feat-013 nightly backups (#61) merged (#62) and live 2026-12-28, switched off until set up; the owner moved the setup and the one real restore (`docs/backups.md`) to last, after #55. feat-021 F6.4 (#52) is live at `26ec0a2` (schema 10) since 2026-12-27; feat-020 F6.3 (#51) too; the jars run and the first answer is in. feat-018 F6.1 (#49) is live at `de2e705` (schema 8) since 2026-12-27. F6 spec #48, tickets #49 to #55 (feat-018 to feat-024). F1 is finished

## Status

### What's Done

- [x] uv package skeleton (`src/financial_advisor/`, `tests/test_smoke.py`, ruff/mypy strict/pytest) (2026-12-19)
- [x] Harness added (2026-12-19): `CLAUDE.md`, `progress.md`, `feature_list.json`, `session-handoff.md`, `init.sh`, `CONTEXT.md`, `docs/`, CI

- [x] feat-001 merged (#4); Dockerfile + Coolify runbook merged (#5) (2026-12-19)
- [x] Deployed on Coolify: /healthz ok, Let's Encrypt cert (2026-12-21)

### What's In Progress

- [x] feat-024 F6.7 merged (#72), live `5e2356e`; built 2026-12-28: the coach answers about Hũ (with a planned amount) and Mục tiêu, the figures of the page Hũ; a request about a jar or a goal with an amount is no longer saved as a Nhập tay; no migration
- [x] feat-023 F6.6 merged (#70), live `b62f023`; built 2026-12-28: on the page of a Chi tiêu or Hoàn tiền, another jar or a Mục tiêu pays; Danh mục and Ngân sách unchanged; migration 13; review findings fixed (sharing after a payment, pace after a Hoàn tiền, a bank copy that came first)
- [x] feat-019 F6.2 merged (#66), live `dac40b7`; built 2026-12-28: on the page Hũ, new percentages for later income, another jar for a Danh mục with the balances before and after, money moved between jars; migration 12
- [x] feat-022 F6.5 merged (#64), live `cb80b68`; built 2026-12-28: up to five Mục tiêu in Tiết kiệm dài hạn, shared when money enters, moved by hand, late ones say when, Quỹ khẩn cấp offered, `/muctieu`; `goal_moves` is the only record; migration 11
- [ ] feat-013 merged (#62, 2026-12-28), live but not set up; the setup is last in the queue. Built 2026-12-27: nightly age-encrypted Sao lưu to R2, one before a migration, erased by /xoadulieu, status in Cài đặt, `check-backup`; reconciliation reaches back to its last success; no migration
- [x] feat-021 F6.4 merged (#59), live `26ec0a2`; built 2026-12-27: one question for an investment that may repeat a confirmation or names a savings book, on Telegram and the page Hũ; migration 10
- [x] feat-020 F6.3 merged (#58), live `aa3005f`; built 2026-12-27: one message per Lương with Đã chuyển, Số khác, Bỏ qua lần này, also on the page Hũ; an investment that may repeat a confirmation is held and listed; migration 9
- [x] feat-025 (2026-12-27): merged (#57) and live: the web no longer waits for Telegram to redraw a message after Xoá or a change; a second tap on Xoá says the entry is gone
- [x] feat-018 F6.1 merged (#56), live `de2e705`; built 2026-12-25: page Hũ (start from the latest Lương, opening amounts, six balances, Chưa chuyển), `/hu`; balances computed, never stored; migration 8; review findings fixed (a returned investment now repays Thiết yếu)
- [x] feat-012 F11 S4 merged (#34), live `9467d6b`; built 2026-12-24: Danh mục page (add, rename, icon, hide, show); buttons carry ids; migration 6; 518 tests green; review findings fixed (interrupted migration, renames during a send, reused ids, awkward names)
- [x] feat-011 built (2026-12-24): an amount above 1.000 tỷ asks to retype instead of failing the update
- [x] feat-010 F11 S3 merged (#30), live `fee794b`; built 2026-12-24: Cài đặt pages for Ngân sách, Tóm tắt, CSV and the delete request (confirmed by XOÁ in Telegram), Sửa on Tổng quan; one shared function per action; 463 tests green; code review findings fixed
- [x] feat-009 F11 S2 merged (#27), live `e6ae499`; built 2026-12-23: page per transaction with the Telegram actions (Đổi danh mục, Chuyển nội bộ, Thu nhập/Lương/Hoàn tiền, Lương question, Xoá Nhập tay with one confirm), + Thêm Nhập tay form, one shared App function per action (rule, budget re-check, silent Telegram redraw), Cần xem lại includes open Lương questions; no JavaScript; 422 tests green
- [x] feat-002 F11 S1 merged (#24) and live `577905f` (2026-12-23), webhook menu re-registered, /web works on the phone. Built: /web one-time link + 30-day sessions, Đăng xuất and /dangxuat; Tổng quan (pace line, pace-coloured budgets, Cần xem lại, Tổng vào và ra 1/3/6/9/12/custom, by category), Giao dịch (by day, filters, search, 50 per page), Gợi ý, Cài đặt; Jinja2, plain links, no JavaScript; 383 tests green; code review findings fixed
- [x] feat-003 OpenRouter merged (#6) and verified live: test-mode webhook → free model 429 → Haiku fallback → Telegram (2026-12-21)
- [x] feat-004 merged (#7) and deployed (`00ab175`): Haiku default, no bot token in logs (0 lines), token rotated (fingerprint differs), Telegram webhook re-registered, /start answered (2026-12-21)
- [x] feat-008 F4 slice 2 built (2026-12-23): daily summary at 21:00 by default, weekly on Sunday or off via /tomtat buttons; Bước tiếp makes it a Gợi ý; catch-up < 2 h outside quiet hours, never twice a day; test mode never sends; 313 tests green; code review findings fixed
- [x] feat-007 F4 slice 1 merged (#18), deployed `78c8366` (2026-12-22): /ngansach, Cảnh báo ngân sách at 80%/100% saved as Gợi ý, /chi with Tháng trước, Telegram command menu; 272 tests green; code review findings fixed
- [x] feat-006 (2026-12-22): '+' right before the amount = money in, '-' = money out (first live entries 'Minh trả +100k' were saved as money out)
- [x] feat-005 F3 slice 1 merged (#12) and deployed `22dd254` (2026-12-22); first live entries checked over SSH. Built: pattern parser + LLM EntryParser fallback, Đổi danh mục/Xoá, multi-entry lists, duplicate note, Nguồn export column; 189 tests green; code review (standards + spec) findings fixed
- [x] **M1 done (2026-12-22):** live SePay webhook set up; 3 real transfers 02:24–02:31 UTC (2 in, 1 out) delivered 200 on first try, stored once, jobs done on attempt 1, Telegram sent; the money-out one categorised by Claude Haiku via OpenRouter (Khác, 1.9đ). Backfill loaded 90 days on first deploy (2026-12-21 10:04 UTC)

### What's Next

1. Start daily use; watch SePay webhook alerts for a few days (the 2026-12-21 timeouts may return). If they do: repeat the tcpdump capture; Cloudflare proxy as fallback
2. F3 live check: try the sample entries (incl. 'Minh trả +100k') and a duplicate with a real TPBank payment; feat-005 (#12) and feat-006 (#13) are deployed (`fd5c62a`); deploys stay manual (Coolify Redeploy)
3. Replace SePay and the other OpenRouter fixtures (the coach's are recorded) with recorded live payloads; reject SePay "Test send" mock (id 0) so it cannot land as a real transaction
4. Try S3 on the phone (Ngân sách from Tổng quan, Tóm tắt, CSV, a cancelled delete)
5. Try S4 on the phone (add, rename, hide a category)
6. F6: all seven slices are live. Try Mục tiêu on the phone. Watch the first live investment question
7. Last: set up the nightly backups (feat-013, `docs/backups.md`). Until then copy the live database by hand before a release with a migration, and a server failure loses budgets, rules, Nhập tay and corrections; SePay can only give back bank transactions

## Blockers / Risks

- [x] **Resolved or intermittent (2026-12-22):** on 2026-12-21 most SePay webhooks timed out before reaching the server (dropped upstream, not by the app); the owner asked the host and SePay. All 3 live deliveries on 2026-12-22 got through first try. The hourly reconciliation still brings in what is missed, up to 1 h late
- [x] GitHub repo created 2026-12-19: nhson/financial-advisor, triage labels added

## Decisions Made

<!-- One line per decision; link the ADR when there is one. -->
- 2026-12-19: Python 3.13 + uv; glossary and bot copy in Vietnamese (bootstrap choice, no ADR yet)
- 2026-12-19 (PRD grill): MVP uses Son's TPBank (only linked account; syncs in and out); design keeps a linked-account concept so users can link their own banks via SePay later
- 2026-12-19 (PRD grill): bot gets its own SePay webhook, All events, HMAC-SHA256
- 2026-12-19 (PRD grill): internal transfers marked by button and learned per recipient account; amount/time matching only once a second bank is linked
- 2026-12-19 (PRD grill): budgets use calendar months; payday only triggers the savings nudge
- 2026-12-19 (PRD grill): voice input moves to P1 (needs a separate speech-to-text service)
- 2026-12-19 (PRD grill): start daily use after M1 + F2 + F5 (about week 3); F3+ ranked by what real use asks for
- 2026-12-19 (PRD grill): cost cap about 200,000 VND/month, alert at 80%; Claude Haiku for parsing/categorising, Sonnet for coach chat
- 2026-12-19 (PRD grill): MVP linking is manual config (my.sepay.vn + config file); model supports many linked accounts per user; Bank Hub later behind the same source interface
- 2026-12-19 (PRD grill): Hoàn tiền offsets spending in a chosen category; income = Thu nhập, salary = Lương (confirmed once, then learned rule)
- 2026-12-19 (PRD grill): categorise by learned rules → keyword list → Claude Haiku; every fix writes a rule
- 2026-12-19 (PRD grill): flat starter list of 12 categories, editable (no parent)
- 2026-12-19 (PRD grill): backfill last 90 days from SePay API on first run, one summary message only
- 2026-12-19 (PRD grill): host on a Singapore VPS (Docker + Caddy), SQLite on disk, daily encrypted backup to object storage
- 2026-12-19 (PRD grill): one Telegram message per transaction with fix button; silent during quiet hours and when a learned rule matched
- 2026-12-19 (PRD grill): feat-001 = bot locked to Son + SePay webhook (HMAC, dedupe) + linked-account config + F2 + 90-day backfill + daily reconciliation (moved from M4) + F5
- 2026-12-19 (PRD grill): /xoadulieu wipes transactions, rules, budgets, goals, chat; keeps linked-account config and Telegram ID; SePay's copy untouched
- 2026-12-19 (PRD grill): encrypted VPS disk + age-encrypted backups, plain SQLite (no SQLCipher); account numbers masked in chat and LLM prompts
- 2026-12-19 (PRD grill): coach sees last 20 messages + DB tools, no long-term memory in MVP
- 2026-12-19 (PRD grill): gold from SJC + PNJ; deposit rates from ~10 large banks' online rates; stale data shown with its timestamp
- 2026-12-19 (PRD grill): log user-initiated interactions to measure the 5-days-a-week criterion
- 2026-12-19 (PRD grill): private GitHub repo financial-advisor
- 2026-12-19 (feat-001 build): rules match memo keys only (SePay has no counterpart account); money-in gets Đổi danh mục as a kind picker and keeps Chuyển nội bộ; "Không" to the salary question is learned as an income rule; a Claude outage retries the job instead of filing under Khác; /xoadulieu also wipes raw payloads and blocks re-import of older transactions
- 2026-12-19 (feat-001 spec): test seams = app with fake ports (primary) + SePay adapter contract (recorded in `CLAUDE.md`); hourly 48 h reconciliation; minimal /start; free text gets a "what I can do" reply; salary question threshold 5.000.000đ until F6 adds payday
- 2026-12-21: all LLM calls go through OpenRouter; categoriser tries `z-ai/glm-5.3:free` first, then `anthropic/claude-haiku-5.5` (fallback done in the adapter), list by `OPENROUTER_MODELS`; no-data-collection providers only ([ADR 0002](docs/adr/0002-goi-llm-qua-openrouter.md))
- 2026-12-22 (F3 grill, spec #10): typed entries first, photos later; a message with an amount is an entry; saved at once with Đổi danh mục + Xoá (no confirm step); `+` = money in; bare number <1000 = thousands; duplicate note in both orders; Haiku down → Khác, parse down → ask again; no paid-from field
- 2026-12-21: categoriser default back to Claude Haiku only; the free model returned 429 on its first live call (free first stays possible via `OPENROUTER_MODELS`)
- 2026-12-21: host is Coolify on an existing VPS (not Caddy on a separate VPS); Coolify's dashboard health check stays off, the Dockerfile HEALTHCHECK is used
- 2026-12-19 (web grill): read-only web page for Gợi ý + monthly spending (F11, feat-002), /web one-time link login, suggestions saved via one save-then-send function ([ADR 0001](docs/adr/0001-trang-web-chi-doc-ben-canh-telegram.md))
- 2026-12-24 (F11 S3 grill): S3 = Ngân sách, Tóm tắt, CSV, delete; categories become S4; web budget changes confirm on the web only; delete is requested on the web and confirmed by typing XOÁ in Telegram ([ADR 0003](docs/adr/0003-ung-dung-web-ben-canh-telegram.md))
- 2026-12-24 (F1.4, ADR 0002): the coach runs on Sonnet 5.6 (16 to 3 in a blind comparison), about 530đ a question instead of 28đ; everything else stays on Haiku
- 2026-12-24 (F1 grill, ADR 0004): read-only coach on Telegram; the app does all arithmetic and checks amounts before sending; questions with numbers are no longer saved as entries; Haiku or Sonnet by blind comparison; 100.000đ a month LLM limit, 30 questions a day; answers are not Gợi ý
- 2026-12-24 (F11 S4 grill): add, rename and hide categories on the web only; hide instead of delete; a rename covers past months; keywords follow the category; Khác is fixed; /xoadulieu returns to the 12 starters ([ADR 0003](docs/adr/0003-ung-dung-web-ben-canh-telegram.md))
- 2026-12-25 (F6 grill, [ADR 0005](docs/adr/0005-hu-la-con-so-tinh-tu-giao-dich.md)): the 6-jar method instead of goals alone; six fixed Hũ with changeable percentages, fed by all Thu nhập, carried over, computed from transactions; saving jars grow only on confirmation or an Đầu tư/Tiết kiệm transaction; Mục tiêu live in Tiết kiệm dài hạn; Ngân sách unchanged
- 2026-12-27 (feat-013 grill): backups encrypted on the server, private key only with the owner, Cloudflare R2, 30 days, deleted by /xoadulieu, required before a migration once set up; built before F6.5 (ADR 0006)
- 2026-12-28 (owner): setting up the backups moves to last, after #53, #50, #54 and #55; replaces "before F6.5" above

## Evidence of Completion (last known)

- `./init.sh` (2026-12-24, feat-011): green. ruff, ruff format, mypy strict 49 files, pytest 469 passed

## Notes for Next Session

- Review follow-ups not done in feat-001: split `App` into a SQLite adapter + handlers; confirm the webhook/API shared dedup key once live; measure memo-key rule quality from real use; Chi tiêu totals and budget month arrive with F4
- Possible cleanup: move the S2 web handlers onto the `getter`/`poster` guards S3 added
- LLM cost per call is well under 1đ: `llm_usage.cost_vnd` now keeps the fraction (it rounded to 0 before), ready for the 80% cost alert
- SePay webhook timeouts: see Blockers; repeat the packet capture on the server if they return
- Real cost per categorisation with Haiku is about 1.9đ (677 input tokens), not 0.3đ as first estimated; still about 1.900đ per 1,000 transactions
- SePay fixtures are in the documented format, not recorded live payloads: replace them after the first real webhook
