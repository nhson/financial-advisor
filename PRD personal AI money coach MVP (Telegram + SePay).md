# PRD: personal AI money coach MVP (Telegram + SePay)

Dec 19, 2026 · @Son Ng · revised after grilling, Dec 19, 2026

## In plain words

A chat bot on Telegram that watches your bank account and helps you understand your money. A typical day:

1. You pay 45.000đ for a coffee from your TPBank account. About a minute later the bot sends: “−45.000đ · Cà phê”, with a button to change the category if it guessed wrong.
2. You pay cash for lunch, so the bank never sees it. You type “cơm trưa 50k” (lunch 50k) and the bot records it.
3. You move 2 triệu to your MoMo wallet. That is not spending, only moving your own money, so you tap “Chuyển nội bộ” once. The bot remembers and won’t ask again for that wallet.
4. You ask “tháng này tiêu bao nhiêu?” (how much did I spend this month?) and get a short answer with real totals from your own records.
5. When your salary arrives, the bot suggests an amount to set aside. On the 1st of each month it sends a simple score of how the month went and 3 things to try next.

Two things people ask first:

- **Can the bot take my money?** No. It can only read the list of transactions the bank sends through SePay. It cannot send, move or withdraw money.
- **Who can see my data?** Only your Telegram account, so anyone holding your unlocked phone could too. Turn on Telegram’s two-step verification (Settings → Privacy and Security → Two-Step Verification) so a stolen SIM or login code is not enough to get in.

### Words used here

| Word | Meaning |
| --- | --- |
| SePay | A Vietnamese service that reads your bank account and passes each transaction to the bot. You connect your bank to it once. |
| Linked account (Tài khoản liên kết) | A bank account connected through SePay, so its transactions arrive by themselves. |
| Money in / money out | Money arriving in the account / leaving it. Some banks only report money in to SePay, so spending from them must be typed. |
| Memo (nội dung chuyển khoản) | The note written on a bank transfer, e.g. “tra tien an toi”. |
| Counterpart account (tài khoản đối ứng) | The other side of a transfer: who sent you money, or whom you paid. |
| Internal transfer (Chuyển nội bộ) | Moving money between your own accounts or wallets. Not spending, not income. |
| Refund (Hoàn tiền) | Money paid back for something you already spent on. It lowers that spending instead of counting as income. |
| Budget | The most you plan to spend in a category this month, e.g. 3 triệu for Ăn uống. |
| Savings rate | The part of this month’s income you did not spend. Income 20 triệu, spending 15 triệu → 25%. |
| Emergency fund | Money kept aside for surprises (job loss, illness), counted in months of normal spending. |
| Term deposit (gửi tiết kiệm có kỳ hạn) | Money left at a bank for a fixed time (1, 6, 12 months…) for interest. Online rates are usually a little higher than rates at the counter. |
| Gold buy / sell price | The dealer’s prices. When you buy gold you pay the **sell** price; when you sell it you get the **buy** price. The gap is what you lose if you buy and sell at once. |
| Personal income tax deduction (giảm trừ gia cảnh) | Part of your income that is not taxed: VND 15.5 million a month for yourself, 6.2 million for each person you support. |
| Tax brackets (biểu thuế lũy tiến) | Higher slices of income are taxed at higher rates; 5 slices in 2026. |
| AI / LLM | The language model (Claude) that reads your messages and writes the answers. It sees amounts and memos, never full account numbers. |

Technical details for building the bot are in the appendix.

## Overview

