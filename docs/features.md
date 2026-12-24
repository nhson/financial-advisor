# Feature list and status

What the product does, grouped by area, with where each item stands today. Evidence per item is in
`feature_list.json` and the linked PRs. Specs live in GitHub issues.

**Status key:** ✅ done and verified · 🟡 done with a caveat · ⏸ deferred by decision · ⛔ not built

## Core

| ID | Feature | Status | Spec / PR |
|---|---|---|---|
| F2 + F5 | Auto-tracking, export/delete, plumbing (first build) | ✅ verified live 2026-12-22 (M1): real transfers reach Telegram categorised; backfill done | feat-001, #2 |
| — | LLM calls through OpenRouter (ADR 0002), Claude Haiku default | ✅ verified live 2026-12-21 | feat-003, feat-004 |
| F1 | AI money coach | 🟡 grilled 2026-12-24 (`docs/system-design.md` 5.4, ADR 0004); spec and four tickets ready; F1.1 (question or Nhập tay) live `e1bb728`; F1.2 (answers about Chi tiêu, limits) live `ec161ea`; F1.3 (every lookup, follow-ups) live `0436f96`; F1.4 (style, Sonnet picked in a blind comparison) built, not merged | feat-014 to feat-017, #38 |
| F3 | Manual and receipt entry | 🟡 slice 1 (typed entries, +/- signs) live; photos later | feat-005, feat-006, #10 |
| F4 | Budgets and alerts | 🟡 slice 1 (budgets, alerts, /chi) live at `78c8366`; slice 2 (daily/weekly Tóm tắt, /tomtat) live at `4775d0c` | feat-007, #16; feat-008, #19 |
| F6 | Savings goals and payday nudge | ⛔ | |
| F7 | Deposit rates and gold | ⛔ | |
| F8 | Tax helper | ⛔ | |
| F9 | Scam check | ⛔ | |
| F10 | Monthly health score | ⛔ | |
| F11 | Web app beside Telegram (ADR 0003) | 🟡 S1 (look only: /web login, Tổng quan, Giao dịch, Gợi ý, Cài đặt) live `577905f`; S2 manage transactions (page per transaction, Đổi danh mục, kind, Lương question, Xoá, + Thêm Nhập tay) live `e6ae499`; S3 settings (Ngân sách, Tóm tắt, CSV, delete) live `fee794b`; S4 categories (add, rename, icon, hide, show) live `9467d6b` | feat-002, #22; feat-009, #25; feat-010, #29; feat-012, #33 |
| — | Nightly encrypted backups | ⏸ nice to have (owner, 2026-12-24); until then, copy the live database by hand before a release with a migration | feat-013 |
