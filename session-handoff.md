# Session Handoff

## Current Objective

- Goal: the coach answers about Hũ and Mục tiêu, feat-024, ticket #55
- Current status: built, PR open; not live, no migration. F6.6 (#54) is live at `b62f023`, schema 13, on the new server the owner moved to on 2026-12-28
- Branch: `feat-024-coach-jars`

## Next Steps

1. #55. Before a release with a migration, copy the live database by hand (ask the owner first)
2. Watch: the first confirmation or savings-book transfer shared between goals. Quỹ khẩn cấp has no proposal yet: the bank account shows no spending in October and November
3. Last, moved there by the owner on 2026-12-28: set up the backups (`docs/backups.md`): key pair, R2 bucket, five settings, redeploy, check the first Sao lưu, one real restore on the Mac. Only then is feat-013 done and #61 closed
4. Keep `/data/before-f6-6.db` on the server until the backups run (`before-f6-2.db`, `before-f6-4.db` and `before-f6-5.db` are older); ask the owner before deleting any

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