Build a personal AI money coach as a Telegram bot, with Son as the only user, fed by his own bank transactions through SePay webhooks. It is a side project that tests the product before any public launch. Background research lives in [AI financial advisor for Vietnam: feature research](https://claude.ai/artifact/K5s95gQX49Hu2MS8THQZaY). Domain terms (Vietnamese) are defined in `CONTEXT.md`.

Goals:

- Know where money goes each month without typing most transactions.
- Get timely nudges: overspending alerts, payday savings, gold and deposit-rate checks.
- Learn which features earn daily use before building for other people.

Success criteria after 8 weeks of use:

- At least 90% of bank transactions arrive and are categorised automatically, with at most 10% needing a manual fix.
- Son opens or replies to the bot on at least 5 days a week, measured from the interaction log.
- Monthly AI and hosting cost stays under VND 200,000, with an alert at 80%.

## Scope

The MVP has 10 features for one user (Người dùng). Each user owns one or more linked accounts (Tài khoản liên kết). In the MVP the only one is Son’s personal TPBank account, linked by hand at my.sepay.vn and registered with the bot in a config file; the bot uses Son’s own SePay account and standard webhooks instead of Bank Hub. The design keeps linked accounts as a concept so that a later public version can let each user link their own banks through SePay.

**In scope:** AI coach chat (voice in P1), SePay auto-tracking with 90-day backfill and daily reconciliation, manual and receipt entry (voice in P1), budgets and alerts, scam check, savings goals with payday nudges, deposit rates and gold prices, personal income tax helper, monthly health score, data export and delete, interaction log, a web app beside Telegram for looking and managing (F11, ADR 0003).

**Out of scope:** multiple users and sign-up, a self-serve linking flow (SePay Bank Hub), consent flows for other people, payments or investing, specific stock or fund picks, portfolio tracking, debt planner, insurance check, family mode, Zalo, web sign-up for other users or a separate web frontend (the F11 web app is for Son only, ADR 0003), mobile app, long-term coach memory.

## Functional requirements

Each feature ships when its acceptance criteria pass. The first build (feat-001) is plumbing plus F2 and F5; daily use starts as soon as it ships. The remaining features form a backlog ranked by what daily use shows is missing.

| ID | Feature | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- | --- |
| F1 | AI money coach | Answer money questions in Vietnamese by text, using Son’s own data; voice notes in P1. Answers use plain words, as to a friend: any financial term is explained in one short phrase the first time it appears, and amounts are rounded (2,3 triệu, not 2.347.500đ) unless exact figures are asked for | Replies in under 10 seconds; answers about spending quote real totals from the database, never model guesses; a reviewer with no finance background understands 9 of 10 sample answers without looking anything up | P0 (voice P1) |
| F2 | Auto-tracking | Store every SePay transaction and categorise it; backfill the last 90 days on first run; daily reconciliation against the SePay API | A test transfer shows up in the bot within 1 minute, with category and a fix button; backfill sends one summary, not one message per transaction | P0 |
| F3 | Manual and receipt entry | Parse “cafe 45k” and receipt photos into transactions; voice notes in P1 | 9 of 10 sample entries parse with the right amount and category | P0 (voice P1) |
| F4 | Budgets and alerts | Monthly budget per category; alert at 80% and 100%, each with one concrete next step (e.g. how much is left per day until month-end); daily or weekly summary | Alert fires on the transaction that crosses the threshold; summary arrives at the set time | P0 |
| F5 | Data export and delete | /export sends a CSV; /xoadulieu wipes all data after a confirm step | CSV opens in Excel; after delete, no transactions, rules, budgets, goals or chat remain | P0 |
| F6 | Six jars (Hũ), savings goals and payday message | All Thu nhập is split into six fixed jars by percentage; each category spends from one jar; balances carry over. When a salary (Lương) payment arrives, a message shows the split and asks Son to move the saving part. Savings goals (Mục tiêu) with a target and optional date live inside the jar Tiết kiệm dài hạn. See ADR 0005 | Message arrives within 5 minutes of the salary being recognised or confirmed; the split adds up to the income; saving jars and goals grow only when Son confirms or an Đầu tư/Tiết kiệm transaction arrives, and never twice for the same money | P1 |
| F7 | Deposit rates and gold | /laisuat shows the best rates by term; /vang shows gold buy-sell prices; optional daily gold alert | Data shows its source and time; when a fetch fails, the last value is shown with its age | P1 |
| F8 | Tax helper | /thue estimates monthly and yearly personal income tax with 2026 deductions (VND 15.5 million personal, 6.2 million per dependant) and 5 brackets; every answer is labelled as an estimate that does not replace the official tax settlement (quyết toán thuế) | Matches a hand calculation for 3 test salaries; the estimate label is always shown | P1 |
| F9 | Scam check | Forward a message, link or account number for a risk verdict in plain words, always followed by what to do next (e.g. do not transfer; call the bank on the number printed on your card) | Flags police-impersonation, prize and high-return investment patterns in a test set; every verdict includes a next step | P1 |
| F10 | Monthly health score | Score from savings rate, emergency fund months, budget adherence; 3 next steps | Sent on the 1st of each month with the inputs shown | P1 |
| F11 | Web app beside Telegram | A phone-first web app, for Son only, to look and manage (Telegram stays where he logs and gets told): dashboard of spending by category against budgets and trends over months; Gợi ý history; transaction list with search, filters and edits (category, kind, Xoá); add a Nhập tay entry; set Ngân sách; settings (Tóm tắt, categories); export and delete. No coach chat yet; never sends notifications. Login: `/web` sends a one-time link valid for 15 minutes; the session lasts 30 days; Đăng xuất, `/dangxuat` and /xoadulieu end sessions; deleting all data from the web is confirmed in Telegram. Built in vertical slices (S1 look, S2 transactions, S3 settings, S4 categories). See ADR 0003 | Every Gợi ý sent in Telegram appears in the app; totals match /chi; an edit on the web acts as the same tap in Telegram; an expired or reused link is refused; no account numbers in the app | P1, after F4 |

Budgets, /chi and the health score use the budget month (Tháng ngân sách): the calendar month in Vietnam time, not the pay cycle. Payday only triggers the message that splits the salary into jars. Jars (Hũ) are not monthly: they carry over.

## Telegram bot

The bot answers only Son’s Telegram user ID and ignores every other chat. Free text always works: anything a command does can also be asked in ordinary words (“tháng này tiêu bao nhiêu?”), and the coach handles it (voice in P1). Commands are only shortcuts, and buttons are offered wherever a choice is needed so nothing has to be typed exactly.

| Command | What it does |
| --- | --- |
| /start | Welcome, AI disclosure, set monthly income and payday |
| /chi | Spending this month by category |
| /ngansach | View or set budgets |
| /hu | What is left in the six jars, with a link to the web |
| /muctieu | Progress of the savings goals, with a link to the web |
| /laisuat | Best deposit rates by term |
| /vang | Gold buy-sell prices |
| /thue | Personal income tax estimate |
| /diem | Latest health score |
| /web | One-time login link to the web app (F11) |
| /dangxuat | End every web session |
| /export | CSV of all transactions |
| /xoadulieu | Delete all data (asks to confirm) |

Message rules:

- Every new bank transaction gets a short message with amount, category and inline buttons to change category, mark it as an internal transfer (Chuyển nội bộ) or, for money in, mark it as a refund (Hoàn tiền).
- The message is sent silently (no sound) during quiet hours and when a learned categorisation rule matched.
- Alerts and summaries respect quiet hours, 22:00 to 07:00 Vietnam time, except scam warnings.
- AI answers end with a short note when they touch investing: education only, not investment advice.
- /xoadulieu deletes transactions, categorisation rules, budgets, jars (percentages, start, confirmations), goals, Gợi ý, chat history and the interaction log, and ends every web session. It keeps the linked-account config and the Telegram ID so the bot still works. The confirm message lists in plain words what will be lost, says it cannot be undone, and says that SePay’s own copy of the data is not touched (Son controls that at my.sepay.vn). Deletion needs a deliberate act: Son must type the word “XOÁ”; a single tap is not enough.
- Every Gợi ý (suggestion: a concrete next step such as a savings amount or money left per day) is saved when it is sent, so the web page can show its history.
- Every interaction Son starts (message, command, button tap, web page view at most once a day) is logged with its date, to measure the 5-days-a-week criterion.

## How bank transactions arrive (SePay)

Son’s only linked account is a personal TPBank account, already connected at my.sepay.vn. TPBank syncs both money in and money out, so spending tracking works fully. The bot gets its own SePay webhook with event type All (money in and out) and HMAC-SHA256 signing. The existing webhook to another project is left alone.

SePay plan: Free, 50 transactions a month. Only money in counts toward the quota and money out is not counted; going over still delivers transactions. That is enough for personal use.

Bank support for personal accounts, for later linked accounts ([SePay docs](https://developer.sepay.vn/en/sepay-webhooks/tai-khoan-ngan-hang.md)):

| Bank | Money in | Money out |
| --- | --- | --- |
| ACB, MBBank, TPBank | Yes | Yes |
| Sacombank, VietinBank | Yes | Yes |
| VPBank (NEO), BIDV, KienlongBank, MSB, OCB | Yes | No |
| Vietcombank, Techcombank | No personal support | No |

In short: each time money moves, SePay tells the bot within seconds; the bot checks the message really came from SePay, ignores repeats, files the transaction and messages Son. Once a day it double-checks with SePay that nothing was missed. Step-by-step handling is in appendix A1.

Money out:

- Spending (Chi tiêu) is money out minus internal transfers, minus refunds, within a budget month.
- Internal transfers (Chuyển nội bộ) are money moved between Son’s own accounts, wallets or savings: to MoMo, another bank or a term deposit. Example: Son moves 2 triệu to MoMo; that is not spending, so he taps “Chuyển nội bộ”. With one linked account they appear only as money out. Son marks them with the button, and the bot learns the receiving account as a rule, so later transfers to it are flagged automatically. Matching one out and one in by amount and time applies only once a second account is linked.

Money in:

- Income (Thu nhập) is money Son earned. Salary (Lương) is a kind of income. The first time a large payment arrives near payday, the bot asks “Đây có phải lương không?” and, once Son confirms, learns the sender account and memo pattern as a rule.
- A refund (Hoàn tiền) is money paid back for earlier spending, such as a friend’s share of a meal or a shop refund. It reduces spending in a category Son chooses and does not count as income. Example: a friend sends back 150k for their half of dinner; Son taps “Hoàn tiền”, picks Ăn uống, and Ăn uống drops by 150k.

Gaps to handle:

- Spending from cash, e-wallets or unlinked banks goes through manual or receipt entry (F3).
- `accumulated` can be 0 when the bank does not report a balance; show balances only when present.
- NAPAS static QR payments do not trigger webhooks.

## Categorisation

Each transaction is categorised in this order:

1. Categorisation rules (Quy tắc phân loại) learned from Son’s fixes and confirmations, by counterpart account or memo keyword.
2. A built-in keyword list.
3. Claude Haiku, when nothing above matches.

Each tap on “đổi danh mục” creates or updates a rule, so fixes get rarer and LLM calls cheaper over time.

Starter categories (Danh mục) form a flat list that Son can add to or rename: Ăn uống, Cà phê, Đi chợ/Siêu thị, Di chuyển, Nhà ở & Hoá đơn, Mua sắm, Sức khoẻ, Giáo dục, Giải trí, Gia đình & Hiếu hỉ, Đầu tư/Tiết kiệm, Khác.

## How it is built

One small program on a rented server in Singapore holds everything: it receives messages from SePay and Telegram, keeps records in one database file, and asks Claude to read messages and write answers. Costs stay under VND 200,000 a month. Components and data tables are in appendix A2.

## Non-functional requirements

The bot holds real bank data, so security matters even with one user.

- **Access:** bot replies only to Son’s Telegram user ID, so the Telegram account is the key to the data: /start recommends turning on Telegram two-step verification. SePay endpoint accepts only HMAC-signed requests over HTTPS, ideally from SePay’s IP list.
- **Secrets:** bot token, SePay key and LLM key live in environment variables or a secret store, never in the repository.
- **Data:** VPS disk encrypted; plain SQLite (no SQLCipher); daily backup encrypted with `age` before upload to object storage. Account numbers are masked (`****8888`) in chat messages and LLM prompts.
- **LLM use:** send the minimum needed (amounts, categories, memo text), never full account numbers.
- **Reliability:** webhook endpoint answers within 30 seconds; daily reconciliation catches missed transactions; stale prices are shown with their age, never hidden.
- **Cost:** VND 200,000 a month for VPS plus LLM usage; alert at 80%.
- **Language:** all bot text in Vietnamese; amounts in VND with thousand separators; times in Vietnam time (UTC+7).

## Milestones

Daily use starts at about week 3, as soon as the first build ships. After that, features are pulled from the backlog in the order daily use asks for them.

1. **M1, first build (weeks 1 to 2, feat-001):** backend, database, Telegram bot locked to Son, linked-account config, SePay webhook with HMAC check, de-duplication and test mode, F2 categorising with the fix button, 90-day backfill, daily reconciliation, F5 export and delete, interaction log. Done when a SePay test transaction appears in Telegram, categorised, and the backfill summary has arrived.
2. **Daily use from week 3:** live with it and keep a list of what is missing.
3. **Backlog, ranked by use:** F3 manual and receipt entry, F4 budgets and summaries, F1 coach chat, F6 goals and payday nudge, F7 rates and gold, F8 tax helper, F9 scam check, F10 health score, then voice for F1 and F3. F11, the web page, comes once at least one feature that makes Gợi ý (likely F4) has shipped. The expected order is roughly as listed.
4. **Review (8 weeks after daily use starts):** check the success criteria from the database.

## Path to public launch

Opening to other users changes the data source, the legal duties and the data model. Build the MVP so these are additions, not rewrites.

| Area | MVP (Son only) | Public version |
| --- | --- | --- |
| Bank data | Son’s TPBank, linked by hand at my.sepay.vn, own webhook | SePay Bank Hub: each user links banks through SePay’s hosted page; confirm consumer use and pricing with SePay |
| Users | One Telegram ID | Sign-up, per-user limits (`user_id` already on every table) |
| Privacy | Personal use | PDPL consent per purpose, privacy policy, data-subject requests |
| AI rules | Personal use | AI disclosure, human contact for complaints, advice logs under the AI Law |
| Advice boundary | Education note | Guardrails against naming securities; licensed partner for level 4 |
| Channel | Telegram | Keep Telegram, add Zalo or web in case Telegram is blocked again, as it was May to July 2025 |

To keep that path cheap now: keep `user_id` on every table, keep channel code separate from the core logic, and keep the SePay layer behind one linked-account source interface that Bank Hub can replace.

## Open questions

- [x] Which banks does Son use day to day? TPBank, his only linked account; it syncs money in and out. Other spending goes through F3.
- [x] What monthly budget for hosting and LLM usage? VND 200,000, with an alert at 80%.
- [x] Which LLM provider and where to host? Claude (Haiku for parsing and categorising, Sonnet for chat); a Singapore VPS.
- [x] Which SePay plan, and is its transaction quota enough for personal volume? Free (50 money-in transactions a month; money out is not counted); enough.
- [ ] Which speech-to-text service for voice (P1)? Decide when voice is built.

## Appendix: technical details

### A1. Webhook handling

Webhook handling ([integration guide](https://developer.sepay.vn/en/sepay-webhooks/tich-hop-webhook.md)):

1. SePay POSTs JSON with `id`, `gateway`, `transactionDate`, `accountNumber`, `content`, `description`, `transferType` (`in` or `out`), `transferAmount`, `accumulated` and `referenceCode`.
2. The endpoint checks the HMAC-SHA256 signature, then replies HTTP 200 with `{"success": true}` within 30 seconds. Any other reply triggers retries.
3. It maps `accountNumber` to a linked account (and so to a user), and saves the raw payload with `id` as a unique key, so retried deliveries are ignored. Payloads for unknown accounts are stored but not processed.
4. A background job categorises the transaction, updates budgets and goals, and sends the Telegram message.
5. A daily job calls the SePay transaction API to catch any webhook that never arrived.
6. On first run, the same API backfills the last 90 days, categorised, with one summary message.

### A2. Architecture and data model

One small backend service holds everything: it receives SePay and Telegram webhooks, stores data in one database, and calls the Claude API for chat, parsing and categorising. A single user needs nothing larger.

Components:

1. **Bank → SePay:** SePay reads Son’s linked TPBank account and fires the webhook.
2. **Backend service:** two webhook endpoints (SePay, Telegram), a job queue, and scheduled jobs for summaries, gold and rate refresh, reconciliation and the monthly score. The SePay layer sits behind one linked-account source interface that Bank Hub can later replace.
3. **Database:** SQLite on local disk.
4. **LLM API:** Claude. Haiku handles entry parsing, receipt reading, categorisation fallback and scam check; Sonnet handles coach chat. The coach sees the last 20 messages and gets database queries as tools (spending by category and month, budgets, goals, recent transactions), so numbers come from data. Voice (P1) needs a separate speech-to-text service, chosen when voice is built.
5. **Telegram Bot API:** sends messages and buttons, receives text, photos and (P1) voice.
6. **Price fetchers:** daily jobs pull gold prices from SJC’s official page and PNJ, and online deposit rates from about 10 large banks: Vietcombank, BIDV, VietinBank, Agribank, Techcombank, MB, ACB, VPBank, TPBank, Sacombank.
7. **Hosting:** a small Singapore VPS running Docker with Caddy for HTTPS.

Every table carries a `user_id` from day one.

| Table | Key fields |
| --- | --- |
| users | id, telegram\_id |
| linked\_accounts | id, user\_id, provider (sepay), bank, account\_number, label |
| transactions | id, user\_id, linked\_account\_id, source (sepay, manual, voice, receipt), sepay\_id (unique), direction, amount\_vnd, content, occurred\_at, category, kind (spending, income, salary, refund, internal\_transfer), refund\_category |
| categories | id, user\_id, name\_vi, keywords |
| categorisation\_rules | id, user\_id, match\_type (counterpart\_account, memo\_keyword), match\_value, outcome (category, internal\_transfer, salary), category |
| budgets | user\_id, category, month, limit\_vnd |
| goals | user\_id, name, target\_vnd, due\_date, saved\_vnd |
| prices | type (gold, deposit\_rate), provider, term, buy, sell, fetched\_at |
| profile | user\_id, monthly\_income, payday, dependants, quiet\_hours |
| messages | user\_id, role, text, created\_at (chat history for the coach) |
| suggestions | id, user\_id, source (budget\_alert, payday, health\_score, deposit\_rate), text, month, created\_at |
| web\_sessions | id (hashed token), user\_id, created\_at, expires\_at, revoked\_at; one-time login links stored the same way with a 15-minute expiry |
| interactions | user\_id, kind (message, command, button, web), created\_at |
| raw\_webhooks | payload, received\_at, processed |
