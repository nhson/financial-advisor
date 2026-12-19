"""Personal AI money coach on Telegram, fed by SePay bank webhooks."""


def main() -> None:
    from financial_advisor.main import main as run

    run()
