# Session Handoff

## Current Objective

- Goal: F6.1, jars with balances, feat-018, ticket #49 (spec #48)
- Current status: built and reviewed, waiting for the owner's merge; migration 8
- Branch: `feat/018-jars`

## Completed This Session

- [x] F1.4 (#46) merged and live; the F1 coach is finished
- [x] F6 grilled (#47, ADR 0005), specced (#48), split into #49 to #55
- [x] F6.1 built; two-axis review findings fixed

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | the checks of `./init.sh`, run in parallel | green | 801 tests; mypy strict 66 files |
| Browser | local demo, made-up data | ok | 390 and 320 px, light and dark |

## Next Steps

1. Owner merges; copy the live database (migration 8), then redeploy and check the image tag and schema 8; run `set-telegram-webhook` (docs/deploy.md) so `/hu` joins the "/" menu
2. Owner marks the income of 24 December as Lương on the web and starts the jars on the page Hũ
3. #51 then #52 before the payday of about 24 January 2027
