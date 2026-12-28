# 💸 financial-advisor

**My bank account now texts me. I asked for this.**

I buy a coffee, and about a minute later Telegram goes *"−45.000đ · Cà phê"*. No spreadsheet. No "I'll log it tonight" (I will not log it tonight). Just a bot that watches the money, sorts it, and answers when I ask where it all went.

Built for exactly one user: me. Vibe coded with [Claude Code](https://claude.com/claude-code), then tested like it handles real money, because it does.

<p>
  <img src="docs/images/overview.png" width="260" alt="The overview page: spending this month, money in and out">
  <img src="docs/images/jars.png" width="260" alt="The six jars and what is left in each">
</p>

<sub>Demo data. My real numbers are between me and my coffee shop.</sub>

## What it does

- 🏦 **Tracks by itself.** Bank → [SePay](https://sepay.vn) webhook → Telegram, already categorised. Wrong guess? Tap a button, and it remembers.
- ⌨️ **Takes cash too.** Type `cafe 45k` or `cơm trưa 50k`. Done.
- 🤖 **Answers questions.** "Tháng này ăn uống hết bao nhiêu?" gets a real answer from real data. So does "hũ Hưởng thụ còn bao nhiêu?"
- 🚨 **Nags about budgets** at 80% and 100%. Once each. It has manners.
- 🫙 **Splits income into six jars** (hũ), the classic 6-jar method, with a message on payday saying what to put where.
- 🎯 **Fills savings goals** and tells you straight when one is going to be late. Bought the laptop? Pay for it from its goal.
- 📱 **Has a web app** with zero JavaScript. Log in with a one-time link from the bot.
- 🧨 **Forgets on command.** `/export` gives you a CSV, `/xoadulieu` wipes your data from the bot.

The bot speaks Vietnamese. So do the glossary and the decision records.

## The one rule: the AI doesn't do math

LLMs are great at chatting and shaky at adding. So the app computes every amount, the model only writes the sentence, and each number is checked against the data before it's sent. If a number doesn't match, it gets one retry, then you get the plain figures with no AI.

It can't move money either. It reads, it talks, it never touches your bank.

## The stack

Boring on purpose:

- Python 3.13, [uv](https://docs.astral.sh/uv/), Starlette, Jinja2
- SQLite. One file. One user. It's fine.
- Claude through [OpenRouter](https://openrouter.ai): Haiku sorts transactions (about 2đ each), Sonnet answers questions (about 530đ each)
- One Docker container for everything

Long account numbers are masked before anything reaches a model, and requests go only to providers that don't collect data.

## Run it yourself

Just want to poke around? No accounts or keys needed:

```bash
git clone https://github.com/nhson/financial-advisor.git
cd financial-advisor
./init.sh   # install, lint, format check, types, 1,000+ tests
```

Want the real thing? You'll need a Telegram bot, a SePay account with a linked Vietnamese bank, an OpenRouter key, and a public HTTPS address for the webhooks.

```bash
cp .env.example .env                                                  # fill it in
cp config/linked_accounts.example.toml config/linked_accounts.toml    # your bank account
uv run --env-file .env financial-advisor                              # start it
uv run --env-file .env financial-advisor set-telegram-webhook         # say hi to Telegram
```

Never commit either of those files (git already ignores them). The full server walkthrough is in [docs/deploy.md](docs/deploy.md).

## How it gets built

Vibes, but with paperwork:

1. **Grill.** The agent interviews me until the idea stops being vague.
2. **Spec.** It becomes a GitHub issue, then small tickets.
3. **Build.** Tests first.
4. **Review.** Two agents pick it apart: one checks the standards, one checks the spec.
5. **Ship.** I say merge. The agent never merges on its own.

It's all in the repo if you want to steal the setup: [CLAUDE.md](CLAUDE.md), [the workflow](docs/workflow.md), [the system design](docs/system-design.md), [the decisions](docs/adr/) and [what's done so far](docs/features.md).

## Still cooking

- Receipt photos, deposit rates and gold prices, a tax helper, scam checks

## Fine print

[MIT](LICENSE): take it, break it, make it yours.

This is a personal project, not financial advice. It's built for one person and one bank account, so expect sharp edges. If a bot tells you to stop buying coffee, that's between you and the bot.
