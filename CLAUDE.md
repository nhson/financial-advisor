# CLAUDE.md

"financial-advisor": A personal AI money coach on Telegram for one user (Son), fed by his own bank transactions through SePay webhooks, to test the product before any public launch.
Stack: Python 3.13 + uv; backend service for Telegram and SePay webhooks; SQLite; LLMs via OpenRouter (Claude by default, ADR 0002). **Current phase: Phase 1.**
Product spec: `PRD personal AI money coach MVP (Telegram + SePay).md` (features F1–F10, milestones M1–M4).
Status: `progress.md`, `feature_list.json`, `docs/features.md`. System design: `docs/system-design.md`.

## Startup Workflow (every session)

1. `pwd` must be this repo (`financial-advisor`).
2. Read this file, then `progress.md` and `feature_list.json` (current state), then `session-handoff.md`.
3. Read `CONTEXT.md` (glossary) before touching domain code or UI copy; `docs/adr/` for decisions.
4. `git status`, `git log --oneline -5`, `gh pr list` to see what is in flight.
5. Run `./init.sh` (lint, format, typecheck, tests). Fix a red baseline before adding scope.

## Commands

| Need | Command |
|---|---|
| Full gate (run before claiming done) | `./init.sh` |
| Install | `uv sync --locked` |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format --check .` |
| Typecheck | `uv run mypy src tests` |
| Tests | `uv run pytest -q` |

## Agent skills

### Issue tracker

GitHub Issues via the `gh` CLI on the private repo `nhson/financial-advisor` (CI runs on every PR). See `docs/agents/issue-tracker.md`.

### Triage labels

The five default roles (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `CONTEXT.md` + `docs/adr/` at the repo root. See `docs/agents/domain.md`.

## Feature workflow (idea → grill → spec → implement → docs)

New work follows this loop; the harness files carry state between steps and sessions. Full playbook with
example prompts: `docs/workflow.md`.

1. **Start**: run `./init.sh`, read `progress.md` / `feature_list.json`. Baseline must be green.
2. **Grill**: for any new idea, interview the owner first (`/grill-with-docs`).
   One question at a time, recommended answer included, explore the code instead of asking when the code can answer.
   Update `CONTEXT.md` and `docs/adr/` inline as terms and decisions are settled. Do not write code in this step.
3. **Spec**: the owner runs `/to-spec` to publish the PRD as a GitHub issue labelled `ready-for-agent`. Then add a
   feature to `feature_list.json` (next `feat-NNN`, `status: not-started`, issue number in the description).
   If the spec is large, `/to-tickets` splits it into vertical slices, one feature entry per slice.
4. **Implement**: on a branch, `/implement` the spec: `/tdd` at the seams the spec names (domain core first), typecheck often,
   full `./init.sh` once at the end, then `/code-review`. Set the feature `in-progress` while working.
5. **Docs**: update `docs/features.md`, `CONTEXT.md`/ADRs if language or decisions changed, `feature_list.json`
   (`done` + evidence), `progress.md`, `session-handoff.md`.
6. **Ship**: open a PR that links the spec issue (`Closes #N`). Merge only when the owner says so. At the end of a phase,
   add `docs/phase-N.md` and tag/release `phase-N`.

Rules: the owner types `/to-spec`, `/to-tickets` and `/implement` (they are user-invoked); the agent proposes the next step
and, when asked for a new idea, starts at step 2 rather than coding. Small tweaks (copy, a bug fix, a style change) may skip steps 2 to 3
but still get a `feature_list.json` entry and the checks in the definition of done.

## Test seams

Agreed during `/to-spec` for feat-001. `/tdd` works at these seams; add a new one only when a spec names it.

1. **Primary: the app with fake ports.** Drive the app only through its inbound edges (a SePay webhook request with raw body and
   signature headers, a Telegram update, a scheduler tick) with a real SQLite file in a temp dir and fakes for the outbound ports
   (Messenger records sends and edits; TransactionSource API serves canned pages; LLM classifier returns fixed answers and records
   its inputs). Assert only what Son could observe: messages and buttons sent, the /export CSV, state after /xoadulieu, what reached the LLM.
2. **SePay adapter contract.** Recorded real-format webhook payloads and v2 API responses as fixtures: signature verify (good, bad,
   stale timestamp) and payload → transaction. This is what catches a wrong fake in seam 1.
3. **OpenRouter adapter contract** (feat-003). Fake HTTP transport with documented-format responses: the request we send
   (privacy routing, JSON schema, masked memo) and how each response maps (category, None, or retry later).

Pure domain helpers (money formatting, budget month) are covered through seam 1; a small table test is fine when it is clearer.

## Architecture rules

- Every Gợi ý (suggestion) is created through one domain function that saves it, then sends it; never send a suggestion straight to Telegram. Enforced by a test that checks each suggestion message has a saved row. Why: the web page (F11) shows saved Gợi ý only. See `docs/adr/0001-trang-web-chi-doc-ben-canh-telegram.md`.
- The coach (F1) only reads, and never does arithmetic: the app computes every amount and checks each one in an answer before sending. A coach answer is a reply, not a Gợi ý, so it does not go through that function. To be enforced by tests at the primary seam when F1 is built. See `docs/adr/0004-so-lieu-trong-cau-tra-loi-cua-coach.md`.
- (add a rule each time grilling settles one; say where it is enforced, e.g. lint)
- Use the glossary terms from `CONTEXT.md` in code and copy. UI copy is Vietnamese.

## Working rules

- One feature at a time, taken from `feature_list.json`; keep changes in scope.
- Work on a branch; open a PR; **merge only when the owner says so** (squash). Never push to `main`.
  CI = lint, format, typecheck, tests.
- Ask before: deploying by CLI, running migrations or seeds against production, deleting resources,
  changing hosting/database/GitHub settings.
- Never print or commit secrets (`.env*`, tokens).

## Gotchas

<!-- Add one line each time something bites twice: a flaky test, a port clash, a tool quirk. -->
- SePay has no counterpart-account field (webhook or v2 API): categorisation rules can only match the memo.
- SePay `accumulated` = 0 means the bank sent no balance; never show it as 0đ.
- Deploys are manual: after a merge the owner clicks Redeploy in Coolify (auto-deploy does not reach it; `docs/deploy.md`). Migrations run on that start: flag one in the PR body, and after the owner redeploys, check the live image tag (commit SHA) over SSH.
- SePay's v2 API lists every bank account in the SePay company, other projects' too: ignore unknown accounts there; only an unknown account arriving by webhook is worth an alert.

## Definition of done

- [ ] Behaviour implemented; logic changes covered by tests at the primary seam
- [ ] `./init.sh` (or the relevant subset) actually ran green; failures reported, not hidden
- [ ] `feature_list.json` status + evidence and `progress.md` updated; `docs/features.md` if scope changed
- [ ] Committed on a branch and a PR opened (not merged unless asked)

## End of session

Update `progress.md`, `feature_list.json` and `session-handoff.md`; list open PRs and blockers; leave the tree clean.
