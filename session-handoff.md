# Session Handoff

## Current Objective

- Goal: F1.3, every coach lookup and follow-up questions, feat-016, ticket #41 (spec #38)
- Current status: built and reviewed, PR open; F1.2 (#40) live `ec161ea` 2026-12-24, schema 7
- Branch: `feat/016-coach-lookups`

## Completed This Session

- [x] feat-010 (F11 S3) and feat-011 (huge amounts) merged and live
- [x] F1.1 (#43) merged, live and tried with real messages; database copies on the server deleted
- [x] F1.2 (#44) merged, live and tried with real questions
- [x] F1.3 built (#41); two-axis review findings fixed
- [x] F11 S4 grilled, specced (#33) and built; two-axis review findings fixed

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 730 tests; mypy strict 60 files |
| Browser | local demo, fake data | ok | 390 and 320 px, light and dark |
| Live (feat-012) | SSH crm-vps | `9467d6b`, healthy, schema 6 | 12 categories and 19 transactions match the copy |

## Next Steps

1. Owner merges the #41 PR and redeploys (no migration); check the image tag, then ask one question of each kind: the larger request has not met the real model yet
2. #42 (Haiku or Sonnet; costs about 10.000đ, ask first)
3. Nightly backups are a nice to have (feat-013), not scheduled
