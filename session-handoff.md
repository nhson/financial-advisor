# Session Handoff

## Current Objective

- Goal: set up the backups, feat-013, #61: the last item in the queue
- Current status: F6.7 (#55) is live at `5e2356e`, schema 13, on the new server the owner moved to on 2026-12-28; all of F6 is live. The backup code is live, its settings are not there yet
- Branch: none

## Next Steps

1. Ask the owner whether to close spec #48. Before a release with a migration, copy the live database by hand (ask the owner first)
2. Watch: the first confirmation or savings-book transfer shared between goals. Quỹ khẩn cấp has no proposal yet: the bank account shows no spending in October and November
3. Set up the backups (`docs/backups.md`): key pair, R2 bucket, five settings, redeploy, check the first Sao lưu, one real restore on the Mac. Only then is feat-013 done and #61 closed
4. Keep `/data/before-f6-6.db` on the server until the backups run (`before-f6-2.db`, `before-f6-4.db` and `before-f6-5.db` are older); ask the owner before deleting any

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
