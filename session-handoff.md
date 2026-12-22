# Session Handoff

## Current Objective

- Goal: F3 slice 1 live (feat-005, feat-006); deploys stay manual
- Current status: production runs `fd5c62a`; main is ahead by docs only
- Branch: none in progress

## Completed This Session

- [x] Deployed on Coolify (crm-vps), https://money.pitask.io.vn
- [x] feat-003 OpenRouter (#6) and feat-004 Haiku default + bot token out of logs (#7), both deployed and checked live
- [x] Bot token rotated by owner; verified by fingerprint; Telegram webhook re-registered
- [x] SePay timeout investigation: tcpdump shows no packets from SePay while it reports connect timeouts; upstream drop (Webico or route)

- [x] feat-005 implemented test-first; two-axis code review; fixed: expired /xoadulieu confirmation swallowing a message, duplicate note only on the later message, "Đã xoá" line in lists, help reply when the LLM finds no entry, `cafe45k` / `1tr 2`

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 189 tests; mypy strict 31 files (feat-005 branch) |
| Live test webhook | SePay simulate + bot logs | 200, Haiku, Telegram sent | 2026-12-21 14:25 UTC |
| Token in logs | `docker logs … \| grep -c api.telegram.org/bot` | 0 | after `00ab175` |
| Live webhook (M1) | 3 real transfers + bot logs/DB | 200, stored, Telegram sent | 2026-12-22 02:24–02:31 UTC |
| SePay reachability | `tcpdump` on eth0, 3 min ×3 | no SePay packets during timeouts | 2026-12-21 ~14:40–14:48 UTC |

## Blockers / Owner actions

- Webico ticket and SePay support question sent 2026-12-21; deliveries fine on 2026-12-22, keep watching SePay alerts
- feat-005 (#12) and feat-006 (#13) merged and live (`fd5c62a`); deploy by Coolify Redeploy after each merge (auto-deploy does not reach Coolify). Try the sample entries live; Son to say what was typed for the 1.000đ 'siêu thị' entry
- Next feature after F3 slice 1: F4 budgets or F3 slice 2 (receipt photos); grill first

## Next Session Startup

1. Read `CLAUDE.md`, then `progress.md` and `feature_list.json`, then this handoff.
2. Run `git status` and `gh pr list`.
3. Run `./init.sh` before editing.

## Recommended Next Step

- If SePay alerts report failures again: repeat the tcpdump capture (`ssh crm-vps`, filter on SePay IPs). Cloudflare proxy as fallback.
- Code follow-ups: record a real SePay webhook and OpenRouter response as fixtures; reject the SePay "Test send" mock (id 0).
