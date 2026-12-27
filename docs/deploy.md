# Deploying the bot

The bot runs as a **Coolify application** on `crm-vps` (the server that also runs Twenty CRM).
Coolify's Traefik owns ports 80/443 and issues the Let's Encrypt certificate; Coolify builds the
`Dockerfile` from `main`. Public address: `https://money.pitask.io.vn`.

One container runs everything: the web server (`/webhooks/sepay`, `/webhooks/sepay-test`, the
Telegram webhook path, `/healthz`), the job worker, and the hourly reconciliation (the 90-day
backfill on first start). Data lives in SQLite under `/data`.

## One-time setup

1. **DNS:** add an `A` record `money.pitask.io.vn → 103.130.219.206` (the address of `crm-vps`).
2. **Telegram bot:** create it with @BotFather and keep the token. Open the bot in your Telegram
   and press **Start** before the first deploy, or the bot cannot send you the backfill summary.
   Your numeric Telegram ID (`TELEGRAM_OWNER_ID`) comes from @userinfobot.
3. **SePay:** create an API token (API v2) at my.sepay.vn. Webhooks come after the deploy (step 5 below).
4. **Coolify → New Resource → Private repository (GitHub App)** → `nhson/financial-advisor`,
   branch `main`, build pack **Dockerfile**.
   - **Domains:** `https://money.pitask.io.vn`. **Ports exposes:** `8000`.
   - **Health check:** leave Coolify's own health check **disabled**. The image has no `curl`/`wget`,
     so Coolify's HTTP check would always fail; while it is off, Coolify uses the Dockerfile
     `HEALTHCHECK` (Python, hits `/healthz`).
   - **Persistent storage:** a volume mounted at `/data`.
   - **File mount:** `/config/linked_accounts.toml`, content from
     `config/linked_accounts.example.toml` with the real account number.
   - **Environment variables** (type them in Coolify; never commit or paste them in chat):

     | Name | Value |
     |---|---|
     | `TELEGRAM_BOT_TOKEN` | from @BotFather |
     | `TELEGRAM_OWNER_ID` | your numeric Telegram ID |
     | `TELEGRAM_WEBHOOK_SECRET` | a long random string (`openssl rand -hex 32`) |
     | `TELEGRAM_WEBHOOK_PATH` | `/webhooks/telegram-<random>` |
     | `PUBLIC_BASE_URL` | `https://money.pitask.io.vn` |
     | `SEPAY_WEBHOOK_SECRET` | a long random string; the same value goes into SePay's HMAC key |
     | `SEPAY_TEST_WEBHOOK_SECRET` | another random string, for SePay test mode |
     | `SEPAY_API_TOKEN` | from my.sepay.vn |
     | `OPENROUTER_API_KEY` | openrouter.ai → Keys (add credits first) |
     | `OPENROUTER_MODELS` | optional, comma-separated, tried in order; default `anthropic/claude-haiku-5.5`; e.g. `z-ai/glm-5.3:free,anthropic/claude-haiku-5.5` tries a free model first |
     | `OPENROUTER_COACH_MODELS` | optional, same format: the model that answers questions; default `anthropic/claude-sonnet-5.6` (about 530đ a question; `anthropic/claude-haiku-5.5` about 28đ) |
     | `LLM_MONTHLY_LIMIT_VND` | optional: monthly limit for all LLM use, default `100000` |
     | `BACKUP_…` (five) | optional, all or none: nightly Sao lưu, see [backups.md](backups.md) |

     Leave `DATABASE_PATH`, `TEST_DATABASE_PATH`, `LINKED_ACCOUNTS_FILE`, `HOST` and `PORT` to the
     Dockerfile defaults.
5. **Deploy**, then check `https://money.pitask.io.vn/healthz` returns `ok`.
6. **Register the Telegram webhook** (once, and again if the path or secret changes):
   in the Coolify terminal of the app container: `/app/.venv/bin/financial-advisor set-telegram-webhook`
   (the CLI is not on the container's PATH), or over SSH on `crm-vps`:
   `docker exec $(docker ps --filter name=uvtbo9rsz0mzimvkuwhazvly --format '{{.Names}}' | head -1) /app/.venv/bin/financial-advisor set-telegram-webhook`.
7. **SePay webhooks** (my.sepay.vn → Webhooks), authentication **HMAC-SHA256**, event **All**:
   - Test mode first: `https://money.pitask.io.vn/webhooks/sepay-test`, key = `SEPAY_TEST_WEBHOOK_SECRET`.
     Simulate a transaction; Telegram shows it prefixed "🧪 THỬ NGHIỆM".
   - Live: `https://money.pitask.io.vn/webhooks/sepay`, key = `SEPAY_WEBHOOK_SECRET`, linked to the
     TPBank account only. Leave the existing webhook for the other project alone.

## Redeploying

Deploys are **manual**: merge to `main`, then click **Redeploy** in Coolify. The `/data` volume
survives, and migrations run on start against the live database, after a Sao lưu when backups are on.

Auto-deploy does not work (checked 2026-12-22): Coolify's Auto Deploy setting is on, but GitHub's push
events never reach it through the `cmr-harness-app` GitHub App, so a merge (#14) started no build. The
owner chose to keep deploying by hand rather than fix the app's webhook or deploy from CI.

Check what is running: `ssh crm-vps "docker ps --format '{{.Image}} {{.Status}}' | grep uvtbo9"`
(the image tag is the commit SHA).

## Known gaps

- The PRD asks for an encrypted disk: not set up on
  `crm-vps`, which is shared with the CRM.
- Memory on `crm-vps` is tight (about 700 MB free); the bot needs about 100 MB.
