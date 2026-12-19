# PRD: personal AI money coach MVP (Telegram + SePay)

Dec 19, 2026 · @Son Ng

## Overview

Build a personal AI money coach as a Telegram bot, with Son as the only user, fed by his own bank transactions through SePay webhooks. It is a side project that tests the product before any public launch. Background research lives in [AI financial advisor for Vietnam: feature research](https://claude.ai/artifact/K5s95gQX49Hu2MS8THQZaY).

Goals:

- Know where money goes each month without typing most transactions.
- Get timely nudges: overspending alerts, payday savings, gold and deposit-rate checks.
- Learn which features earn daily use before building for other people.

Success criteria after 8 weeks of use:

- At least 90% of bank transactions arrive and are categorised automatically, with at most 10% needing a manual fix.
- Son opens or replies to the bot on at least 5 days a week.
- Monthly AI and hosting cost stays under a budget Son sets (open question).

## Scope

The MVP has 10 features for one user. With a single user, the bot uses Son’s own SePay account and standard webhooks instead of Bank Hub, which is meant for apps linking other people’s accounts.

**In scope:** AI coach chat and voice, SePay auto-tracking, manual/voice/receipt entry, budgets and alerts, scam check, savings goals with payday nudges, deposit rates and gold prices, personal income tax helper, monthly health score, data export and delete.

**Out of scope:** multiple users and sign-up, SePay Bank Hub, consent flows for other people, payments or investing, specific stock or fund picks, portfolio tracking, debt planner, insurance check, family mode, Zalo or web channels, mobile app.

## Functional requirements

Each feature ships when its acceptance criteria pass. P0 features make up the first usable build; P1 features follow in the same MVP.

| ID | Feature | Requirement | Acceptance criteria | Priority |
| --- | --- | --- | --- | --- |
| F1 | AI money coach | Answer money questions in Vietnamese by text or voice note, using Son’s own data | Replies in under 10 seconds; answers about spending quote real totals from the database, never model guesses | P0 |
| F2 | Auto-tracking | Store every SePay transaction and categorise it | A test transfer shows up in the bot within 1 minute, with category and a fix button | P0 |
| F3 | Manual, voice and receipt entry | Parse “cafe 45k”, voice notes and receipt photos into transactions | 9 of 10 sample entries parse with the right amount and category | P0 |
| F4 | Budgets and alerts | Monthly budget per category; alert at 80% and 100%; daily or weekly summary | Alert fires on the transaction that crosses the threshold; summary arrives at the set time | P0 |
| F5 | Data export and delete | /export sends a CSV; /xoadulieu wipes all data after a confirm step | CSV opens in Excel; database is empty after delete | P0 |
| F6 | Savings goals and payday nudge | Goals with target and date; when a salary credit arrives, suggest an amount to set aside | Nudge arrives within 5 minutes of the salary credit; progress updates when Son confirms | P1 |
| F7 | Deposit rates and gold | /laisuat shows the best rates by term; /vang shows gold buy-sell prices; optional daily gold alert | Data is at most 24 hours old and shows its source and time | P1 |
| F8 | Tax helper | /thue estimates monthly and yearly personal income tax with 2026 deductions (VND 15.5 million personal, 6.2 million per dependant) and 5 brackets | Matches a hand calculation for 3 test salaries | P1 |
| F9 | Scam check | Forward a message, link or account number for a risk verdict | Flags police-impersonation, prize and high-return investment patterns in a test set | P1 |
| F10 | Monthly health score | Score from savings rate, emergency fund months, budget adherence; 3 next steps | Sent on the 1st of each month with the inputs shown | P1 |

## Telegram bot

The bot answers only Son’s Telegram user ID and ignores every other chat. Free text and voice go to the coach; commands are shortcuts.

| Command | What it does |
| --- | --- |
| /start | Welcome, AI disclosure, set monthly income and payday |
| /chi | Spending this month by category |
| /ngansach | View or set budgets |
| /muctieu | View or add savings goals |
| /laisuat | Best deposit rates by term |
| /vang | Gold buy-sell prices |
| /thue | Personal income tax estimate |
| /diem | Latest health score |
| /export | CSV of all transactions |
| /xoadulieu | Delete all data (asks to confirm) |

Message rules:

- Every new bank transaction gets a short message with amount, category and inline buttons to change category or mark as transfer between own accounts.
- Alerts and summaries respect quiet hours, 22:00 to 07:00 Vietnam time, except scam warnings.
- AI answers end with a short note when they touch investing: education only, not investment advice.

## Transaction ingestion via SePay webhooks

Son links his own bank accounts at my.sepay.vn and points one SePay webhook at the bot’s backend. Spending tracking works fully only at banks that sync money out.

Bank support for personal accounts ([SePay docs](https://developer.sepay.vn/en/sepay-webhooks/tai-khoan-ngan-hang.md)):

| Bank | Money in | Money out |
| --- | --- | --- |
| ACB, MBBank, TPBank | Yes | Yes |
| Sacombank, VietinBank | Yes | Yes |
| VPBank (NEO), BIDV, KienlongBank, MSB, OCB | Yes | No |
| Vietcombank, Techcombank | No personal support | No |

Webhook handling ([integration guide](https://developer.sepay.vn/en/sepay-webhooks/tich-hop-webhook.md)):

1. SePay POSTs JSON with `id`, `gateway`, `transactionDate`, `accountNumber`, `content`, `description`, `transferType` (`in` or `out`), `transferAmount`, `accumulated` and `referenceCode`.
2. The endpoint checks the HMAC-SHA256 signature or API key, then replies HTTP 200 with `{"success": true}` within 30 seconds. Any other reply triggers retries.
3. It saves the raw payload with `id` as a unique key, so retried deliveries are ignored.
4. A background job categorises the transaction, updates budgets and goals, and sends the Telegram message.
5. A daily job calls the SePay transaction API to catch any webhook that never arrived.

Gaps to handle:

- Spending from a money-in-only bank, cash or e-wallets goes through manual, voice or receipt entry (F3).
- Transfers between Son’s own accounts appear as one out and one in; match them by amount and time and exclude them from spending.
- `accumulated` can be 0 when the bank does not report a balance; show balances only when present.
- NAPAS static QR payments do not trigger webhooks.

## Architecture and data model

One small backend service holds everything: it receives SePay and Telegram webhooks, stores data in one database, and calls an LLM API for chat, parsing and categorising. A single user needs nothing larger.

Components:

1. **Bank → SePay:** SePay reads Son’s linked accounts and fires the webhook.
2. **Backend service:** two webhook endpoints (SePay, Telegram), a job queue, and scheduled jobs for summaries, gold and rate refresh, reconciliation and the monthly score.
3. **Database:** SQLite or Postgres; SQLite is enough for one user.
4. **LLM API:** chat answers, Vietnamese entry parsing, receipt reading, categorisation and scam check. The model gets query results from the database as tools, so numbers come from data.
5. **Telegram Bot API:** sends messages and buttons, receives text, voice and photos.
6. **Price fetchers:** daily jobs pull deposit rates and gold prices from public bank and gold-dealer pages.

| Table | Key fields |
| --- | --- |
| transactions | id, source (sepay, manual, voice, receipt), sepay\_id (unique), bank, account, direction, amount\_vnd, content, occurred\_at, category, is\_internal\_transfer |
| categories | id, name\_vi, parent, keywords |
| budgets | category, month, limit\_vnd |
| goals | name, target\_vnd, due\_date, saved\_vnd |
| prices | type (gold, deposit\_rate), provider, term, buy, sell, fetched\_at |
| profile | monthly\_income, payday, dependants, quiet\_hours |
| messages | role, text, created\_at (chat history for the coach) |
| raw\_webhooks | payload, received\_at, processed |

## Non-functional requirements

The bot holds real bank data, so security matters even with one user.

- **Access:** bot replies only to Son’s Telegram user ID; SePay endpoint accepts only signed requests over HTTPS, ideally from SePay’s IP list.
- **Secrets:** bot token, SePay key and LLM key live in environment variables or a secret store, never in the repository.
- **Data:** database encrypted at rest and backed up daily; account numbers masked in chat messages and LLM prompts.
- **LLM use:** send the minimum needed (amounts, categories, memo text), never full account numbers.
- **Reliability:** webhook endpoint answers within 30 seconds; daily reconciliation catches missed transactions.
- **Cost:** one small server plus LLM usage; set a monthly cap and alert at 80%.
- **Language:** all bot text in Vietnamese; amounts in VND with thousand separators; times in Vietnam time (UTC+7).

## Milestones

Four milestones of about two weeks each, part-time, take the MVP from empty repo to 8 weeks of daily use.

1. **M1, plumbing (weeks 1 to 2):** backend, database, Telegram bot locked to Son, SePay webhook with signature check, de-duplication and test mode. Done when a SePay test transaction appears in Telegram.
2. **M2, tracking (weeks 3 to 4):** F2 categorising, F3 manual/voice/receipt entry, F4 budgets and summaries, F5 export and delete. Done when a real week of spending is tracked.
3. **M3, coach (weeks 5 to 6):** F1 chat with database tools, F6 goals and payday nudge, F7 rates and gold.
4. **M4, extras (weeks 7 to 8):** F8 tax helper, F9 scam check, F10 health score, daily reconciliation.
5. **Use and review (weeks 9 to 16):** live with it for 8 weeks and check the success criteria.

## Path to public launch

Opening to other users changes the data source, the legal duties and the data model. Build the MVP so these are additions, not rewrites.

| Area | MVP (Son only) | Public version |
| --- | --- | --- |
| Bank data | Son’s own SePay account and webhook | SePay Bank Hub: each user links banks through SePay’s hosted page; confirm consumer use and pricing with SePay |
| Users | One Telegram ID | Sign-up, a user\_id on every table, per-user limits |
| Privacy | Personal use | PDPL consent per purpose, privacy policy, data-subject requests |
| AI rules | Personal use | AI disclosure, human contact for complaints, advice logs under the AI Law |
| Advice boundary | Education note | Guardrails against naming securities; licensed partner for level 4 |
| Channel | Telegram | Keep Telegram, add Zalo or web in case Telegram is blocked again, as it was May to July 2025 |

To keep that path cheap now: add a user\_id column from day one, keep channel code separate from the core logic, and keep the SePay layer behind one interface that Bank Hub can replace.

## Open questions

- [ ] Which banks does Son use day to day? Spending sync needs ACB, MBBank, TPBank, Sacombank or VietinBank.
- [ ] What monthly budget for hosting and LLM usage?
- [ ] Which LLM provider and where to host (Vietnam or Singapore)?
- [ ] Which SePay plan, and is its transaction quota enough for personal volume?
