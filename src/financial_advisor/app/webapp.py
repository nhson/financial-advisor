"""The web app's routes (F11 S1, ADR 0003): login by one-time link, then four read-only tabs.

Server-rendered HTML; every view is a plain link (state in the query string), so the back button
and deep links work and no JavaScript is needed. Only the main instance serves it.
"""

from typing import Any
from urllib.parse import parse_qs, urlencode

from jinja2 import Environment, PackageLoader, select_autoescape
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from financial_advisor.app import webread
from financial_advisor.app.service import App
from financial_advisor.app.websessions import SESSION_LIFETIME, Session
from financial_advisor.domain.budgets import month_of
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.webmath import PRESETS, compact_vnd

COOKIE = "fa_session"
TABS = {"home": "Tổng quan", "tx": "Giao dịch", "tips": "Gợi ý", "settings": "Cài đặt"}
REFUSED = "Đường dẫn đã hết hạn hoặc đã được dùng."
# Category icons (stroke paths) and hues; anything else gets Khác's.
ICONS = {
    "Ăn uống": ("M4 3v8a2 2 0 002 2h1v8M7 3v6M10 3v8M17 3c-1.7 0-3 2-3 5s1 4 3 4v9", "#E8590C"),
    "Cà phê": (
        "M4 8h12v5a5 5 0 01-5 5H9a5 5 0 01-5-5V8zM16 9h2a2 2 0 010 4h-2M7 3v2M11 3v2",
        "#9C6644",
    ),
    "Đi chợ/Siêu thị": (
        "M3 4h2l2.4 11h10.2L20 7H6.2M9 20a1 1 0 100-2 1 1 0 000 2zM17 20a1 1 0 100-2 1 1 0 000 2z",
        "#0F8A5F",
    ),
    "Di chuyển": ("M5 16V11l2-5h10l2 5v5M5 16h14M7 19v-3M17 19v-3", "#1971C2"),
    "Nhà ở & Hoá đơn": ("M3 11l9-7 9 7M5 10v10h14V10", "#5F3DC4"),
    "Mua sắm": ("M6 8h12l-1 12H7L6 8zM9 8V6a3 3 0 016 0v2", "#C2255C"),
    "Sức khoẻ": ("M12 20s-7-4.4-7-10a4 4 0 017-2.6A4 4 0 0119 10c0 5.6-7 10-7 10z", "#E03131"),
    "Giáo dục": ("M3 8l9-4 9 4-9 4-9-4zM7 10v5c0 1.5 2.2 3 5 3s5-1.5 5-3v-5", "#1864AB"),
    "Giải trí": ("M4 7h16v4a2 2 0 000 4v4H4v-4a2 2 0 000-4V7zM10 7v12", "#7048E8"),
    "Gia đình & Hiếu hỉ": (
        "M8 11a3 3 0 100-6 3 3 0 000 6zM16 11a3 3 0 100-6 3 3 0 000 6z"
        "M3 20c0-3 2.5-5 5-5s5 2 5 5M11 20c0-3 2.5-5 5-5s5 2 5 5",
        "#D6336C",
    ),
    "Đầu tư/Tiết kiệm": ("M3 17l6-6 4 4 8-8M14 7h7v7", "#2B8A3E"),
    "Lương": ("M3 7h18v10H3zM12 15a3 3 0 100-6 3 3 0 000 6z", "#0F8A5F"),
    "Thu nhập": ("M12 19V5M5 12l7-7 7 7", "#0F8A5F"),
    "Chuyển nội bộ": ("M7 7h13l-3-3M17 17H4l3 3", "#6B7280"),
    "Khác": ("M5 12h.01M12 12h.01M19 12h.01", "#6B7280"),
}
NAV_ICONS = {
    "home": "M3 11l9-7 9 7M5 10v10h5v-6h4v6h5V10",
    "tx": "M4 6h16M4 12h16M4 18h10",
    "tips": "M9 18h6M10 21h4M12 3a6 6 0 00-4 10.5V16h8v-2.5A6 6 0 0012 3z",
    "settings": "M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M14 4v4M8 10v4M16 16v4",
}

_env = Environment(
    loader=PackageLoader("financial_advisor", "web_templates"),
    autoescape=select_autoescape(["html"]),
    trim_blocks=True,
    lstrip_blocks=True,
)
_env.filters["vnd"] = format_vnd
_env.filters["short"] = compact_vnd
_env.globals.update(ICONS=ICONS, NAV_ICONS=NAV_ICONS, TABS=TABS, PRESETS=PRESETS)


