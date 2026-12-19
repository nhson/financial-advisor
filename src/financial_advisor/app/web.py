"""ASGI routes: verification and hand-off only; the work happens in ``App`` and its job worker."""

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from financial_advisor.app.service import App


def build_asgi(
    app: App, *, test_app: App | None = None, telegram_path: str = "/webhooks/telegram"
) -> Starlette:
    async def sepay(request: Request) -> Response:
        return await _sepay(app, request)

    async def sepay_test(request: Request) -> Response:
        if test_app is None:
            return PlainTextResponse("Not Found", status_code=404)
        return await _sepay(test_app, request)

    async def telegram(request: Request) -> Response:
        try:
            update = await request.json()
        except ValueError:
            return PlainTextResponse("Bad Request", status_code=400)
        status = await run_in_threadpool(
            app.receive_telegram_update,
            update if isinstance(update, dict) else {},
            request.headers.get("X-Telegram-Bot-Api-Secret-Token"),
        )
        return PlainTextResponse("ok" if status == 200 else "Forbidden", status_code=status)

    async def health(request: Request) -> Response:
        ok = await run_in_threadpool(app.healthy)
        return PlainTextResponse("ok" if ok else "unhealthy", status_code=200 if ok else 503)

    return Starlette(
        routes=[
            Route("/webhooks/sepay", sepay, methods=["POST"]),
            Route("/webhooks/sepay-test", sepay_test, methods=["POST"]),
            Route(telegram_path, telegram, methods=["POST"]),
            Route("/healthz", health, methods=["GET"]),
        ]
    )


async def _sepay(app: App, request: Request) -> Response:
    body = await request.body()  # raw bytes: SePay signs exactly these
    result = await run_in_threadpool(
        app.receive_sepay_webhook,
        body,
        request.headers.get("X-SePay-Signature"),
        request.headers.get("X-SePay-Timestamp"),
    )
    return JSONResponse(result.body, status_code=result.status)
