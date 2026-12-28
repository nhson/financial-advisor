# System design: personal AI money coach (MVP)

Status: draft for review, 2026-12-19. Source of requirements: `PRD personal AI money coach MVP (Telegram + SePay).md`. Domain terms (Vietnamese) come from `CONTEXT.md` and are used as-is in code names where they appear below in English form (`internal_transfer` = Chuyển nội bộ, `refund` = Hoàn tiền, and so on).

## 1. Goals and constraints

| Driver | Consequence for the design |
| --- | --- |
| One user now, many later (PRD “Path to public launch”) | `user_id` on every row; bank source and chat channel behind interfaces |
| Webhook must answer SePay within 30 s and Telegram quickly | Endpoints only verify, store and enqueue; all work happens in a background worker |
| A missed transaction breaks trust | Store raw payload first, idempotent processing, periodic reconciliation against the SePay API |
| Numbers must come from data, never the model | LLM only classifies, parses and phrases; totals are computed in SQL and passed in or fetched via tools |
| Cost cap VND 200,000/month | One process, SQLite, no managed queue or database; rules before LLM; LLM usage metered |
| Real bank data | HMAC on SePay, secret token on Telegram, allow-list of one Telegram ID, masking before any LLM call, encrypted disk and backups |

## 2. Context

```mermaid
flowchart LR
    Bank[TPBank] -->|reads account| SePay
    SePay -->|webhook, HMAC signed| App
    App -->|reconcile: GET /v2/transactions| SePay
    Son((Son)) <-->|messages, buttons, photos| Telegram
    Telegram <-->|webhook in, Bot API out| App
    App -->|classify, parse, chat| LLM[OpenRouter → Claude]
    App -->|daily fetch| Prices[SJC, PNJ, bank rate pages]
    App -->|nightly encrypted backup| Store[(Cloudflare R2)]
```

Everything inside “App” runs as **one Python process** on one Singapore VPS, behind Caddy for HTTPS.

## 3. Containers on the VPS

```mermaid
flowchart TB
    subgraph VPS[Singapore VPS, encrypted disk]
        Caddy[Caddy: TLS, reverse proxy] --> Web
        subgraph App[app container: one Python process]
            Web[ASGI web layer: /webhooks/sepay, /webhooks/telegram, /healthz]
            Worker[Job worker: asyncio loop over jobs table]
            Sched[Scheduler: cron-style triggers]
        end
        Web --> DB[(SQLite, WAL mode)]
        Worker --> DB
        Sched -->|enqueue jobs| DB
        Sched -->|03:00: copy, check, age encrypt, upload| Store[(Cloudflare R2)]
    end
```

Why one process: a single user produces a few dozen events a day. A durable `jobs` table in SQLite gives retries and survives restarts without Redis or a managed queue. Moving to a real queue later means replacing one module (`jobs`).

## 4. Code structure

Ports-and-adapters: the domain core has no I/O; adapters implement ports. This is what keeps “SePay → Bank Hub” and “Telegram → Zalo/web” as additions.

```
src/financial_advisor/
  domain/                 # pure, fully unit-tested
    money.py              # VND as int, formatting “45.000đ”, rounding “2,3 triệu”
    ledger.py             # Transaction, kinds, Chi tiêu / Thu nhập rules
    categorise.py         # rule → keyword → (LLM port) pipeline
    budgets.py            # budget month, thresholds 80/100 %
    jars.py, goals.py, health.py, tax.py, scam.py   # P1 features
  ports/                  # Protocols
    bank_source.py        # TransactionSource: parse_webhook(), list_since()
    messenger.py          # Messenger: send(), edit(), buttons
    llm.py                # Classifier, EntryParser, Coach, ScamJudge
    prices.py             # GoldFeed, RateFeed
  adapters/
    sepay/                # HMAC verify, payload → NewTransaction, v2 API client
    telegram/             # update → command/intent, inline keyboards
    claude/               # Anthropic SDK calls, masking, usage metering
    scrapers/             # SJC, PNJ, bank rate pages
    sqlite/               # repositories, migrations
  app/
    web.py                # ASGI routes, verification only
    jobs.py               # job table, worker loop, retry/backoff
    handlers/             # one module per job type / command
    schedule.py           # summaries, reconcile, prices, monthly score, backup
  config.py               # env vars, linked-account config, quiet hours
```

**As built in feat-001:** `domain/` (ledger, money, text, categorise), `ports.py` (Messenger, BankSource, Classifier), `adapters/` (sepay, telegram, claude), `app/service.py` (the `App` core: webhook intake, Telegram handling, job worker, ingest, export) and `app/web.py`. SQL lives in `App` and `db.py` for now; splitting it into `adapters/sqlite` and `app/handlers` is a follow-up once more features land. Money-in messages also offer Chuyển nội bộ (money back from MoMo is not income) and Đổi danh mục picks the kind (Thu nhập, Lương, Hoàn tiền, Chuyển nội bộ); answering "Không" to the salary question is learned as an income rule.

Seams for TDD (PRD workflow, superseded by "Test seams" in `CLAUDE.md`): `domain/*` first, then `adapters/sepay` (signature and payload parsing against recorded samples), then `app/handlers` with fake ports.

## 5. Key flows

### 5.1 Bank transaction arrives (F2)

```mermaid
sequenceDiagram
    participant S as SePay
    participant W as Web layer
    participant D as SQLite
    participant J as Worker
    participant L as Claude Haiku
    participant T as Telegram
    S->>W: POST /webhooks/sepay (X-SePay-Signature, X-SePay-Timestamp)
    W->>W: verify HMAC over "{timestamp}.{raw body}", reject if |now - ts| > 300 s
    W->>D: INSERT raw_webhooks (unique sepay_id) + job "ingest"
    W-->>S: 200 {"success": true}
    J->>D: claim job
    J->>J: map accountNumber → linked account → user (unknown: park, alert)
    J->>D: INSERT transaction (unique per source id)
    J->>J: categorise: learned rules → keywords
    alt no match
        J->>L: memo + amount + direction (masked) → category
    end
    J->>D: update budgets/goals, maybe enqueue alert
    J->>T: "−45.000đ · Cà phê" + [Đổi danh mục] [Chuyển nội bộ] (+ [Hoàn tiền] for money in)
```

- Duplicate delivery: the unique constraint on `raw_webhooks.sepay_id` makes the insert a no-op; still answer 200.
- Silent send (no sound) during quiet hours 22:00–07:00 and when a learned rule matched.
- A worker failure leaves the job pending with backoff; SePay is already answered, so no retry storm.

### 5.2 Fixing a category teaches a rule

