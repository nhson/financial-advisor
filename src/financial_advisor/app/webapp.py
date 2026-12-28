"""The web app's routes (F11, ADR 0003): login by one-time link, four tabs (S1), managing
transactions (S2): a page per transaction, its actions and the Nhập tay form; settings (S3) and
the Danh mục list (S4).

Server-rendered HTML; every view is a plain link (state in the query string), so the back button
and deep links work and no JavaScript is needed. Every change is a POST form carrying the session's
CSRF token, answered with a redirect back to where Son was and a one-line confirmation (a cookie
read once). Only the main instance serves it.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode

from jinja2 import Environment, PackageLoader, select_autoescape
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from financial_advisor.app import webread
from financial_advisor.app.categories import NAME_LIMIT, Categories, Category, Refused
from financial_advisor.app.goals import EMERGENCY, FREE, FREE_ID, MOVED_SINCE_TEXT, Wrong
from financial_advisor.app.goals import NAME_LIMIT as GOAL_NAME_LIMIT
from financial_advisor.app.investments import GONE_TEXT, offered
from financial_advisor.app.jars import NO_SALARY, NOT_THE_BANK, Start
from financial_advisor.app.payday import NotTaken, refusal
from financial_advisor.app.service import (
    CHANGES,
    DELETE_INTRO,
    DELETE_KEEPS,
    DELETE_LOSES,
    JARS_PAGE,
    App,
    NewEntry,
    TxChange,
)
from financial_advisor.app.websessions import SESSION_LIFETIME, Session
from financial_advisor.domain.budgets import month_label, month_of, read_amount
from financial_advisor.domain.entry import at_day, bare_amount
from financial_advisor.domain.jars import JAR_LABELS, SAVING_JARS, Jar, Openings
from financial_advisor.domain.ledger import KIND_LABELS, VIETNAM, Direction
from financial_advisor.domain.money import format_balance, format_signed, format_vnd
from financial_advisor.domain.webmath import PRESETS, compact_vnd

COOKIE = "fa_session"
FLASH = "fa_flash"  # the one-line confirmation after a change, shown once
LEARNED = " · lần sau mình nhớ"
UNCLASSIFIED = " (chưa phân loại được, chọn danh mục bên dưới)"
NOT_FOUND = "Không tìm thấy giao dịch"
ALREADY_GONE = "Khoản này không còn nữa."
NO_CATEGORY = "Không tìm thấy danh mục"
UNKNOWN_CATEGORY = "Chọn một danh mục trong danh sách."
SETTINGS = "/?tab=settings"
BUDGETS = "/settings/budgets"
CATEGORIES = "/settings/categories"
SUMMARY = "/settings/summary"
EXPORT = "/settings/export.csv"
WIPE = "/settings/delete"
GOALS = f"{JARS_PAGE}/goals"
JAR_PERCENTS = f"{JARS_PAGE}/percents"
JAR_CATEGORIES = f"{JARS_PAGE}/categories"
JAR_MOVE = f"{JARS_PAGE}/move"
JAR_KEYS = frozenset(jar.value for jar in Jar)
NO_GOAL = "Không tìm thấy mục tiêu"
DELETE_ASKED = "Đã gửi. Mở Telegram và gõ XOÁ trong 5 phút tới."
DELETE_NOT_ASKED = "Chưa gửi được tin tới Telegram nên chưa có gì bị xoá. Thử lại sau nhé."
SUMMARY_KINDS = {"daily": "Hàng ngày", "weekly": "Hàng tuần (Chủ nhật)", "off": "Tắt"}
BAD_PERCENT = "Mỗi tỷ lệ là một số nguyên từ 0 đến 100."
UNREADABLE_AMOUNT = "Mình chưa đọc được số tiền. Ví dụ: 3tr hoặc 500k."
START_TEXTS = {
    Start.DONE: "Đã bắt đầu chia tiền vào 6 hũ.",
    Start.SALARY_CHANGED: "Khoản Lương mới nhất vừa thay đổi. Xem lại rồi bấm Bắt đầu.",
}
MEMO_LIMIT = 200
# The money-in Loại field of the form, and the kind buttons of a money-in page.
MONEY_IN_CHOICES = {
    change: KIND_LABELS[CHANGES[change][0]]
    for change in (TxChange.INCOME, TxChange.SALARY, TxChange.REFUND, TxChange.INTERNAL_TRANSFER)
}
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
TAG = ("M3 12V4h8l10 10-8 8zM7.5 8.5h.01", "#6B7280")  # an added Danh mục with no icon chosen
# The icons on offer for a Danh mục: label for screen readers, stroke path, hue.
CHOSEN_ICONS = {
    "plane": ("Du lịch", "M21 4L3 12l7 2 3 7zM10 14l5-5", "#0C8599"),
    "pet": (
        "Thú cưng",
        "M6 13a2 2 0 100-4 2 2 0 000 4zM18 13a2 2 0 100-4 2 2 0 000 4z"
        "M10 8a2 2 0 100-4 2 2 0 000 4zM14 8a2 2 0 100-4 2 2 0 000 4z"
        "M12 12c-3 0-5 2.5-5 5 0 3 3 3 5 3s5 0 5-3c0-2.5-2-5-5-5z",
        "#A0522D",
    ),
    "gift": (
        "Quà tặng",
        "M4 11h16v9H4zM3 7h18v4H3zM12 7v13M12 7C9 7 7 6 7 4.5S10 3 12 7z"
        "M12 7c3 0 5-1 5-2.5S14 3 12 7z",
        "#D6336C",
    ),
    "child": (
        "Con cái",
        "M12 21a9 9 0 100-18 9 9 0 000 18zM9 10h.01M15 10h.01M9 15c1.5 1.5 4.5 1.5 6 0",
        "#E67700",
    ),
    "sport": ("Thể thao", "M3 10v4M6 7v10M18 7v10M21 10v4M6 12h12", "#2B8A3E"),
    "beauty": (
        "Làm đẹp",
        "M6 9a3 3 0 100-6 3 3 0 000 6zM6 21a3 3 0 100-6 3 3 0 000 6zM20 4L8.1 15.9M14.5 14.5L20 20"
        "M8.1 8.1L12 12",
        "#AE3EC9",
    ),
    "phone": ("Điện thoại", "M7 2h10v20H7zM11 18h2", "#1971C2"),
    "tool": (
        "Sửa chữa",
        "M15 4a5 5 0 00-4.5 7L4 17.5 6.5 20 13 13.5A5 5 0 0020 9l-3 3-3-3 3-3a5 5 0 00-2-2z",
        "#5C677D",
    ),
    "star": (
        "Đặc biệt",
        "M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1-5.4-2.9-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z",
        "#F08C00",
    ),
    "card": ("Trả nợ", "M3 6h18v12H3zM3 10h18M7 15h3", "#C2262E"),
    "work": ("Công việc", "M3 8h18v12H3zM9 8V5h6v3M3 13h18", "#364FC7"),
    "plant": (
        "Cây cối",
        "M12 21v-9M12 12c0-4-3-6-7-6 0 4 3 6 7 6zM12 14c0-3 3-5 7-5 0 3-3 5-7 5z",
        "#0F8A5F",
    ),
}
UNKNOWN_ICON = "Chọn một biểu tượng trong danh sách."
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
_env.filters["balance"] = format_balance
_env.filters["short"] = compact_vnd
_env.globals.update(
    CHOSEN_ICONS=CHOSEN_ICONS,
    NAV_ICONS=NAV_ICONS,
    TABS=TABS,
    PRESETS=PRESETS,
    MONEY_IN=MONEY_IN_CHOICES,
)
_env.filters["urlq"] = lambda value: quote(str(value), safe="")


Endpoint = Callable[[Request], Awaitable[Response]]


Look = tuple[str, str]  # stroke path, hue


class Looks(dict[str, Look]):
    """How each Danh mục and kind looks, by the name shown now; anything else looks like Khác."""

    def __init__(self, categories: Categories) -> None:
        super().__init__({name: ICONS[name] for name in ("Lương", "Thu nhập", "Chuyển nội bộ")})
        self.update({c.name: look(c) for c in categories.all()})

    def __missing__(self, name: str) -> Look:
        return ICONS["Khác"]


def look(category: Category) -> Look:
    if category.icon in CHOSEN_ICONS:
        _, path, hue = CHOSEN_ICONS[category.icon]
        return path, hue
    return ICONS[category.starter] if category.starter else TAG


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
        flash = _flash(request)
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
                "flash": flash,
                "looks": Looks(app.categories),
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
            else:
                state = app.summaries.state()
                values["summary"] = state[0].upper() + state[1:]
                values["backup"] = app.backups.status()
        return _shown_once(_html(f"{tab}.html", **values), flash)

    async def login_page(request: Request) -> Response:
        token = request.query_params.get("t", "")
        valid = await run_in_threadpool(app.web.link_is_valid, token)
        to = _back(request.query_params.get("to"), "/")
        return _html("login.html", token=token, to=to) if valid else _refused()

    async def login(request: Request) -> Response:
        form = await _form(request)
        token = form.get("t", "")
        session = await run_in_threadpool(app.web.use_link, token)
        if session is None:
            return _refused()
        response = RedirectResponse(_back(form.get("to"), "/"), status_code=303)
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

    # --- S2: one transaction ------------------------------------------------------------------
    async def tx_page(request: Request) -> Response:
        return await run_in_threadpool(_tx_page, request)

    def _tx_page(request: Request) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        app.log_web_visit()
        back = _back(request.query_params.get("back"))
        tx_id = int(request.path_params["tx_id"])
        with app.db.connect() as conn:
            tx = webread.detail(conn, session.user_id, tx_id)
        if tx is None:
            return _html("notfound.html", status=404, back=back, message=NOT_FOUND)
        flash = _flash(request)
        here = f"/tx/{tx_id}?back={quote(back, safe='')}"
        values: dict[str, Any] = {"tx": tx, "back": back, "here": here, "csrf": session.csrf}
        values.update(
            flash=flash, categories=app.categories.names(), dup=app.possible_duplicate(tx_id)
        )
        values["looks"] = Looks(app.categories)
        values["sources"] = app.paid_from.sources(tx_id)
        return _shown_once(_html("detail.html", **values), flash)

    async def delete_page(request: Request) -> Response:
        return await run_in_threadpool(_delete_page, request)

    def _delete_page(request: Request) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        back = _back(request.query_params.get("back"))
        with app.db.connect() as conn:
            tx = webread.detail(conn, session.user_id, int(request.path_params["tx_id"]))
        if tx is None:
            return _html("notfound.html", status=404, back=back, message=NOT_FOUND)
        if not tx.manual:  # a bank transaction has no Xoá: back to its page
            return _redirect(f"/tx/{tx.id}?back={quote(back, safe='')}")
        return _html("delete.html", tx=tx, back=back, csrf=session.csrf)

    async def tx_action(request: Request) -> Response:
        form = await _form(request)
        return await run_in_threadpool(_tx_action, request, form)

    def _tx_action(request: Request, form: dict[str, str]) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        if not app.web.csrf_ok(session, form.get("csrf") or None):
            return HTMLResponse("Forbidden", status_code=403)
        tx_id = int(request.path_params["tx_id"])
        back = _back(form.get("back"))
        action = form.get("action", "")
        if app.transaction(tx_id) is None:
            if action == "delete":  # a second tap on Xoá: what Son wanted has happened
                return _redirect(back, ALREADY_GONE)
            return _html("notfound.html", status=404, back=back, message=NOT_FOUND)
        if action == "delete":
            gone = app.delete_manual_entry(tx_id)
            if gone is None:  # a bank transaction: refused, nothing changes
                return _redirect(f"/tx/{tx_id}?back={quote(back, safe='')}")
            app.log_web_edit()
            return _redirect(back, gone)
        if action == "pay":
            paid = app.paid_from.choose(tx_id, form.get("from", ""))
            if isinstance(paid, Wrong):
                return _redirect(f"/tx/{tx_id}?back={quote(back, safe='')}", paid.text)
            if paid:
                app.log_web_edit()
            return _redirect(back, paid)
        try:
            change = TxChange(action)
        except ValueError:
            change = None
        changed = (
            app.change_transaction(tx_id, change, form.get("category") or None) if change else None
        )
        if changed is None:
            stale = change in (TxChange.CATEGORY, TxChange.REFUND)  # a Danh mục hidden since
            return _redirect(
                f"/tx/{tx_id}?back={quote(back, safe='')}", UNKNOWN_CATEGORY if stale else None
            )
        app.log_web_edit()
        verb = "Đã đổi sang" if change is TxChange.CATEGORY else "Đã ghi là"
        return _redirect(back, f"{verb} {changed.label}" + (LEARNED if changed.learned else ""))

    # --- S2: Nhập tay ---------------------------------------------------------------------------
    async def new_page(request: Request) -> Response:
        return await run_in_threadpool(_new_page, request)

    def _new_page(request: Request) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        back = _back(request.query_params.get("back"))
        today = app.clock().astimezone(VIETNAM).date().isoformat()
        form = EntryForm(values={"direction": "out", "day": today}, today=today)
        return _html(
            "new.html", f=form, back=back, csrf=session.csrf, categories=app.categories.names()
        )

    async def new_entry(request: Request) -> Response:
        form = await _form(request)
        return await run_in_threadpool(_new_entry, request, form)

    def _new_entry(request: Request, raw: dict[str, str]) -> Response:
        _, session = current_session(request)
        if session is None:
            return _refused()
        if not app.web.csrf_ok(session, raw.get("csrf") or None):
            return HTMLResponse("Forbidden", status_code=403)
        back = _back(raw.get("back"))
        categories = app.categories.names()
        form, entry = read_entry_form(raw, app.clock(), categories)
        if entry is None:
            values = {"f": form, "back": back, "csrf": session.csrf, "categories": categories}
            return _html("new.html", status=400, **values)
        added = app.add_manual_entry(entry)
        text = f"Đã ghi: {format_signed(entry.amount_vnd, entry.direction)} · {added.label}"
        text += (LEARNED if added.learned else "") + (UNCLASSIFIED if added.unclassified else "")
        return _redirect(f"/tx/{added.tx_id}?back={quote(back, safe='')}", text)

    # --- S3: settings -----------------------------------------------------------------------
    def getter(show: Callable[[Request, Session], Response]) -> Endpoint:
        """A page that needs a session."""

        def checked(request: Request) -> Response:
            _, session = current_session(request)
            if session is None:
                return _refused()
            app.log_web_visit()
            return show(request, session)

        async def endpoint(request: Request) -> Response:
            return await run_in_threadpool(checked, request)

        return endpoint

    def poster(act: Callable[[Request, dict[str, str], Session], Response]) -> Endpoint:
        """A change that needs a session and its CSRF token."""

        def checked(request: Request, form: dict[str, str]) -> Response:
            _, session = current_session(request)
            if session is None:
                return _refused()
            if not app.web.csrf_ok(session, form.get("csrf") or None):
                return HTMLResponse("Forbidden", status_code=403)
            return act(request, form, session)

        async def endpoint(request: Request) -> Response:
            return await run_in_threadpool(checked, request, await _form(request))

        return endpoint

    def budgets_page(request: Request, session: Session) -> Response:
        # Opened from Tổng quan (with ``back``), an edit ends there; else back on this list.
        origin = request.query_params.get("back")
        flash = _flash(request)
        page = _html(
            "budgets.html",
            back=_back(origin, SETTINGS),
            after=_back(origin, BUDGETS),
            month=month_label(month_of(app.clock())),
            budgets=app.budgets.this_month(),
            looks=Looks(app.categories),
            flash=flash,
        )
        return _shown_once(page, flash)

    def budget_form(
        category: str, back: str, session: Session, typed: str = "", error: str | None = None
    ) -> Response:
        line = next((b for b in app.budgets.this_month() if b.category == category), None)
        if line is None:
            return _html("notfound.html", status=404, back=back, message=NO_CATEGORY)
        values = {"b": line, "back": back, "csrf": session.csrf, "typed": typed, "error": error}
        return _html("budget.html", status=400 if error else 200, **values)

    def budget_page(request: Request, session: Session) -> Response:
        q = request.query_params
        return budget_form(q.get("cat", ""), _back(q.get("back"), BUDGETS), session)

    def save_budget(request: Request, form: dict[str, str], session: Session) -> Response:
        category, typed = form.get("category", ""), form.get("amount", "").strip()
        back = _back(form.get("back"), BUDGETS)
        amount = 0 if form.get("remove") else read_amount(typed)
        if amount is None:
            return budget_form(category, back, session, typed, UNREADABLE_AMOUNT)
        done = app.budgets.set_limit(category, amount)
        if done is None:
            return _html("notfound.html", status=404, back=back, message=NO_CATEGORY)
        app.log_web_edit()
        return _redirect(back, done)

    # --- F6: Hũ -------------------------------------------------------------------------------
    def jars_page(request: Request, session: Session) -> Response:
        flash = _flash(request)
        return _shown_once(
            jars_form(_back(request.query_params.get("back"), "/"), session, flash=flash), flash
        )

    def jars_form(
        back: str,
        session: Session,
        *,
        typed: dict[str, str] | None = None,
        errors: dict[str, str] | None = None,
        flash: str | None = None,
    ) -> Response:
        """The six jars, or before the start the form that starts them."""
        goals = app.goals.view()
        view = goals.jars if goals else None
        return _html(
            "jars.html",
            status=400 if errors else 200,
            view=view,
            goals=goals,
            here=_jars_at(back),
            salary=app.jars.latest_salary() if view is None else None,
            offered=offered,
            no_salary=NO_SALARY,
            note=NOT_THE_BANK,
            typed=typed or {},
            errors=errors or {},
            back=back,
            csrf=session.csrf,
            flash=flash,
        )

    def start_jars(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), "/")
        here = _jars_at(back)
        if "answer" in form:
            return answer_payday(form, back, here, session)
        if "place" in form:
            return place_investment(form, here)
        typed = {name: form.get(name, "").strip() for name in ("long_term", "freedom")}
        amounts = {name: read_amount(text) if text else 0 for name, text in typed.items()}
        long_term, freedom = amounts["long_term"], amounts["freedom"]
        if app.jars.view() is not None:
            return _redirect(here)  # sent twice: the first one stands
        if long_term is None or freedom is None:
            errors = {name: UNREADABLE_AMOUNT for name, a in amounts.items() if a is None}
            return jars_form(back, session, typed=typed, errors=errors)
        salary = form.get("salary", "")
        salary_id = int(salary) if salary.isdecimal() else 0
        done = app.jars.start(salary_id, Openings(long_term, freedom))
        if done is Start.DONE:
            app.log_web_edit()
        return _redirect(here, START_TEXTS.get(done))

    def place_investment(form: dict[str, str], here: str) -> Response:
        """Where one investment under Chưa tính vào hũ belongs."""
        tx_id, amount = _shown_number(form.get("tx", "")), _shown_number(form.get("amount", ""))
        done = app.investments.answer(tx_id, form["place"], amount)
        if done is None:
            return _redirect(here, GONE_TEXT)
        app.log_web_edit()
        return _redirect(here, done.line)

    def answer_payday(form: dict[str, str], back: str, here: str, session: Session) -> Response:
        """Đã chuyển, Số khác or Bỏ qua lần này, about the amounts the page showed."""
        answer, typed = form["answer"], form.get("moved", "").strip()
        if answer not in ("done", "other", "skip"):
            return _redirect(here)
        asked = {jar: _shown_number(form.get(jar.value, "")) for jar in SAVING_JARS}
        moved: int | None = sum(asked.values()) if answer == "done" else 0
        if answer == "other":
            moved = read_amount(typed)
        if moved is None:
            errors = {"moved": UNREADABLE_AMOUNT}
            return jars_form(back, session, typed={"moved": typed}, errors=errors)
        done = app.payday.answer_on_web(form.get("version", ""), asked, moved)
        if isinstance(done, NotTaken):
            return _redirect(here, refusal(done))
        app.log_web_edit()
        return _redirect(here, done.line)  # the page itself shows the Mục tiêu

    # --- F6: Mục tiêu -------------------------------------------------------------------------
    def goal_form(
        goal_id: int | None,
        back: str,
        session: Session,
        typed: dict[str, str],
        errors: dict[str, str] | None = None,
        basis: str | None = None,
    ) -> Response:
        """The form to add a goal (``goal_id`` None) or change one."""
        return _html(
            "goal.html",
            status=400 if errors else 200,
            goal=None if goal_id is None else app.goals.goal(goal_id),
            action=f"{GOALS}/{'new' if goal_id is None else goal_id}",
            typed=typed,
            errors=errors or {},
            basis=basis,
            limit=GOAL_NAME_LIMIT,
            today=app.clock().astimezone(VIETNAM).date().isoformat(),
            back=back,
            csrf=session.csrf,
        )

    def new_goal_page(request: Request, session: Session) -> Response:
        back = _back(request.query_params.get("back"), JARS_PAGE)
        view = app.goals.view()
        if view is None:
            return _redirect(JARS_PAGE)
        typed: dict[str, str] = {}
        offer = view.emergency if "emergency" in request.query_params else None
        if offer is not None:
            typed = {"name": EMERGENCY, "target": _typed_amount(offer.target)}
        return goal_form(None, back, session, typed, basis=offer.basis if offer else None)

    def goal_page(request: Request, session: Session) -> Response:
        back = _back(request.query_params.get("back"), JARS_PAGE)
        goal = app.goals.goal(int(request.path_params["goal_id"]))
        if goal is None:
            return _html("notfound.html", status=404, back=back, message=NO_GOAL)
        due = goal.due.isoformat() if goal.due else ""
        typed = {"name": goal.name, "target": _typed_amount(goal.target), "due": due}
        return goal_form(goal.id, back, session, typed)

    def save_goal(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), JARS_PAGE)
        goal_id: int | None = request.path_params.get("goal_id")
        if goal_id is not None and app.goals.goal(goal_id) is None:
            if form.get("action") == "end":  # a second tap: what Son wanted has happened
                return _redirect(back)
            return _html("notfound.html", status=404, back=back, message=NO_GOAL)
        if goal_id is not None and form.get("action") == "end":
            app.log_web_edit()
            return _redirect(back, app.goals.end(goal_id))
        typed = {name: form.get(name, "").strip() for name in ("name", "target", "due")}
        errors = {}
        target = read_amount(typed["target"])
        if not target:
            errors["target"] = UNREADABLE_AMOUNT
        due = None
        try:
            due = date.fromisoformat(typed["due"]) if typed["due"] else None
        except ValueError:
            errors["due"] = "Chọn một ngày."
        if errors or not target:
            return goal_form(goal_id, back, session, typed, errors)
        done = app.goals.save(goal_id, typed["name"], target, due)
        if isinstance(done, Wrong):
            return goal_form(goal_id, back, session, typed, {done.field: done.text})
        app.log_web_edit()
        return _redirect(back, done)

    def move_form(
        back: str,
        session: Session,
        typed: dict[str, str],
        errors: dict[str, str] | None = None,
    ) -> Response:
        view = app.goals.view()
        if view is None or not view.goals:  # nothing to move between
            return _redirect(JARS_PAGE)
        places = [(FREE_ID, FREE, view.free), *((g.id, g.name, g.held) for g in view.goals)]
        return _html(
            "move.html",
            status=400 if errors else 200,
            title="Chuyển tiền giữa các mục tiêu",
            hint="Chỉ đổi cách bot chia tiền trong hũ Tiết kiệm dài hạn, không chuyển tiền ở "
            "ngân hàng.",
            action=f"{GOALS}/move",
            places=places,
            version=view.version,
            typed=typed,
            errors=errors or {},
            back=back,
            csrf=session.csrf,
        )

    def move_page(request: Request, session: Session) -> Response:
        return move_form(_back(request.query_params.get("back"), JARS_PAGE), session, {})

    def move_money(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), JARS_PAGE)
        typed = {name: form.get(name, "").strip() for name in ("from", "to", "amount")}
        amount = read_amount(typed["amount"])
        if amount is None:
            return move_form(back, session, typed, {"amount": UNREADABLE_AMOUNT})
        source, to = (int(v) if v.isdecimal() else -1 for v in (typed["from"], typed["to"]))
        done = app.goals.move(form.get("version", ""), source, to, amount)
        if done is None:  # sent twice, or money came in since: look again first
            return _redirect(back, MOVED_SINCE_TEXT)
        if isinstance(done, Wrong):
            return move_form(back, session, typed, {done.field: done.text})
        app.log_web_edit()
        return _redirect(back, done)

    # --- F6: changing the jars ----------------------------------------------------------------
    def with_jars(
        act: Callable[[Request, dict[str, str], Session], Response],
    ) -> Callable[[Request, dict[str, str], Session], Response]:
        """Nothing to change before the jars start: back to the page that starts them."""

        def checked(request: Request, form: dict[str, str], session: Session) -> Response:
            return _redirect(JARS_PAGE) if app.jars.view() is None else act(request, form, session)

        return checked

    def showing(
        show: Callable[[Request, dict[str, str], Session], Response],
    ) -> Endpoint:
        """The page of a form that ``with_jars`` guards; its fields come from the address."""
        page = with_jars(show)
        return getter(lambda request, session: page(request, dict(request.query_params), session))

    def percents_form(
        back: str, session: Session, typed: dict[str, str], error: str | None = None
    ) -> Response:
        wrong = {key for key, text in typed.items() if _percent(text) is None} if error else set()
        return _html(
            "percents.html",
            status=400 if error else 200,
            labels=JAR_LABELS,
            typed=typed,
            wrong=wrong,
            error=error,
            back=back,
            csrf=session.csrf,
        )

    def percents_page(request: Request, q: dict[str, str], session: Session) -> Response:
        view = app.jars.view()
        typed = {line.jar.value: str(line.percent) for line in view.jars} if view else {}
        return percents_form(_back(q.get("back"), JARS_PAGE), session, typed)

    def save_percents(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), JARS_PAGE)
        typed = {jar.value: form.get(jar.value, "").strip() for jar in Jar}
        percents = {jar: _percent(typed[jar.value]) for jar in Jar}
        whole = {jar: percent for jar, percent in percents.items() if percent is not None}
        if len(whole) < len(percents):
            return percents_form(back, session, typed, BAD_PERCENT)
        done = app.jar_changes.set_percents(whole)
        if isinstance(done, Wrong):
            return percents_form(back, session, typed, done.text)
        if done:
            app.log_web_edit()
        return _redirect(back, done)

    def jar_categories_page(request: Request, q: dict[str, str], session: Session) -> Response:
        flash = _flash(request)
        back = _back(q.get("back"), JARS_PAGE)
        page = _html(
            "jarcategories.html",
            categories=app.categories.all(),
            labels=JAR_LABELS,
            looks=Looks(app.categories),
            here=f"{JAR_CATEGORIES}?back={quote(back, safe='')}",
            back=back,
            flash=flash,
        )
        return _shown_once(page, flash)

    def jar_category_form(
        request: Request, back: str, session: Session, jar: str, error: str | None = None
    ) -> Response:
        """Which jar a Danh mục uses, with what a move to ``jar`` would do."""
        category = app.jar_changes.movable(int(request.path_params["category_id"]))
        if category is None:
            return _html("notfound.html", status=404, back=back, message=NO_CATEGORY)
        preview = None
        if jar in JAR_KEYS and jar != category.jar:
            preview = app.jar_changes.preview(category.id, Jar(jar))
        return _html(
            "jarcategory.html",
            status=400 if error else 200,
            category=category,
            labels=JAR_LABELS,
            preview=preview,
            error=error,
            back=back,
            csrf=session.csrf,
        )

    def jar_category_page(request: Request, q: dict[str, str], session: Session) -> Response:
        back = _back(q.get("back"), JARS_PAGE)
        return jar_category_form(request, back, session, q.get("jar", ""))

    def assign_jar(request: Request, form: dict[str, str], session: Session) -> Response:
        back, jar = _back(form.get("back"), JARS_PAGE), form.get("jar", "")
        category = app.jar_changes.movable(int(request.path_params["category_id"]))
        if category is None or jar not in JAR_KEYS:
            return jar_category_form(request, back, session, "", "Chọn một hũ trong danh sách.")
        if jar == category.jar:  # sent twice
            return _redirect(back)
        done = app.jar_changes.assign(category.id, Jar(jar), form.get("seen", ""))
        if done is None:
            error = "Số trong hũ vừa thay đổi. Xem lại rồi bấm Đổi hũ."
            return jar_category_form(request, back, session, jar, error)
        app.log_web_edit()
        return _redirect(back, done)

    def jar_move_form(
        back: str,
        session: Session,
        typed: dict[str, str],
        errors: dict[str, str] | None = None,
    ) -> Response:
        places = app.jar_changes.places()
        if places is None:
            return _redirect(JARS_PAGE)
        view, version = places
        return _html(
            "move.html",
            status=400 if errors else 200,
            title="Chuyển tiền giữa các hũ",
            hint="Chỉ đổi số trong bot, không chuyển tiền ở ngân hàng. Tiền sang hũ Tiết kiệm dài "
            "hạn được chia cho các mục tiêu.",
            action=JAR_MOVE,
            places=[(line.jar.value, line.label, line.left) for line in view.jars],
            version=version,
            typed=typed,
            errors=errors or {},
            back=back,
            csrf=session.csrf,
        )

    def jar_move_page(request: Request, q: dict[str, str], session: Session) -> Response:
        return jar_move_form(_back(q.get("back"), JARS_PAGE), session, {})

    def move_between_jars(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), JARS_PAGE)
        typed = {name: form.get(name, "").strip() for name in ("from", "to", "amount")}
        amount = read_amount(typed["amount"])
        if amount is None:
            return jar_move_form(back, session, typed, {"amount": UNREADABLE_AMOUNT})
        done = app.jar_changes.move(form.get("version", ""), typed["from"], typed["to"], amount)
        if done is None:  # sent twice, or money moved since: look again first
            return _redirect(back, MOVED_SINCE_TEXT)
        if isinstance(done, Wrong):
            return jar_move_form(back, session, typed, {done.field: done.text})
        app.log_web_edit()
        return _redirect(back, done.line)

    # --- S4: Danh mục -------------------------------------------------------------------------
    def categories_page(request: Request, session: Session) -> Response:
        flash = _flash(request)
        page = _html(
            "categories.html",
            back=_back(request.query_params.get("back"), SETTINGS),
            categories=app.categories.all(),
            looks=Looks(app.categories),
            csrf=session.csrf,
            flash=flash,
        )
        return _shown_once(page, flash)

    def category_form(
        category: Category | None,
        back: str,
        session: Session,
        typed: Typed | None = None,
        refused: Refused | None = None,
    ) -> Response:
        """The form to add one (``category`` None) or change one."""
        if typed is None:
            typed = Typed(category.name, category.icon or "") if category else Typed("", "")
        return _html(
            "category.html",
            status=400 if refused else 200,
            category=category,
            default_look=look(replace(category, icon=None)) if category else TAG,
            name=typed.name,
            icon=typed.icon,
            limit=NAME_LIMIT,
            back=back,
            csrf=session.csrf,
            refused=refused,
        )

    def new_category_page(request: Request, session: Session) -> Response:
        return category_form(None, _back(request.query_params.get("back"), CATEGORIES), session)

    def add_category(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), CATEGORIES)
        typed = Typed(form.get("name", "").strip(), form.get("icon", ""))
        done = typed.refused or app.categories.add(typed.name, typed.icon or None)
        if isinstance(done, Refused):
            return category_form(None, back, session, typed, done)
        app.log_web_edit()
        return _redirect(back, done)

    def changeable(request: Request) -> Category | None:
        """The one in the address; Khác is not for changing."""
        category = app.categories.get(int(request.path_params["category_id"]))
        return None if category is None or category.fixed else category

    def category_page(request: Request, session: Session) -> Response:
        back = _back(request.query_params.get("back"), CATEGORIES)
        category = changeable(request)
        if category is None:
            return _html("notfound.html", status=404, back=back, message=NO_CATEGORY)
        return category_form(category, back, session)

    def change_category(request: Request, form: dict[str, str], session: Session) -> Response:
        back = _back(form.get("back"), CATEGORIES)
        category = changeable(request)
        if category is None:
            return _html("notfound.html", status=404, back=back, message=NO_CATEGORY)
        typed: Typed | None = None
        done: str | Refused | None = None
        if form.get("action") == "hide":
            done = app.hide_category(category)
        elif form.get("action") == "show":
            done = app.categories.show(category)
        elif form.get("action") == "save":
            typed = Typed(form.get("name", "").strip(), form.get("icon", ""))
            done = typed.refused or app.categories.save(category, typed.name, typed.icon or None)
        if isinstance(done, Refused):
            return category_form(category, back, session, typed, done)
        if done:
            app.log_web_edit()
        return _redirect(back, done)

    def summary_form(
        kind: str, hour: str, back: str, session: Session, error: str | None = None
    ) -> Response:
        return _html(
            "summary.html",
            status=400 if error else 200,
            kinds=SUMMARY_KINDS,
            hours=app.summaries.hours,
            kind=kind,
            hour=hour,
            back=back,
            csrf=session.csrf,
            error=error,
        )

    def summary_page(request: Request, session: Session) -> Response:
        kind, hour = app.summaries.setting()
        return summary_form(
            kind, str(hour), _back(request.query_params.get("back"), SETTINGS), session
        )

    def save_summary(request: Request, form: dict[str, str], session: Session) -> Response:
        kind, hour = form.get("kind", ""), form.get("hour", "")
        back = _back(form.get("back"), SETTINGS)
        if not app.summaries.change(kind, int(hour) if hour.isdecimal() else None):
            error = "Chọn một kiểu và một giờ trong danh sách."
            return summary_form(kind, hour, back, session, error)
        app.log_web_edit()
        return _redirect(back, app.summaries.state_line())

    def export(request: Request, session: Session) -> Response:
        file = app.export_csv()
        headers = {"Content-Disposition": f'attachment; filename="{file.name}"'}
        return Response(file.content, media_type="text/csv", headers=headers)

    def wipe_form(back: str, session: Session, error: str | None = None) -> Response:
        return _html(
            "wipe.html",
            status=503 if error else 200,
            intro=DELETE_INTRO,
            loses=DELETE_LOSES,
            keeps=DELETE_KEEPS,
            back=back,
            csrf=session.csrf,
            error=error,
        )

    def wipe_page(request: Request, session: Session) -> Response:
        return wipe_form(_back(request.query_params.get("back"), SETTINGS), session)

    def ask_wipe(request: Request, form: dict[str, str], session: Session) -> Response:
        """Only asks: the data goes when Son types XOÁ in Telegram, never from here."""
        back = _back(form.get("back"), SETTINGS)
        if not app.request_delete():
            return wipe_form(back, session, DELETE_NOT_ASKED)
        return _redirect(back, DELETE_ASKED)

    return [
        Route(CATEGORIES, getter(categories_page), methods=["GET"]),
        Route(f"{CATEGORIES}/new", getter(new_category_page), methods=["GET"]),
        Route(f"{CATEGORIES}/new", poster(add_category), methods=["POST"]),
        Route(f"{CATEGORIES}/{{category_id:int}}", getter(category_page), methods=["GET"]),
        Route(f"{CATEGORIES}/{{category_id:int}}", poster(change_category), methods=["POST"]),
        Route(JARS_PAGE, getter(jars_page), methods=["GET"]),
        Route(JARS_PAGE, poster(start_jars), methods=["POST"]),
        Route(JAR_PERCENTS, showing(percents_page), methods=["GET"]),
        Route(JAR_PERCENTS, poster(with_jars(save_percents)), methods=["POST"]),
        Route(JAR_CATEGORIES, showing(jar_categories_page), methods=["GET"]),
        Route(f"{JAR_CATEGORIES}/{{category_id:int}}", showing(jar_category_page), methods=["GET"]),
        Route(
            f"{JAR_CATEGORIES}/{{category_id:int}}",
            poster(with_jars(assign_jar)),
            methods=["POST"],
        ),
        Route(JAR_MOVE, showing(jar_move_page), methods=["GET"]),
        Route(JAR_MOVE, poster(with_jars(move_between_jars)), methods=["POST"]),
        Route(f"{GOALS}/new", getter(new_goal_page), methods=["GET"]),
        Route(f"{GOALS}/new", poster(save_goal), methods=["POST"]),
        Route(f"{GOALS}/move", getter(move_page), methods=["GET"]),
        Route(f"{GOALS}/move", poster(move_money), methods=["POST"]),
        Route(f"{GOALS}/{{goal_id:int}}", getter(goal_page), methods=["GET"]),
        Route(f"{GOALS}/{{goal_id:int}}", poster(save_goal), methods=["POST"]),
        Route(EXPORT, getter(export), methods=["GET"]),
        Route(WIPE, getter(wipe_page), methods=["GET"]),
        Route(WIPE, poster(ask_wipe), methods=["POST"]),
        Route(SUMMARY, getter(summary_page), methods=["GET"]),
        Route(SUMMARY, poster(save_summary), methods=["POST"]),
        Route(BUDGETS, getter(budgets_page), methods=["GET"]),
        Route(f"{BUDGETS}/edit", getter(budget_page), methods=["GET"]),
        Route(f"{BUDGETS}/edit", poster(save_budget), methods=["POST"]),
        Route("/", home, methods=["GET"]),
        Route("/login", login_page, methods=["GET"]),
        Route("/login", login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/tx/new", new_page, methods=["GET"]),
        Route("/tx/new", new_entry, methods=["POST"]),
        Route("/tx/{tx_id:int}", tx_page, methods=["GET"]),
        Route("/tx/{tx_id:int}", tx_action, methods=["POST"]),
        Route("/tx/{tx_id:int}/xoa", delete_page, methods=["GET"]),
    ]


@dataclass(frozen=True)
class Typed:
    """The Danh mục form as Son filled it in."""

    name: str
    icon: str  # "" = Mặc định

    @property
    def refused(self) -> Refused | None:
        known = not self.icon or self.icon in CHOSEN_ICONS
        return None if known else Refused(UNKNOWN_ICON, "icon")


@dataclass
class EntryForm:
    """The Nhập tay form as Son filled it in, with a message per field that needs fixing."""

    values: dict[str, str]
    today: str
    errors: dict[str, str] = field(default_factory=dict)


def read_entry_form(
    raw: dict[str, str], now: datetime, categories: list[str]
) -> tuple[EntryForm, NewEntry | None]:
    """Check the form with the bot's rules: its amount notation, any past day (keeping the time
    of day), a known Danh mục; Hoàn tiền needs the Danh mục it refunds."""
    today = now.astimezone(VIETNAM).date()
    keys = ("direction", "amount", "memo", "day", "category", "kind")
    form = EntryForm({k: raw.get(k, "").strip() for k in keys}, today.isoformat())
    v, errors = form.values, form.errors
    direction: Direction = "in" if v["direction"] == "in" else "out"
    v["direction"] = direction
    amount = bare_amount(v["amount"]) if v["amount"] else None
    if amount is None:
        errors["amount"] = "Nhập số tiền, ví dụ 45k, 2tr hoặc 45.000."
    elif amount <= 0:
        errors["amount"] = "Số tiền phải lớn hơn 0."
    if len(v["memo"]) > MEMO_LIMIT:
        errors["memo"] = f"Nội dung tối đa {MEMO_LIMIT} ký tự."
    try:
        day = date.fromisoformat(v["day"]) if v["day"] else today
    except ValueError:
        day = None
        errors["day"] = "Chọn một ngày."
    if day is not None and day > today:
        errors["day"] = "Không ghi được ngày trong tương lai."
    category = v["category"] or None
    if category is not None and category not in categories:
        errors["category"] = "Chọn một danh mục trong danh sách."
    choice: TxChange | None = None
    if direction == "out":
        choice = TxChange.CATEGORY if category else None
    elif v["kind"]:
        if v["kind"] not in MONEY_IN_CHOICES:
            errors["kind"] = "Chọn một loại trong danh sách."
        else:
            choice = TxChange(v["kind"])
            if choice is TxChange.REFUND and category is None and "category" not in errors:
                errors["category"] = "Hoàn tiền: chọn danh mục được hoàn."
    if errors or amount is None or day is None:
        return form, None
    occurred_at = now if day == today else at_day(day, now)
    keep_category = category if choice in (TxChange.CATEGORY, TxChange.REFUND) else None
    entry = NewEntry(direction, amount, v["memo"], occurred_at, choice, keep_category)
    return form, entry


def _back(value: str | None, default: str = "/?tab=tx") -> str:
    """Where to return after an action: a path on this app only (never another site)."""
    if (
        value
        and value.startswith("/")
        and not value.startswith("//")
        and "\\" not in value
        and value.isprintable()
    ):
        return value
    return default


def _jars_at(back: str) -> str:
    """The page Hũ, remembering where it was opened from."""
    return JARS_PAGE if back == "/" else f"{JARS_PAGE}?back={quote(back, safe='')}"


def _typed_amount(amount: int) -> str:
    """As Son could have typed it into a field; "" for nothing."""
    return format_vnd(amount).removesuffix("đ") if amount else ""


def _percent(text: str) -> int | None:
    """A whole percentage from 0 to 100, as typed ("55", "55%")."""
    digits = text.removesuffix("%").strip()
    whole = digits.isascii() and digits.isdigit() and len(digits) <= 3
    return int(digits) if whole and int(digits) <= 100 else None


def _shown_number(text: str) -> int:
    """A hidden number the page itself wrote; anything else counts as nothing shown."""
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 15 else 0


def _redirect(to: str, flash: str | None = None) -> Response:
    response = RedirectResponse(to, status_code=303)
    if flash:
        response.set_cookie(
            FLASH, quote(flash), max_age=60, path="/", secure=True, httponly=True, samesite="lax"
        )
    return response


def _flash(request: Request) -> str | None:
    raw = request.cookies.get(FLASH)
    return unquote(raw)[:300] if raw else None


def _shown_once(response: Response, flash: str | None) -> Response:
    if flash:
        response.delete_cookie(FLASH, path="/", secure=True, httponly=True, samesite="lax")
    return response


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
