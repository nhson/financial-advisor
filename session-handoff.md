# Session Handoff

## Current Objective

- Goal: F6, six jars (Hũ), savings goals and payday message
- Current status: grilled 2026-12-25 (`docs/system-design.md` 5.9, ADR 0005); no spec, no code
- Branch: `docs/f6-hu-grilled` (docs only)

## Completed This Session

- [x] F1.4 (#46) merged and live; the F1 coach is finished and spec #38 closed
- [x] F6 grilled; terms Hũ, Hũ tiết kiệm, Chưa chuyển and Mục tiêu in `CONTEXT.md`

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate (F1.4) | `./init.sh` | green | 763 tests; mypy strict 62 files |
| Live (feat-017) | SSH crm-vps | `40a1965`, healthy, schema 7 | 2026-12-25, no errors in the log |

## Next Steps

1. Owner merges the F6 docs PR, then runs `/to-spec`; settle the four points at the end of 5.9 there
2. Owner marks the income of 24 December as Lương on the web (no Lương is recorded yet)
3. Watch the coach's cost: first live question 670đ, limit 100.000đ a month
4. Nightly backups are a nice to have (feat-013), not scheduled
