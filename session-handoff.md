# Session Handoff

## Current Objective

- Goal: nightly encrypted backups, feat-013, spec #61
- Current status: built, waiting for the owner's merge; no migration
- Branch: `feat/013-backups`

## Next Steps

1. Owner merges and redeploys; the bot runs as before, Cài đặt says "Sao lưu: chưa bật"
2. Owner sets up the key pair, the R2 bucket and the five settings (`docs/backups.md`), then redeploys
3. Check the first Sao lưu in Cài đặt; the owner does one real restore on the Mac. Only then is feat-013 done
4. Then ask the owner before deleting `/data/before-f6-4.db` on the server
5. Then #53 (Mục tiêu), #50, #54, #55

## Open

- Never tested against real R2: only documented formats and Amazon's published signature examples
- No live investment question has been sent yet; check the first one
