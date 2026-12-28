# Session Handoff

## Current Objective

- Goal: F6.2 percentages, category jars and moving money, feat-019, ticket #50
- Current status: built, PR open, migration 12 (copy the live database before the redeploy, ask the owner first); Mục tiêu (#53) and the backup code (#62) are live at `cb80b68`, schema 11
- Branch: `feat/019-jar-changes`

## Next Steps

1. Merge and check #50, then #54, #55. Before a release with a migration, copy the live database by hand (ask the owner first)
2. Watch: the first confirmation or savings-book transfer shared between goals. Quỹ khẩn cấp has no proposal yet: the bank account shows no spending in October and November
3. Last, moved there by the owner on 2026-12-28: set up the backups (`docs/backups.md`): key pair, R2 bucket, five settings, redeploy, check the first Sao lưu, one real restore on the Mac. Only then is feat-013 done and #61 closed
4. Keep `/data/before-f6-5.db` on the server until the backups run (`before-f6-4.db` is older); ask the owner before deleting either

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