Button tap → Telegram webhook → job → update transaction → upsert `categorisation_rules` (by counterpart account if present, else the most specific memo keyword; **as built in feat-001:** SePay's webhook and v2 API carry no counterpart account, so every rule is a memo key: the folded memo with any word containing a digit removed, matched as whole words, longest rule wins) → edit the original message to show the new category. The same path handles “Chuyển nội bộ” (rule outcome `internal_transfer`) and the salary confirmation (outcome `salary`). Hoàn tiền asks for a category with a second keyboard and stores `refund_category`; it is not learned as a rule, because refunds are one-offs.

### 5.3 Reconciliation and backfill

```mermaid
flowchart LR
    Cron[every hour] --> Fetch["GET userapi.sepay.vn/v2/transactions<br/>transaction_date_from = now - 48 h<br/>per_page 100, paged"]
    First[first run] --> Back["same call, from = now - 90 days"]
    Fetch --> Match{already stored?}
    Back --> Match
    Match -->|yes| Skip[skip]
    Match -->|no| Ingest[same ingest job as webhook, source = reconcile]
```

- Ingest is one code path whatever the source, so reconciliation can never categorise differently from webhooks.
- Backfill marks its jobs `silent` and ends with one summary message.
- Rate limit: SePay allows 3 requests a second; the client sleeps between pages.
- **Dedup across sources (to verify in M1):** the webhook `id` is a number, while the v2 API returns a UUID `id` plus a reference number. Until we confirm one shared key, match on `(linked account, reference code, amount, direction, occurred_at ± 2 min)` and store both ids.

### 5.4 Coach question (F1)

Grilled 2026-12-24. Built: question or Nhập tay (#39), answers about Chi tiêu with every limit (#40), every lookup and follow-ups (#41), style and model (#42). Spec #38, tickets #39 to #42. [ADR 0004](adr/0004-so-lieu-trong-cau-tra-loi-cua-coach.md) covers how amounts are kept correct.

- **Scope of the first slice:** text questions on Telegram about Chi tiêu, Thu nhập, Ngân sách and Giao dịch, for any period with data. Hũ and Mục tiêu came with F6.7 (#55). Gold, deposit rates, tax and voice come with their own features; until then the coach says it cannot do that yet. Look only: for a change it points to the command or web page. Not on the web.
- **Question or Nhập tay:** clear entries are saved at once, as now. A message with a number that also looks like a question ("?", "bao nhiêu", "có nên", "không", "chưa", "tháng 11", "top 5") or a request to the bot ("đặt ngân sách cà phê 300k giúp mình", "xoá cafe 45k", "tìm các khoản trên 500k", "thêm mục tiêu laptop 24tr", "bỏ 1tr vào hũ giáo dục") goes to Haiku, which decides. Unsure: two buttons, Ghi khoản này and Trả lời câu hỏi, and nothing is saved until the tap. Text without a number that is not a pending answer goes to the coach. Signs are read without accents too; "chua" and "hu" alone count only in a text without any accents ("sữa chua", "hủ tiếu"). Held texts work once and expire after 24 hours.
- **Each Telegram update once** (`app/inbox.py`): an update counts as handled only after its handling succeeded, so a failure or a crash gets another turn; a repeat of one still in hand gets 503, so Telegram keeps it. A Nhập tay stores its `update_id`: the retry sends only what is missing and never saves again. Entries are dated by Telegram's send time. What was read before an /xoadulieu is not saved after it.
- **Flow:** accept the update at once and answer in the background. Show "đang nhập…", then one complete message. Aim: under 10 seconds; hard stop at 30.

| Lookup (read-only) | Returns |
| --- | --- |
| Chi tiêu | totals per category for a period, net of Chuyển nội bộ and Hoàn tiền |
| Compare | Chi tiêu of two periods, with differences and percentages |
| Thu nhập | income and Lương for a period, Chi tiêu of the same time and what is left (netted as on the web) |
| Ngân sách | this month's limits, spent, left, and left per day |
| Giao dịch | filtered by category, memo words, amount or date; at most 20, digits masked |
| Hũ | the six jars, or one: what is left, percentage, categories, Chưa chuyển, investments not counted yet; with a planned amount, what each would have left |
| Mục tiêu | each goal: held, target, missing, date, in time or the expected month; Chưa gán; the proposed Quỹ khẩn cấp |

- **Not included:** the bank balance, which the bank does not always send.
- **Amounts:** the app does all arithmetic. Before sending, every amount in the answer must match a lookup result (rounding allowed) or the question. Otherwise one retry, then the plain figures without AI wording. Only a correct rounding to the nearest passes (1.350.000đ is "1,4 triệu"); an amount in words ("hai triệu") cannot be checked and never passes (`domain/amounts.py`). Only amounts the app computed count: a number inside a memo or a Danh mục name may be quoted word for word, never used as a figure.
- **Planned amounts:** Ngân sách, Thu nhập and Hũ take the amount Son is considering and the app works out what is left. It must be an amount from his question or an earlier question in the chat; the coach never works one out.
- **Advice:** "có nên mua…?" gets the effect on this month and on the jar that would pay, from Son's own numbers and a view on affordability; the decision stays with Son. Investing: concepts only, with the note "chỉ để học hỏi, không phải tư vấn đầu tư"; never names a stock, fund or coin to buy.
- **Style:** "mình" and "bạn"; 2 to 5 sentences or a small list; rounded amounts (2,3 triệu) unless exact ones are asked for; a financial term is explained the first time; no scolding; says when there is little data.
- **Unrelated questions:** a one-line refusal with two example money questions. General money questions ("quỹ khẩn cấp là gì?") are answered.
- **Memory:** the last 20 messages of the past 24 hours, only questions and answers. `messages` rows are deleted after 30 days, and at once by `/xoadulieu`. No long-term notes about Son. Kept masked, only for questions that got an answer; transaction memos are left out of it, and amounts in it must be looked up again.
- **Privacy:** totals first, single transactions only when asked about; long digit runs masked; `data_collection = "deny"` as for every LLM call. Memos can contain other people's names.
- **Model:** Sonnet 5.6, picked by Son on 2026-12-24 in a blind comparison (`tests/compare_models.py`, made-up data). The rule was set before rating: Sonnet needs 5 more pairs than Haiku. Of the 19 questions that reached a model, Sonnet was better in 16, Haiku in 3. Understood without looking anything up: Sonnet 18 of 19, Haiku 19 of 19. Median time 4 s for both, slowest 6 s and 10 s. Failed amount checks: 0 and 2. Cost per question: about 530đ and 28đ, so the monthly limit allows at most about 180 questions, 6 a day. The first live question cost 670đ (2026-12-25), which would make it nearer 5 a day. After the rating one line of the prompt changed (sentences start with a capital: most Haiku answers and one of Sonnet's did not). Haiku again: `OPENROUTER_COACH_MODELS`.
- **Failure or timeout:** one more try within the 30 seconds, then "Mình chưa trả lời được lúc này. Thử lại sau ít phút, hoặc xem /chi và /ngansach." Never a late answer: the 30 seconds run from receiving the message, questions wait in memory only, and one that arrives over 2 minutes after it was sent gets the same text. One model call may take 12 seconds at most, so a hung one leaves time for another; at most 4 calls and 12 lookups per question.
- **Cost limits:** 100.000đ a month for all LLM use, from `llm_usage`; one message at 80%; at 100% the coach pauses until next month while recording and categorising go on. At most 30 questions a day. The day's count and the notice's month are in `meta`, which `/xoadulieu` leaves alone.
- **How the model answers:** the strict JSON schema of the other LLM calls, holding either lookups or an answer, not native tool calls: arguments not given are "" or 0, never null, because Claude 5.5 allows 16 such fields. Same routing and fallback, and no reasoning to hand back between calls.
- **Not a Gợi ý:** an answer is a reply, not something the bot offers by itself, so it is not saved as one.

### 5.5 Manual and receipt entry (F3)

Grilled 2026-12-22 (F3 slice 1 = typed entries; receipt photos are slice 2). A message that contains a money amount is a Nhập tay entry; other text goes to the coach (5.4). “cơm trưa 50k” → a pattern fast path for `<words> <amount>` / `<amount> <words>` with `k`/`tr`/`triệu`/`.000`; only when it fails, Claude Haiku with a JSON schema `{amount_vnd, memo, occurred_at?}`. The category comes from the usual categoriser on the memo (rules → keywords → Haiku), and a fix writes a rule. Money out by default; a leading `+` makes it money in, followed by the existing kind picker. Time is now, or “hôm qua” / “hôm kia” / dd/mm. The entry is saved at once and the reply carries Đổi danh mục and Xoá (no confirm step). A manual money-out entry with the same amount as a linked-account money-out within ±24 h is still saved, with a “có thể trùng” note and its Xoá button. A manual money-out entry with the same amount as a linked-account money-out within ±24 h, in either order, gets a “có thể trùng” note: on the entry's reply when the bank one came first, on the bank transaction's message when the entry came first (with Xoá for the entry).

Amount rules: `45k`/`45K`/`45.000`/`45,000`/`45000` → 45.000đ; `1tr`/`1 triệu`/`1tr2`/`1,2tr`/`1.5tr` → millions; a bare number under 1,000 means thousands (`cafe 45` → 45.000đ); with several numbers the amount is the one with a money unit, else the last one; the rest is the memo. Amount 0 or a future date → ask again, save nothing. One message may hold several entries, split on new lines and commas: one saved entry each, one reply listing them with a Xoá per entry. Xoá deletes at once and edits the reply to “Đã xoá”; only manual entries have it (bank transactions would come back with the hourly reconciliation). No “paid from” field in slice 1. `/export` gains a `Nguồn` column (linked account name or `Nhập tay`).

If the categoriser cannot reach the LLM, the entry is saved at once under Khác with a “chưa phân loại được, bấm Đổi danh mục” note, no retry (Son is waiting for the reply). A wrong amount is fixed by Xoá and retyping (no edit-amount in slice 1). Each message with entries logs one `manual_entry` interaction. /start and the help reply gain one line: “Gõ 'cafe 45k' để ghi chi tiêu bằng tiền mặt hoặc ví; thêm '+' ở đầu cho tiền vào.”

Acceptance sample (9 of 10 must parse to the right amount and category; swap in real wording after the first week): `cafe 45k` (45k, Cà phê) · `phở 2 tô 90k` (90k, Ăn uống) · `grab 32.000` (32k, Di chuyển) · `đổ xăng 80k` (80k, Di chuyển) · `tiền nhà 5tr` (5tr, Nhà ở & Hoá đơn) · `+150k Minh trả tiền ăn` (150k in, Hoàn tiền → Ăn uống) · `hôm qua siêu thị 356k` (356k yesterday, Đi chợ/Siêu thị) · `cafe 45` (45k, Cà phê) · `quà cưới 500k` (500k, Gia đình & Hiếu hỉ) · `12/12 thuốc 120k` (120k on 12/12, Sức khoẻ).

Built in feat-005 (#10), with these details settled during implementation and review:

- **Order of handling a text:** an unexpired /xoadulieu confirmation → command → entry or question (5.4). If the pattern cannot read a piece, the `EntryParser` port (Haiku via OpenRouter, same privacy routing and model fallback as the categoriser) gets the text with 6+ digit runs masked. Its schema is `{entries: [{direction, amount_vnd, memo, date|null}]}`: `direction` carries the `+`. Strict mode needs every field, so `date` is required and nullable. The parser's answers go through the same zero/future checks. Parser unavailable → "Mình chưa đọc được…", nothing saved. Parser finds no entry → the coach. Known limit: a 6+ digit amount with no separator (`grab 1500000`) is already read by the pattern; the masking only affects texts the pattern missed.
- **Signs (feat-006, 2026-12-22, after the first live entries):** "+" at the start of an entry or right before the amount (spaces allowed) means money in; "-" or "−" there means money out (the default anyway). The sign nearest the amount wins. The help line now reads “… '+' trước số tiền là tiền vào ('Minh trả +100k').”
- **Pattern extras:** `cafe45k` (a letter may touch the amount only when a unit follows); `1tr 2` / `1 tr 2` = 1.200.000đ when it ends the entry; an impossible date (31/02) asks to retype ("Ngày không hợp lệ"), and so does an amount above 1.000 tỷ ("Số tiền lớn quá").
- **Reply layout:** one entry → "Đã ghi: −45.000đ · Cà phê", plus " · dd/mm" when it is not today, memo on the next line. Several → "Đã ghi N khoản:" and numbered lines with "Đổi danh mục n" / "Xoá n". `transactions.in_list` (migration 2) keeps a list numbered after Xoá leaves one entry. Xoá in a list re-draws the rest and adds "Đã xoá: …"; Xoá of a single entry replaces the reply. A new single money-in entry shows the kind picker plus Xoá. Money in inside a list gets "Đổi danh mục n", which opens the picker.
- **Duplicate note:** worked out when a message is drawn, on the message that arrived second only (row id order). The bank message's button reads "Xoá khoản nhập tay". Tapping it deletes the entry and re-draws both messages.
- **Keywords:** `thuoc` → Sức khoẻ and `qua cuoi` → Gia đình & Hiếu hỉ, so the acceptance sample needs no LLM call (10/10). "thuốc lá" also lands in Sức khoẻ until Son fixes it once.

Receipt photo (slice 2) → Claude Haiku vision with the same schema.

### 5.7 Budgets and alerts (F4)

Grilled 2026-12-22. **Slice 1:** `/ngansach`, budget alerts and `/chi`. **Slice 2:** the daily/weekly summary, which reuses `/chi`'s numbers.

- **What a budget is:** one limit per category (no overall budget yet). It counts Chi tiêu, the same definition as everywhere: money out minus Chuyển nội bộ, minus Hoàn tiền into that category, typed entries included, in the Vietnam calendar month. A budget repeats every month until changed. A change applies from the current month on, and past months keep their limit (one `budgets` row per month that differs, or carried forward when read). Unspent money does not carry over.
- **Setting:** `/ngansach` shows each category as spent / limit (%) or "chưa đặt", with one button per category. A tap asks "Ngân sách <danh mục> mỗi tháng? Gõ số tiền, ví dụ 3tr. Gõ 0 để bỏ." The next message is read as that amount (the Nhập tay amount formats), valid for 5 minutes, like the /xoadulieu confirm. The shortcut `/ngansach ăn uống 3tr` also works. Free text such as "ngân sách ăn uống 3tr" is not a budget command: it contains an amount, so it would be a Nhập tay entry. No suggested amounts in slice 1: 90 days of TPBank history held only 5 spending transactions.
- **`/ngansach` view:** the text lists only categories with a budget or spending this month. The buttons cover every spending category, Khác included, in two columns; money-in kinds never get a budget. Shortcut matching ignores accents and case and needs a whole category name ("di cho" matches Đi chợ/Siêu thị: the part before "/" is enough). No match, or several → the category buttons. While waiting for an amount, only a bare amount ("3tr", "3.000.000", "3 triệu", "0") answers. Anything else cancels the wait and is handled as usual ("cafe 45k" is a Nhập tay entry), and so does a command.
- **Changing a budget mid-month:** the reply shows where the month stands: "Ngân sách Ăn uống: 2.000.000đ/tháng. Tháng này đã chi 2.400.000đ (120%)." No separate alert. Thresholds already passed under the new limit count as alerted for the month; those still ahead re-arm (raise to 4tr after a 100% alert → 80% of 4tr can alert again). Transaction messages and entry replies do not show budget status.
- **Alerts:** at 80% and 100%, at most once per threshold, per category, per month. A jump past both sends only 100%, and falling back below does not re-arm. 80%: "Ăn uống: đã chi 2.400.000đ / 3.000.000đ (80%). Còn 600.000đ cho 12 ngày, khoảng 50.000đ/ngày." (days left include today). 100%: "Ăn uống: đã vượt 150.000đ (3.150.000đ / 3.000.000đ), còn 12 ngày." with [Tăng ngân sách], which opens the set flow. No LLM. Each alert is a Gợi ý (source `budget_alert`), saved and then sent by the one domain function (ADR 0001). F4 builds the `suggestions` table.
- **When:** checked after every change that adds spending to a category in the current month: a new bank transaction, a Nhập tay entry, or Đổi danh mục into that category. Changes that lower spending (Xoá, Hoàn tiền, Chuyển nội bộ) and anything in a past month never alert; the 90-day backfill never alerts. The alert is its own message right after the transaction's message or the entry's reply. In quiet hours it is sent silently, not held.
- **`/chi`:** this month's total, then each category with spending, largest first: "Ăn uống 2.400.000đ / 3tr (80%)", or the amount alone without a budget. A [Tháng trước] button edits the same message to last month (longer history is the web page's job). One domain query serves `/chi`, `/ngansach`, the slice-2 summary and the web page (F11).
- **Built in feat-007 (#16), details settled during implementation and review:**
  - Code: pure arithmetic in `domain/budgets.py`; the commands, buttons, alerts and the one Chi tiêu query (`spending_by_category`) in `app/budgets.py`, so `service.py` only routes to it. Migration 3 adds `suggestions` (with `category` and `threshold` for budget alerts) and `budget_alerts` (thresholds alerted or counted as passed, per category and month).
  - A threshold is marked only after its alert was sent. A bank job retried after a failed alert checks budgets again, so the alert comes with the retry.
  - A multi-entry message checks each category with an entry from this month, so a back-dated entry in the same message cannot hide the alert.
  - Turning a Hoàn tiền into another kind or refund category, or deleting a Hoàn tiền entry, raises Chi tiêu in the category it left, and that is checked too.
  - Wording not in the spec: at exactly 100% "đã dùng hết ngân sách (…), còn N ngày"; the "khoảng …/ngày" clause is left out when it would round to 0đ. `/ngansach <danh mục>` without an amount asks for it. The shortcut reads a two-word amount ("3tr 5", "3 triệu") before a one-word one.
  - Budget buttons carry the category's position, like Đổi danh mục; a rename between showing and tapping would pick the wrong one (single user, accepted).
- **Finding the commands:** /start and the help reply gain "• /chi: chi tiêu tháng này theo danh mục." and "• /ngansach: xem và đặt ngân sách từng danh mục." The bot registers its command menu with Telegram (`/start`, `/chi`, `/ngansach`, `/export`, `/xoadulieu`) in the same CLI step as `set-telegram-webhook`, run once after the deploy.

### 5.8 Daily / weekly summary (F4 slice 2)

Grilled 2026-12-22.

- **Choice:** Hàng ngày, Hàng tuần or Tắt. It starts as daily at 21:00. `/tomtat` shows the setting with buttons [Hàng ngày] [Hàng tuần] [Tắt] and a time row [07:00] [12:00] [18:00] [20:00] [21:00], so a quiet-hours time cannot be picked. A tap edits the message to the new setting. The weekly summary arrives Sunday at the chosen time and covers Monday–Sunday. `/tomtat` joins the help text and the Telegram command menu.
- **Daily text** (numbers only, no LLM): "Hôm nay dd/mm: chi X (N khoản)", one line of today's categories, "Tháng này: X", one line per budgeted category (spent / short limit (%)), then "Bước tiếp: …" and the footer "Đổi giờ hoặc tắt: /tomtat". Bước tiếp names the budgeted category with the highest percent still under 100% and its amount left per day ("Cà phê còn 155.000đ cho 10 ngày, khoảng 15.000đ/ngày."). If every budget is over, it names the biggest overrun. With no budgets there is no Bước tiếp line.
- **A day with no spending** still gets a summary: "Hôm nay dd/mm: chưa ghi khoản chi nào. Có chi tiền mặt không? Gõ 'cafe 45k' để ghi." then the month lines and the footer.
- **Busy days:** the daily category line shows up to 5 categories, largest first, then "và N danh mục khác"; the total always covers everything.
- **Weekly text:** this week's total against last week ("tăng/giảm N%"; left out when last week had no spending), the top 3 categories of the week, then the same month, Bước tiếp and footer lines.
- **Gợi ý:** a summary with a Bước tiếp line goes through `save_and_send` (source `daily_summary` / `weekly_summary`); without one it is a plain message.
- **Delivery:** with sound (Son chose the time). If the server was down at that time, the summary goes out when it is back, if that is less than 2 hours late and outside quiet hours; otherwise that day is skipped. Never twice for one day. The test-mode instance never sends summaries. /xoadulieu keeps the summary setting (it is how the bot runs, not money data).
- **Implementation (feat-008):** `domain/summary.py` builds the texts from plain numbers; `app/summary.py` (`Summaries`) owns `/tomtat`, its `sum:` buttons and `tick`, which `App.run_summary` exposes to the background loop (every 60 s, main instance only). Spending comes from the same query as /chi (`spending_by_category`, plus `spending_between` for a day or week). Migration 4: `summary_settings` (no row = daily at 21:00) and `summary_sends` (one row per summarised day, written after a successful send). Picking a time while summaries are off turns daily summaries back on. Bước tiếp uses the alert's days left (today included). Copy confirmed by the owner 2026-12-23: "bằng" for a 0% week change, "Nhiều nhất:" before the weekly top 3, "Tuần dd/mm–dd/mm: chưa ghi khoản chi nào." for an empty week, and "đã dùng hết ngân sách" as the Bước tiếp when the worst budget is exactly at 100%.

### 5.9 Hũ, Mục tiêu and payday (F6)

Grilled 2026-12-25. Spec #48, tickets #49 to #55. Built: jars with balances on the web and `/hu` (#49); the payday message and its answers (#51); the question about investments and savings books (#52, live 2026-12-27); Mục tiêu and `/muctieu` (#53, live 2026-12-28); changing percentages, category jars and moving money (#50, live 2026-12-28); Trả từ hũ khác (#54, live 2026-12-28); the coach's lookups (#55, live 2026-12-28). [ADR 0005](adr/0005-hu-la-con-so-tinh-tu-giao-dich.md) covers why a jar is a computed number and not a bank balance.

| Hũ | Default | Categories that spend from it |
| --- | --- | --- |
| Thiết yếu | 55% | Ăn uống, Đi chợ/Siêu thị, Di chuyển, Nhà ở & Hoá đơn, Sức khoẻ, Khác |
| Tiết kiệm dài hạn | 10% | none; holds the Mục tiêu |
| Tự do tài chính | 10% | Đầu tư/Tiết kiệm, counted as money put in, not spent |
| Giáo dục | 10% | Giáo dục |
| Hưởng thụ | 10% | Cà phê, Mua sắm, Giải trí |
| Cho đi | 5% | Gia đình & Hiếu hỉ |

- **What is split:** all Thu nhập, Lương included. Never Chuyển nội bộ. Hoàn tiền goes back to the jar of its category, unless Son chooses another (Trả từ hũ khác).
- **Start:** the latest Lương; it is split and everything after it counts. The two saving jars can take a typed opening amount; the others start at 0.
- **Started by Son** on the page Hũ (`/jars`), which offers the latest Lương; until then nothing changes. Only the start and the two opening amounts are stored (`jar_starts`); `domain/jars.py` works out every balance, in order of time, from the same Thu nhập and Chi tiêu queries as the other pages. Money back from an investment (a Hoàn tiền) first repays what Thiết yếu covered; the rest is Chưa chuyển again. An entry typed for the start day itself ("24/12 cafe 45k") carries the time of day it is typed at, so it may fall before or after the Lương.
- **Carry over:** nothing resets at month end. An overspent jar goes below zero and the next income fills the gap. The bot never moves money between jars by itself, except as Son's answers below say; Son can move it on the web.
- **Payday message:** one Gợi ý within 5 minutes of the Lương being recognised or confirmed, silent 22:00 to 07:00: the Lương, the amount for each jar, and the total to move for the two saving jars, including the saving share of smaller income since the last payday. Buttons: Đã chuyển, Số khác, Bỏ qua lần này. Other income is split without this message.
- **What is not saved** (Bỏ qua, or a smaller amount) goes to Thiết yếu, so the jars still add up to the income. No answer: it stays Chưa chuyển and joins the next payday message.
- **Implementation (feat-020):** `app/payday.py` (`Payday`) looks once a minute, main instance only, for a Lương since the start, at most 7 days old and not from the backfill, that has had no message (`transactions.payday_told`), so it does not matter how a transaction became Lương. Migration 9: `jar_answers` (what was asked, what was moved) and `paydays` (the message that can still be answered). Telegram and the page Hũ settle through one function. An answer is about the amounts Son was shown: more Chưa chuyển since then stays (Số khác uses it before Thiết yếu); less (an investment arrived, an income was corrected) saves nothing and first rewrites the next step, in the Telegram message and in the saved Gợi ý alike.
- **After a confirmation** an investment counts nowhere and is listed on the page Hũ until Son says where it belongs. What decides is whether the bot knew the investment when Son answered (`transactions.known_since`), not only the time: the bank can report a transfer after he has confirmed it. Money returned from an investment first cancels what is held.
- **Where an investment belongs (feat-021):** `app/investments.py` (`Investments`) asks once, a minute after at most, about each investment that may repeat a confirmation or whose memo names a savings book (`tiết kiệm`, `tiền gửi`): Đã tính khi xác nhận (only for the first case), Tiết kiệm dài hạn, Tự do tài chính. Not a Gợi ý. The same sweep rewrites an open question when a confirmation makes the third answer possible, and closes one that needs no answer any more (moved to another Danh mục, deleted, cancelled by money back). The page Hũ lists and answers the same ones, also those from the backfill, which are never asked about in Telegram. The answer fills what is Chưa chuyển at the moment it is given. Migration 10: `transactions.place` and `placed_at`, cleared when it leaves the Danh mục and taken over by the bank's copy of a deleted Nhập tay; `investment_questions`. A Hoàn tiền of an investment is matched to one of exactly that amount, else to the latest before it, whatever Son answered; it leaves the jar that investment is in, and a question is about what is left. A confirmation is used up by the investments answered Đã tính khi xác nhận; once nothing of it is unmatched, later ones count for Tự do tài chính without a question. When a Nhập tay gives way to its bank copy, a jar chosen for the copy stands.
- **Not counted twice:** an Đầu tư/Tiết kiệm transaction that arrives before the confirmation fills the Chưa chuyển part of Tự do tài chính. One that arrives after it makes the bot ask "Đây có phải tiền bạn đã xác nhận không?", and it does not count until answered. Anything extra is added to the jar and taken from Thiết yếu.
- **Trả từ hũ khác:** on the web, a spending transaction can be paid from another jar or a Mục tiêu (a laptop saved for). Its category and Ngân sách do not change.
- **Implementation (feat-023):** `app/paidfrom.py` (`PaidFrom`), only on the page of a transaction, for a Chi tiêu or a Hoàn tiền since the start that is not Đầu tư/Tiết kiệm. The jar is `transactions.paid_jar`; with a Mục tiêu it is Tiết kiệm dài hạn, and one `goal_moves` row (`pays_id`) carries the whole amount. Migration 13.
  - *More than the goal holds:* a goal stops at zero each time its moves are added up in order, and Chưa gán pays the rest. So taking back an earlier payment lets the goal pay more of a later one, and a Hoàn tiền that turns out to be something else never leaves a goal below zero. A payment or a Hoàn tiền says nothing of a goal's pace, and is no part of what the month brought: it counts as if it came before the month began, so what is missing is spread over the months left.
  - *The choice* stays with another Danh mục, and when a Danh mục moves to another jar. It goes when the transaction is deleted or becomes anything else, Đầu tư/Tiết kiệm included. For money out, the bank's copy of a deleted Nhập tay takes it over, whichever came first, unless Son chose for the copy itself; the bot does not match copies of money in.
  - *An ended goal:* the payment stays with Tiết kiệm dài hạn.
- **Mục tiêu:** at most 5 active, each with a name, a target and an optional date. Dated goals first, nearest date first, each getting what it needs per month; the rest is shared equally by goals without a date; what no goal needs stays "Chưa gán". If a date cannot be met, the bot says so with the new expected month. Quỹ khẩn cấp is offered with a target of 3 months of Thiết yếu spending, saying how much data that rests on.
- **Implementation (feat-022):** `domain/goals.py` shares an amount and works out when a goal is full; `app/goals.py` (`Goals`) keeps the goals and shares money inside the transaction that puts it in the jar: an answer about Chưa chuyển, or an investment placed in Tiết kiệm dài hạn. Migration 11 makes the unused `goals` table again without its saved amount and adds `goal_moves`, the only record of what a goal holds. Chưa gán is the jar minus the goals, never stored, so opening amounts and corrections land there (it can be negative).
  - *Needed this month:* what was missing when the month began, divided by the months from now to the month of the date (at least 1), less what it got this month. With pay around the 24th this fills a goal before the month it is needed in.
  - *Late or not:* the pace is what the goal got by sharing in the 28 days up to the last time money came in (one payday and the small amounts after it), or its whole need for that month if that was met. Money comes again a month after the last time. Without a pace nothing is called late, the page shows what the goal takes each month: a goal added, or given another target or date, since money last came in; or one that was never short of money.
  - *Never shared twice:* a move remembers its investment, so one that is corrected and later placed there again only undoes the correction. The proposed Quỹ khẩn cấp is part of the page, not a Gợi ý.
  - *Quỹ khẩn cấp:* a month is complete when the bank's transactions reach back to before it began; a Nhập tay does not count for that. Offered until there is a goal of that name.
  - A move is refused above what its source holds, and a form sent twice moves once.
- **Later changes:** new percentages apply to later income only, so each income keeps the percentages it was split by. Moving a category to another jar recounts from the start, after showing the new balances. Correcting or deleting a transaction updates its jar.
- **Implementation (feat-019):** `app/jarchanges.py` (`JarChanges`) saves the three kinds of change, only from the web. Migration 12 adds `jar_percents` (each set with the time it took effect; an income uses the latest set at the time it occurred, so late or back-dated income gets the older one), `categories.jar` (NULL: the default, which follows the starter and not the name) and `jar_moves`. The balances are still computed.
  - *A Danh mục:* the page works out the balances with and without the change and shows those that differ; the confirmation carries what was shown, and if the amounts have changed since, nothing is saved and the new ones are shown. Đầu tư/Tiết kiệm has no such page. Quỹ khẩn cấp counts the Danh mục that use Thiết yếu now.
  - *Moving money:* at most what the source holds, and from Tiết kiệm dài hạn at most Chưa gán. Into Tiết kiệm dài hạn it is shared between the goals like other money. It says nothing of how fast a goal fills, so it never makes one late. Chưa chuyển does not change. A form sent twice moves once.
- **Where:** a web page Hũ (balances, percentages, categories, goals); `/hu` and `/muctieu` on Telegram, both with a link to the web. No low-jar alerts: Cảnh báo ngân sách stays. The coach reads jars and goals through new lookups and changes nothing (ADR 0004).
- **Implementation (feat-024):** two more lookups in `app/lookups.py`, from `Jars.view` and `Goals.view`, so the same figures as the page. Before the start they return what `/hu` says about starting. A goal without a date has no expected month, on the page or from the coach. No migration.
- **`/xoadulieu`** deletes goals, confirmations, opening amounts and the start, and returns percentages and category jars to the defaults.
- **Slices:** (1) jars on the web and `/hu`; (2) payday message, its buttons and the double-count question; (3) Mục tiêu, `/muctieu` and Trả từ hũ khác; (4) coach lookups. Slice 1 needs a migration.

**To settle in the spec:**

- No transaction is marked Lương in the live data yet (checked 2026-12-25). Son marks the one of 24 December before the jars start.
- Categories Son adds later need a jar. Proposed: Thiết yếu until changed.
- Splitting leaves a few đồng over. Proposed: they go to Thiết yếu.

### 5.10 Sao lưu (feat-013, ADR 0006)

Grilled 2026-12-27, spec #61. Built: `app/backup.py` (`Backups`), `adapters/r2.py`, `backup_check.py`. Setup and restore steps: [backups.md](backups.md).

- **What:** the live database only, never the test-mode one. Secrets and `linked_accounts.toml` are not included; they are entered again from the owner's password manager.
- **When:** 03:00 every night. Also when a new version starts with migrations to apply, before the first one: if that backup fails, the version does not start and the data is untouched.
- **How:** consistent SQLite copy → integrity check → encrypt to the `age` public key → upload to one private Cloudflare R2 bucket → confirm the upload is complete. The access key reads and writes that bucket only.
- **Keys:** the owner creates the pair on the Mac. The private key lives in the password manager plus one offline copy, never on the server or in chat.
- **Kept:** 30 days. The bot deletes old backups only after a new one succeeded, so the last good one always stays. No expiry rule in R2.
- **`/xoadulieu`:** erases the server data at once, then every backup. If R2 cannot be reached, the bot says the backups are not deleted yet, retries hourly, makes no new backup meanwhile, and says when they are gone.
- **Messages:** one when there has been no good backup for 2 days, one when it works again, and a reminder every 3 months to try a restore. Cài đặt shows the last good backup.
- **Not set up yet:** without the R2 settings the bot runs as usual, Cài đặt says "Sao lưu: chưa bật", and the rule about migrations does not apply.
- **Restore:** written steps, no button: download the latest file, open it on the Mac with the private key, run a check command that shows its date and row counts, copy it to the server. One real restore before the feature counts as done.

- **Implementation:** its own thread, so a slow R2 never holds up transaction messages. The copy is made with `VACUUM INTO`: a plain SQLite copy keeps the text of deleted rows. The bucket's listing says what exists; names carry the Vietnam time and the schema version, so no other database replaces a good one, and only names the bot itself would give are ever deleted. State lives in `meta`, which a wipe leaves alone: the last good one (also written into each copy), a pending erase, and what Son was told. No migration.
- **Before a migration** `App.setup` waits: one Telegram message for that version, a retry every 30 seconds, nothing served meanwhile. The health check stays red, so Coolify may drop the new version after about 2 minutes and keep the old one (from its documentation, not tried live); then a Redeploy is needed.
- **Two processes on one database** (a deploy's overlap): each makes its own temporary copy, and an upload is deleted again if the data was wiped meanwhile.
- **Another bucket later:** the bot remembers where Sao lưu were put, and a wipe names a place it can no longer reach.
- **Some settings missing or wrong:** backups are off and Cài đặt names the variables, never their values.
- **Reconciliation** now reaches from 48 hours before its last success (at most 90 days), so a long outage or a restored Sao lưu leaves no gap.
- **Key type:** classic X25519 (`age-keygen -pq=false`). The current `age` tool makes a post-quantum key by default, which the released `pyrage` 1.4.0 cannot encrypt to.

### 5.6 Web app (F11, ADR 0003)

Grilled 2026-12-23. Replaces the read-only page of ADR 0001.

- **Purpose:** look and manage in the browser; Telegram stays where Son logs and gets told. Son only (Phase 1). The web app never sends notifications; alerts and Tóm tắt still go to Telegram. No coach chat (F1) on the web yet.
- **Stack:** server-rendered by the same Starlette app (Jinja2 templates), one deploy. S1 uses plain links and GET forms: every view lives in the query string (`tab`, `m`, `p`, `from`, `to`, `cat`, `kind`, `q`, `n`), so back and deep links work, with no JavaScript at all. S2 keeps it that way (no htmx): every change is a POST form with the CSRF token, answered by a 303 back to where Son was (`back`, a path on this app only) and a one-line confirmation carried once in a short-lived cookie. Charts are inline SVG and CSS bars: no chart library. Phone-first; centred with a max width on wide screens; light/dark follow the device; Vietnamese copy.
- **Layout:** bottom tab bar Tổng quan · Giao dịch · Gợi ý · Cài đặt. The app is at the root of the bot's domain; webhooks stay under `/webhooks/…`, health at `/healthz`.
- **Slices:** S1 look (login, sessions, /dangxuat, dashboard, Gợi ý history, read-only transaction list with search and filters); S2 manage transactions (category, kind, Xoá, add Nhập tay); S3 settings (Ngân sách, Tóm tắt, export CSV, delete all data); S4 categories (add, rename, hide). Each slice is grilled in detail and specced on its own.
- **Edits act like the same Telegram tap:** a web change goes through the same `App` functions as the buttons, so it learns the Quy tắc phân loại, can trigger a Cảnh báo ngân sách in Telegram, and edits that transaction's original Telegram message so the chat stays true. Deleting all data from the web is confirmed in Telegram.
- **Transaction list:** date and time, memo (long digit runs masked, as for the LLM), amount (money in green / out), category, source tag (Ngân hàng / Nhập tay); never an account number. Filters: month, category, kind (Chi tiêu / Thu nhập / Chuyển nội bộ / Hoàn tiền), text search over the memo. 50 per page, newest first.
- **Login:** `/web` sends a one-time link (preview off) valid for 15 minutes; a new `/web` voids the previous unused link. Opening it shows a [Vào ứng dụng] button; only that POST uses up the token (no link preview or scanner can), then a redirect to `/` so the token never stays in the address bar. An expired or reused link: "Đường dẫn đã hết hạn hoặc đã được dùng. Gõ /web trong Telegram để lấy đường dẫn mới."
- **Sessions:** server-side, a fixed 30 days (no sliding), cookie Secure + HttpOnly + SameSite=Lax. Đăng xuất ends this device only; `/dangxuat` and /xoadulieu end every session; `/dangxuat` replies "Đã đăng xuất N phiên."
- **Security:** a CSRF token on every POST form made inside a session (POST /login has no session yet: its one-time token is the secret); `X-Robots-Tag: noindex` and `Cache-Control: no-store` on every response; tokens are 32 random bytes stored hashed. Only the main instance serves the app; test-mode data never appears. Pages send no referrer; Telegram link previews are off for every bot message so nothing fetches a one-time link.
- **Interaction log:** using the web app writes `interactions` kind `web` at most once a day; each web change or Xoá writes `web_edit`, each web Nhập tay `manual_entry`.
- **Prototype (before the spec):** interactive phone + wide-screen prototype on a private Claude design canvas: https://claude.ai/artifact/GfLrRgq8Do2ywwSRQtdR4t. Rebuilt after reviewing Copilot Money, Monarch and YNAB; Son confirmed (2026-12-23), and these replace the round 3 Tổng quan details where they differ:
  - *Pace, not just percent:* the month's cumulative spending line against last month's total spread evenly (dotted), with a badge ("Nhanh/Chậm hơn tháng trước N% ở cùng thời điểm", ±3% = "Ngang nhịp").
  - *Budgets by pace:* green "Đúng nhịp"; orange "Có thể vượt X" when spent ÷ days so far × days in month is over the limit (current month); red "Vượt X" once over; a faint mark for today; "Còn X · Y/ngày". Telegram alerts keep 80%/100%.
  - *Cần xem lại:* the count of the month's spending in Khác (or not sorted yet) plus money in still waiting for the Lương answer (S2), opening Giao dịch on the `kind=review` filter; each fix returns to that list.
  - *Tổng vào và ra:* 1T/3T/6T/9T/12T ending at the selected month, or Tùy chọn (Từ tháng / Đến tháng, swapped if reversed); Tiền vào (Lương + Thu nhập), Tiền ra (Chi tiêu minus Hoàn tiền), Để dành; saving rate; monthly average; in/out bars per month; Vào từ and top 3 Ra nhiều nhất. Chuyển nội bộ counts as neither.
  - *Giao dịch:* grouped by day with the day's money-out total; category icons; Ngân hàng / Nhập tay tag; count and in/out totals of the filtered view.
  - *Gợi ý:* Bước tiếp in its own highlighted box.
  - *Cài đặt:* "Sắp có" list, the note, then the session card with Đăng xuất last.
  - *Wide screen:* sidebar and two-column Tổng quan from 900 px; phones keep the bottom tab bar. Font Be Vietnam Pro.
- **Spec:** S1 is issue #22; S2 is issue #25; S3 is issue #29; S4 is issue #33.
- **S1 details (round 3):** spec S1 only; S2 and S3 are grilled right before each.
  - *Tổng quan:* month pills (last 6 months, current selected); the month total; one bar per category, largest first, spent / budget (%) like /chi, neutral under 80%, amber 80–99%, red at 100%+, "chưa đặt" without a budget; 6 bars of monthly totals below; tapping a category opens Giao dịch filtered to it and the month.
  - *Gợi ý:* the same month pills; newest first with date, time and a label (Cảnh báo ngân sách / Tóm tắt hàng ngày / Tóm tắt hàng tuần); the text as sent. Empty: "Chưa có gợi ý nào trong tháng này. Gợi ý đến từ cảnh báo ngân sách và tóm tắt (/ngansach, /tomtat)."
  - *`/web` reply:* "Đường dẫn vào ứng dụng web (dùng một lần, hết hạn sau 15 phút):" with a [Mở ứng dụng] URL button, with sound.
  - *Cài đặt in S1:* only Đăng xuất and "Đổi ngân sách, tóm tắt và các cài đặt khác trong Telegram (sắp có trên web)."
  - *Help and menu:* `/web` and `/dangxuat` join help, /start and the command menu; the /start two-step-verification note says the web app depends on it too.
- **S2 details (grilled 2026-12-23, ADR 0003 update):**
  - *Routes:* `GET /tx/{id}` (the transaction page), `POST /tx/{id}` with `action` = `category` | `internal_transfer` | `income` | `salary` | `refund` (+ `category`) | `delete`, `GET /tx/{id}/xoa` (the one confirm step), `GET`/`POST /tx/new` (the Nhập tay form). A missing or deleted id: "Không tìm thấy giao dịch" (404).
  - *Shared actions:* `App.change_transaction`, `App.delete_manual_entry` and `App.add_manual_entry` are what the Telegram buttons call too: kind and category, the Quy tắc phân loại (never for Hoàn tiền), the budget re-check (a removed Hoàn tiền counts as spending going up), and a silent redraw of the Telegram message(s) that show the transaction; an edit Telegram refuses is logged and skipped. Deleting a Nhập tay also redraws any bank message whose duplicate note pointed at it.
  - *Transaction page:* amount, Danh mục or kind, masked memo, time, source (account label or Nhập tay), balance when sent; the possible duplicate from the other side (both pages, ±24 h) with a link and, on the bank page, Xoá khoản nhập tay; the Lương question; the category grid (money out) or Thu nhập/Lương/Chuyển nội bộ plus Hoàn tiền per category (money in); Xoá for Nhập tay only.
  - *Nhập tay form:* Tiền ra/Tiền vào, Số tiền (the bot's notation), Nội dung, Ngày (any past day at the current time of day, never the future), Danh mục and Loại (both always shown; the server uses the one that applies). Tự động categorises like a typed entry; an explicit choice teaches a rule, Hoàn tiền excepted. No Telegram message; saving opens the entry's page.
  - *Confirmations:* "Đã đổi sang Ăn uống", "Đã ghi là Chuyển nội bộ", "Đã xoá: −45.000đ · cafe", "Đã ghi: −45.000đ · Ăn uống", with " · lần sau mình nhớ" only when a rule was saved.
  - *Interaction log:* `web_edit` per change or Xoá, `manual_entry` per form entry.
- **S3 details (grilled 2026-12-24, ADR 0003 update; feat-010):**
  - *Routes:* `GET /settings/budgets`, `GET`/`POST /settings/budgets/edit` (`cat` by name), `GET`/`POST /settings/summary`, `GET /settings/export.csv`, `GET`/`POST /settings/delete` (only asks).
  - *Shared actions:* `Budgets.set_limit`, `Summaries.change`, `App.export_csv` and `App.request_delete` (the `/xoadulieu` warning; the wait for XOÁ starts only after it was sent).
  - *Cài đặt:* Ngân sách, Tóm tắt, Xuất CSV and Xoá dữ liệu become working rows; Danh mục followed in S4. Still no JavaScript; every change is a CSRF-protected POST; no migration expected.
  - *Ngân sách:* one page lists every danh mục with this month's spending and its budget; tapping one opens a form in the bot's notation ("3tr", "500k") with a separate Bỏ ngân sách button. An invalid amount shows the error on the form and keeps what was typed. Same rules as `/ngansach`: from this month on, repeats monthly, past months keep their limit, thresholds already passed under the new limit do not alert. The confirmation shows on the web only.
  - *Ways in:* Cài đặt, and a Sửa link on the Ngân sách card of Tổng quan (current month only). A category there still opens its transactions. Saving returns to Tổng quan when the edit started there, else to the Ngân sách list.
  - *Tóm tắt:* the `/tomtat` choices (Hàng ngày, Hàng tuần, Tắt; the same hours) in one form with Lưu; Tắt ignores the time.
  - *Xuất CSV:* a browser download of exactly the `/export` file, all transactions.
  - *Xoá dữ liệu:* the page says what will be lost and has Gửi xác nhận tới Telegram; the bot sends the `/xoadulieu` warning, with sound even in quiet hours, and deletes only when Son types XOÁ there within 5 minutes. The web then says "Đã gửi. Mở Telegram và gõ XOÁ trong 5 phút tới." No cancel button on the web. If the Telegram send fails, the web says so and no delete stays pending. The wipe ends the web sessions, as today.
  - *Interaction log:* `web_edit` per Ngân sách or Tóm tắt change; CSV and delete requests are not logged separately.
  - *Out of scope:* past or future months' budgets, an overall budget, filtered CSV, custom Tóm tắt times.
- **S4 details (grilled 2026-12-24, ADR 0003 update; built as feat-012):**
  - *Actions:* add, rename, change icon, hide and show again (Ẩn / Hiện lại), on the web only. Khác can be neither renamed nor hidden.
  - *Page:* Cài đặt → Danh mục lists the visible ones with their icons, + Thêm danh mục at the top and an Đã ẩn section with Hiện lại at the bottom. Tapping one opens a form: name, icon, Lưu, Ẩn (no extra confirm; the form says the budget is removed). A new one goes just before Khác.
  - *Names:* 1 to 30 characters; unique ignoring accents, case and punctuation, hidden ones included (then the page offers Hiện lại); not Lương, Thu nhập, Hoàn tiền or Chuyển nội bộ; at most 30 visible. The form says the name is sent to the LLM, so no private details, and that a clear name helps it choose.
  - *Icon:* one of about 12 ready-made icons, each with its colour; default a neutral tag. A rename keeps it.
  - *Rename:* applies to transactions, refunds, rules, budgets, alert thresholds and later CSV files, for every month. Saved Gợi ý keep their text; old Telegram messages change only at their next edit.
  - *Hide:* gone from every picker and from what the bot may choose; still shown wherever it has transactions (Tổng quan, /chi, Giao dịch and its filter, CSV). Its rules pause until shown again. Its Ngân sách is removed from this month on; past months keep theirs.
  - *Categorising:* built-in keywords belong to the category, not its name, and still come before the LLM. A new category needs no keywords: the LLM sees its name, and corrections teach rules. Old transactions are never re-sorted.
  - *Telegram:* buttons carry a fixed id instead of a list position. Buttons on old messages keep picking the right category (their positions are those of the 12 starters); if it is hidden now, nothing changes and the current choices are shown.
  - *Start-up:* starter categories are only added once. Today every start re-adds a missing one, which would undo a rename.
  - *`/xoadulieu`:* back to the 12 starters; its warning also names danh mục.
  - *Migration:* number 6 adds `starter` (which starter a category came from: keywords, icon and old buttons follow it), `hidden` and `icon`, and rebuilds the table with AUTOINCREMENT so an id in an old button never comes back as another category. Each migration and its version row are one transaction: an interrupted start does it again.
  - *One owner:* `app/categories.py` holds the list; App, budgets and web pages read and change it only there. Names are stored in other tables, so the list changes only under its lock, `steady`; code that reads a name and uses it after a Telegram send holds the lock too. An LLM call does not: `settle` turns its answer into today's name when saving (Khác if hidden meanwhile).
  - *Routes:* `/settings/categories`, `/settings/categories/new`, `/settings/categories/{id}`.
  - *Interaction log:* `web_edit` per saved change.
  - *Out of scope:* merging, reordering, deleting for good, own keywords, Telegram commands.
- **Gợi ý:** shown from the saved rows only; every Gợi ý is written by `save_and_send` in `app/suggestions.py` (architecture rule in `CLAUDE.md`, ADR 0001/0003).

## 6. Data model

All tables have `user_id` (except `prices` and `raw_webhooks`). Money is `INTEGER` VND. Times are stored in UTC; the budget month is computed in Asia/Ho_Chi_Minh.

```mermaid
erDiagram
    users ||--o{ linked_accounts : owns
    users ||--o{ transactions : has
    linked_accounts ||--o{ transactions : "source of"
    users ||--o{ categorisation_rules : learns
    users ||--o{ categories : uses
    users ||--o{ budgets : sets
    users ||--o{ goals : sets
    users ||--|| profile : has
    users ||--o{ messages : chats
    users ||--o{ interactions : logs
    raw_webhooks ||--o| transactions : "becomes"
```

Additions to the PRD tables, needed by this design:

| Table | Why |
| --- | --- |
| `jobs` (id, type, payload, status, attempts, run_after, last_error) | durable background work and retries |
| `llm_usage` (user_id, model, input_tokens, output_tokens, cost_vnd, created_at) | the monthly LLM limit: notice at 80%, coach pauses at 100% (5.4) |
| `transactions.external_ids` (webhook id, API id, reference code) | cross-source dedup (5.3) |
| `telegram_updates` (update_id, user_id, handled_at), `transactions.update_id` | each update once (5.4); kept 7 days, also through /xoadulieu |
| `jar_starts` (user_id, started_at, long_term_vnd, freedom_vnd, created_at) | when the jars started and what the saving jars held (5.9); balances are never stored |
| `jar_answers` (id, user_id, answered_at, long_term_vnd, freedom_vnd, moved_vnd) | what Son was asked to set aside and what he moved (5.9) |
| `jar_percents` (id, user_id, since, one column per jar) | each set of percentages Son chose, from when it applies; none: the defaults |
| `jar_moves` (id, user_id, moved_at, from_jar, to_jar, amount_vnd) | money Son moved between jars (5.9) |
| `categories.jar` | the jar Son chose for a Danh mục; NULL: its default |
| `goal_moves` (id, user_id, goal_id, moved_at, amount_vnd, shared, transaction_id, pays_id) | the only record of what a goal holds (5.9); `pays_id`: the transaction it pays for |
| `transactions.paid_jar` | the jar Son chose to pay for it (Trả từ hũ khác); NULL: the one of its Danh mục |
| `paydays` (id, user_id, suggestion_id, long_term_vnd, freedom_vnd, open) | payday messages; at most one can still be answered |
| `transactions.payday_told`, `transactions.known_since` | the payday message went out; the first answer given when this investment was already counted |
| `transactions.place`, `transactions.placed_at` | where Son said an investment belongs, and when |
| `investment_questions` (id, user_id, transaction_id, text, telegram_message_id, open) | questions in Telegram; one open per transaction |
| `held_messages` (id, user_id, text, typed_at, used) | texts the bot is unsure about (5.4); text gone once used or after 24 hours |
| (none for manual entries) | saved at once with Đổi danh mục + Xoá, no confirm status (F3 grill 2026-12-22) |

Migrations: numbered SQL files applied at start-up, recorded in a `schema_version` table.

## 7. Security

| Threat | Control |
| --- | --- |
| Forged SePay call | HMAC-SHA256, 300 s timestamp window, constant-time compare; optional IP allow-list in Caddy |
| Forged Telegram call | Telegram webhook secret token header checked on every request; random webhook path |
| Other Telegram users | Only `telegram_id` in `users` is served; everyone else gets no reply |
| Lost phone / hijacked Telegram | /start recommends Telegram two-step verification; /xoadulieu needs typed “XOÁ” |
| Secrets in logs | httpx request logging off (Telegram URLs carry the bot token); test asserts the token never reaches the logs |
| Data sent to the LLM | OpenRouter adapter sends only to providers that collect no prompts (`data_collection: deny`) and masks account numbers (`****8888`) and drops names it doesn’t need; unit test asserts no 6+ digit runs leave the process |
| Disk theft / provider access | Encrypted volume; backups are `age`-encrypted before upload; the key stays off the server |
| Secrets in git | `.env` on the server only, `.gitignore`d; CI secret scan |

## 8. Operations

- **Deploy:** Docker Compose (app + Caddy) on the VPS; deploy is `git pull && docker compose up -d --build`, run by Son. No auto-deploy in the MVP.
- **Backups:** section 5.10 and [backups.md](backups.md).
- **Health:** `/healthz` checks the database and the age of the last processed job. External uptime ping (free tier) alerts if it is down.
- **Self-alerts to Son (Telegram, not silenced):** job failed 5 times, unknown account in a webhook, reconciliation found missed transactions, price fetcher stale for more than 48 h, LLM spend at 80% of cap, no good Sao lưu for 2 days, a new version waiting for its Sao lưu.
- **Logs:** structured JSON to stdout, rotated by Docker; never log raw payloads or account numbers.

## 9. Schedules (Vietnam time)

| Job | When |
| --- | --- |
| Reconcile since the last success, at least 48 h | hourly |
| Gold and deposit rates | 08:30 and 14:30 daily (gold); 09:00 daily (rates) |
| Daily / weekly summary | at the time Son sets, moved out of quiet hours |
| Health score (F10) | 08:00 on the 1st |
| Backup (5.10) | 03:00; reminder to try a restore every 3 months |

## 10. Mapping to the first build (feat-001)

| feat-001 item | Parts of this design |
| --- | --- |
| Bot locked to Son | `adapters/telegram`, `users`, secret-token check |
| Linked-account config | `config.py` → `linked_accounts` on start-up |
| SePay webhook, HMAC, dedupe, test mode | `app/web.py`, `adapters/sepay`, `raw_webhooks` (test mode = SePay sandbox webhook pointing at a staging path) |
| F2 categorise + fix button | 5.1, 5.2, `domain/categorise.py`, `categorisation_rules` |
| 90-day backfill, reconciliation | 5.3 |
| F5 export / delete | `/export` streams CSV (UTF-8 with BOM so Excel shows Vietnamese); `/xoadulieu` deletes per `user_id` in one transaction |
| Interaction log | Telegram adapter writes `interactions` on every user-started update |

## 11. Decisions this design makes (confirm or change)

1. **Reconcile hourly over the last 48 h**, not daily as the PRD says. SePay advises every 15–30 minutes, because deliveries stop after about 7 retries in 33 minutes. Hourly API calls cost nothing extra.
2. **One process with a SQLite job table**, not Redis or a managed queue.
3. **Ports-and-adapters layout** as in section 4.
4. **Python libraries:** an ASGI framework (Starlette or FastAPI), python-telegram-bot in webhook mode mounted on our own route, `httpx` for SePay, OpenRouter and scrapers. Exact APIs not yet checked against current docs.
5. **Models:** all through OpenRouter ([ADR 0002](adr/0002-goi-llm-qua-openrouter.md)): `anthropic/claude-haiku-5.5` for categorising (a free model can be listed first by env var), parsing, receipts and scam check; `anthropic/claude-sonnet-5.6` for the coach, picked in a blind comparison with Haiku (5.4).

## 12. Open items to verify in M1

- One shared dedup key between the webhook payload and the v2 API (5.3).
- Whether v2 API calls count against the Free plan quota.
- SePay’s IP list (developer.sepay.vn/en/dia-chi-ip) for the Caddy allow-list.
- Whether SePay test mode can send to the same endpoint with a different secret.
