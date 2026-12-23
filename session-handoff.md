# Session Handoff

## Current Objective

- Goal: F11 S2, manage transactions on the web (feat-009, spec #25, ADR 0003 update)
- Current status: built and reviewed on `feat/009-web-manage-tx`, PR open; production runs `577905f` (F11 S1, schema 5)
- Branch: `feat/009-web-manage-tx`

## Completed This Session

- [x] F11 S1 live and confirmed; F11 S2 grilled (docs PR #26 merged), spec #25
- [x] feat-009 implemented: `TxChange`/`change_transaction`, `delete_manual_entry`, `add_manual_entry` on `App` (Telegram buttons now call them too); silent Telegram redraw that never fails the action; deleting a Nhập tay also redraws bank messages whose duplicate note pointed at it; read model `detail()` and `needs_review()`; routes `/tx/{id}`, `/tx/{id}/xoa`, `/tx/new`; templates sub/detail/delete/new/notfound
- [x] Pages checked in a browser at 390 px, light and dark
- [x] Two-axis code review; fixed: one duplicate check for Telegram and web, one TxChange table, one Nhập tay insert path, only the Telegram call guarded (warning log), parity tests for every action, bank Xoá page redirects to the transaction, stricter back check

## Decisions to confirm with the owner

- The Nhập tay form's Danh mục field also serves Hoàn tiền for money in (one field, hint text), instead of a second category field
- Cần xem lại shows as a chip in the Giao dịch kind filters too (`kind=review`)
- The web duplicate note shows on both pages of a pair (as grilled in Q8); Telegram keeps it on whichever message came second
- On a row waiting for the Lương answer, the "Lương?" tag replaces the Ngân hàng/Nhập tay tag (no room on a phone)

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 422 tests; mypy strict 48 files |
| Live (S1) | SSH crm-vps | `577905f`, schema 5 | 2026-12-23 |

## Next Steps

1. Owner reviews and merges the feat-009 PR (squash)
2. Owner redeploys in Coolify (no migration); check the live image tag over SSH
3. Try on the phone: fix a transaction in Khác, answer a Lương question, add and delete a Nhập tay
4. Check the first 21:00 Tóm tắt; grill F11 S3 (settings)