def icon(name: str) -> tuple[str, str]:
    return ICONS.get(name, ICONS["Khác"])


_env.globals["icon"] = icon
_env.globals["month_label"] = webread.label


def _html(template: str, status: int = 200, **values: Any) -> HTMLResponse:
    return HTMLResponse(_env.get_template(template).render(**values), status_code=status)


def _refused(message: str = REFUSED) -> HTMLResponse:
    return _html("refused.html", status=401, message=message)


def web_routes(app: App) -> list[Route]:
    def current_session(request: Request) -> tuple[str | None, Session | None]:
        raw = request.cookies.get(COOKIE)
        return raw, app.web.session(raw)

    async def home(request: Request) -> Response:
        return await run_in_threadpool(_home, request)

    def _home(request: Request) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        app.log_web_visit()
        q = request.query_params
        now = app.clock()
        tab = q.get("tab", "home") if q.get("tab", "home") in TABS else "home"
        with app.db.connect() as conn:
            options = webread.months_on_offer(conn, session.user_id, now)
            wanted = q.get("m", "")
            recent = webread.month_pills(now, month_of(now))
            month = wanted if wanted in options or wanted in recent else month_of(now)
            pills = webread.month_pills(now, month)
            values: dict[str, Any] = {
                "tab": tab,
                "month": month,
                "pills": pills,
                "csrf": session.csrf,
                "until": session.expires_at.astimezone(VIETNAM).strftime("%d/%m/%Y"),
                "link": _linker(tab, month, q),
            }
            if tab == "home":
                values["o"] = webread.overview(
                    conn,
                    session.user_id,
                    now,
                    month,
                    q.get("p", "3"),
                    q.get("from"),
                    q.get("to"),
                )
            elif tab == "tx":
                shown = _int(q.get("n"), webread.PAGE_SIZE)
                values.update(
                    cat=q.get("cat") or None,
                    kind=q.get("kind", "all") if q.get("kind") in webread.KIND_FILTERS else "all",
                    q=q.get("q", ""),
                    kinds=webread.KIND_FILTERS,
                    shown=shown,
                )
                values["page"] = webread.transactions(
                    conn,
                    session.user_id,
                    now,
                    month,
                    category=values["cat"],
                    kind=values["kind"],
                    query=values["q"],
                    shown=shown,
                )
            elif tab == "tips":
                values["tips"] = webread.suggestions(conn, session.user_id, month)
        return _html(f"{tab}.html", **values)

    async def login_page(request: Request) -> Response:
        token = request.query_params.get("t", "")
        valid = await run_in_threadpool(app.web.link_is_valid, token)
        return _html("login.html", token=token) if valid else _refused()

    async def login(request: Request) -> Response:
        token = (await _form(request)).get("t", "")
        session = await run_in_threadpool(app.web.use_link, token)
        if session is None:
            return _refused()
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            COOKIE,
            session,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            path="/",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    async def logout(request: Request) -> Response:
        raw, session = await run_in_threadpool(current_session, request)
        form = await _form(request)
        if session is None or raw is None:
            return _refused()
        if not app.web.csrf_ok(session, form.get("csrf") or None):
            return HTMLResponse("Forbidden", status_code=403)
        await run_in_threadpool(app.web.end, raw)
        response = _refused("Đã đăng xuất trên thiết bị này.")
        response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="lax")
        return response

    return [
        Route("/", home, methods=["GET"]),
        Route("/login", login_page, methods=["GET"]),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
    ]


async def _form(request: Request) -> dict[str, str]:
    """A small urlencoded form (the login token, the CSRF token): first value of each field."""
    body = (await request.body())[:4096].decode("utf-8", "replace")
    return {k: v[0] for k, v in parse_qs(body).items()}


def _int(value: str | None, default: int) -> int:
    try:
        return max(default, min(5000, int(value or default)))
    except ValueError:
        return default


def _linker(tab: str, month: str, q: Any) -> Any:
    """``link(tab=…, m=…, …)``: a URL keeping the current view, with changes; None drops one."""
    keep = {k: q.get(k) for k in ("p", "from", "to", "cat", "kind", "q") if q.get(k)}

    def link(**changes: Any) -> str:
        params = {"tab": tab, "m": month, **keep, **changes}
        if params.get("tab") != "tx":
            for k in ("cat", "kind", "q", "n"):
                params.pop(k, None)
        return "/?" + urlencode({k: v for k, v in params.items() if v not in (None, "")})

    return link
