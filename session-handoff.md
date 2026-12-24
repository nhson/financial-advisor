# Session Handoff

## Current Objective

- Goal: F1.4, coach style and model, feat-017, ticket #42 (spec #38)
- Current status: built, Sonnet 5.6 picked in a blind comparison; F1.3 (#41) live `0436f96` 2026-12-24, schema 7
- Branch: `feat/017-coach-model`

## Completed This Session

- [x] feat-010 (F11 S3) and feat-011 (huge amounts) merged and live
- [x] F1.1 (#43) merged, live and tried with real messages; database copies on the server deleted
- [x] F1.2 (#44) merged, live and tried with real questions
- [x] F1.3 (#45) merged, live and tried with real questions
- [x] F1.4 built (#42): comparison run and rated
- [x] F11 S4 grilled, specced (#33) and built; two-axis review findings fixed

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 748 tests; mypy strict 62 files |
| Browser | local demo, fake data | ok | 390 and 320 px, light and dark |
| Live (feat-012) | SSH crm-vps | `9467d6b`, healthy, schema 6 | 12 categories and 19 transactions match the copy |

## Next Steps

1. Owner merges the #42 PR and redeploys (no migration); check the image tag, then send "đặt ngân sách cà phê 300k giúp mình": nothing may be saved
2. Watch the coach's cost for a week: about 530đ a question, limit 100.000đ a month
3. Nightly backups are a nice to have (feat-013), not scheduled
