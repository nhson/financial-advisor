# Session Handoff

## Current Objective

- Goal: F6.5 Mục tiêu and `/muctieu`, feat-022, ticket #53
- Current status: built, waiting for the merge; migration 11 (schema 10 to 11)
- Branch: `feat/022-muc-tieu`

## Next Steps

1. After the merge: copy the live database (ask the owner first), then the owner redeploys `main` (#62 and #53 together); check the image tag, data and logs. The bot runs as before, Cài đặt says "Sao lưu: chưa bật"
2. Then #50, #54, #55. Before a release with a migration, copy the live database by hand (ask the owner first)
3. Last, moved there by the owner on 2026-12-28: set up the backups (`docs/backups.md`): key pair, R2 bucket, five settings, redeploy, check the first Sao lưu, one real restore on the Mac. Only then is feat-013 done and #61 closed
4. Keep `/data/before-f6-4.db` on the server until the backups run; ask the owner before deleting it

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
