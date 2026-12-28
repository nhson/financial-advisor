# Session Handoff

## Current Objective

- Goal: Trả từ hũ khác, feat-023, ticket #54
- Current status: built, PR open; not live. Live is F6.2 at `dac40b7`, schema 12; this has migration 13
- Branch: `feat-023-pay-from-jar`

## Next Steps

1. Merge, copy the live database, redeploy and check #54; then #55. Before a release with a migration, copy the live database by hand (ask the owner first)
2. Watch: the first confirmation or savings-book transfer shared between goals. Quỹ khẩn cấp has no proposal yet: the bank account shows no spending in October and November
3. Last, moved there by the owner on 2026-12-28: set up the backups (`docs/backups.md`): key pair, R2 bucket, five settings, redeploy, check the first Sao lưu, one real restore on the Mac. Only then is feat-013 done and #61 closed
4. Keep `/data/before-f6-2.db` on the server until the backups run (`before-f6-4.db` and `before-f6-5.db` are older); ask the owner before deleting any

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
