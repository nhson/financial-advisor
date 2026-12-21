# Session Handoff

## Current Objective

- Goal: feat-003 LLM calls through OpenRouter (ADR 0002), and finish the live deploy of feat-001
- Current status: OpenRouter adapter built and tested on `feat/003-openrouter`, PR open; bot deployed on Coolify (`/healthz` ok), Telegram and SePay webhooks not yet confirmed
- Branch: `feat/003-openrouter`

## Completed This Session

- [x] Guided the Coolify deploy; app live at https://money.pitask.io.vn (2026-12-21)
- [x] Found: Coolify's dashboard health check would fail (no curl in image); `docs/deploy.md` fixed
- [x] Switched the categoriser from the Anthropic SDK to OpenRouter (httpx): free model first, Claude Haiku fallback; 46 contract tests; LLM cost kept fractional

## Verification Evidence

| Check | Command | Result | Notes |
|---|---|---|---|
| Full gate | `./init.sh` | green | 98 tests; mypy strict 27 files |
| Health | `curl https://money.pitask.io.vn/healthz` | ok | 2026-12-21 |

## Blockers / Owner actions

- Merge the feat-003 PR; in Coolify replace `ANTHROPIC_API_KEY` with `OPENROUTER_API_KEY` (credits added), redeploy
- Deploy step 6 (`set-telegram-webhook`) and step 7 (SePay test mode, then live) in `docs/deploy.md`

## Next Session Startup

1. Read `CLAUDE.md`, then `progress.md` and `feature_list.json`, then this handoff.
2. Run `git status` and `gh pr list`.
3. Run `./init.sh` before editing.

## Recommended Next Step

- After the first live categorisation: record a real OpenRouter response and a real SePay webhook as fixtures; make the SePay webhook reject the "Test send" mock (id 0); mark feat-001 and feat-003 verified live. Check `llm_usage.model` for how often Haiku had to step in, and spot-check the free model's categories.
