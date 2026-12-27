# Session Handoff

## Current Objective

- Goal: F6.3, payday message, feat-020, ticket #51 (spec #48)
- Current status: built, waiting for the owner's merge; migration 9
- Branch: `feat/020-payday`

## Completed This Session

- [x] F6.1 (#56) merged and live at `de2e705`, schema 8; `/hu` is in the command menu
- [x] feat-025 (#57) merged as `9dfc6de`; not yet checked live
- [x] F6.3 built; two-axis review findings fixed

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | the checks of `./init.sh`, run in parallel | green | 861 tests; mypy strict 69 files |
| Browser | local demo, made-up data | ok | 390 and 320 px, light and dark |

## Next Steps

1. Owner merges; copy the live database (migration 9), then redeploy and check the image tag and schema 9
2. Owner starts the jars on the page Hũ if not done yet; check the balances
3. With the owner's OK, delete the older copy `/data/before-f6-1.db` on the server (real transactions)
4. #52 (F6.4) before the payday of about 24 January 2027: until then an investment after a confirmation is only listed
