# Feature list and status

What the product does, grouped by area, with where each item stands today. Evidence per item is in
`feature_list.json` and the linked PRs. Specs live in GitHub issues.

**Status key:** ✅ done and verified · 🟡 done with a caveat · ⏸ deferred by decision · ⛔ not built

## Core

| ID | Feature | Status | Spec / PR |
|---|---|---|---|
| F2 + F5 | Auto-tracking, export/delete, plumbing (first build) | 🟡 built and tested; deployed; test-mode webhook verified live; SePay webhooks mostly time out before reaching the server (upstream, see progress.md), hourly reconciliation covers it | feat-001, #2 |
| — | LLM calls through OpenRouter (ADR 0002), Claude Haiku default | ✅ verified live 2026-12-21 | feat-003, feat-004 |
| F1 | AI money coach | ⛔ | |
| F3 | Manual and receipt entry | ⛔ | |
| F4 | Budgets and alerts | ⛔ | |
| F6 | Savings goals and payday nudge | ⛔ | |
| F7 | Deposit rates and gold | ⛔ | |
| F8 | Tax helper | ⛔ | |
| F9 | Scam check | ⛔ | |
| F10 | Monthly health score | ⛔ | |
| F11 | Web page: Gợi ý + monthly spending (read-only) | ⛔ | feat-002, ADR 0001 |
