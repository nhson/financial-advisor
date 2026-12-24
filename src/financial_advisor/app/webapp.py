"""The web app's routes (F11, ADR 0003): login by one-time link, four tabs (S1), managing
transactions (S2): a page per transaction, its actions and the Nhập tay form; and settings (S3).

Server-rendered HTML; every view is a plain link (state in the query string), so the back button
and deep links work and no JavaScript is needed. Every change is a POST form carrying the session's
CSRF token, answered with a redirect back to where Son was and a one-line confirmation (a cookie
read once). Only the main instance serves it.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode

from jinja2 import Environment, PackageLoader, select_autoescape
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from financial_advisor.app import webread
from financial_advisor.app.service import (
    CHANGES,
    DELETE_INTRO,
    DELETE_KEEPS,
    DELETE_LOSES,
    App,
    NewEntry,
    TxChange,
)
from financial_advisor.app.websessions import SESSION_LIFETIME, Session
from financial_advisor.domain.budgets import month_label, month_of, read_amount
from financial_advisor.domain.entry import at_day, bare_amount
from financial_advisor.domain.ledger import KIND_LABELS, VIETNAM, Direction
from financial_advisor.domain.money import format_signed, format_vnd
from financial_advisor.domain.webmath import PRESETS, compact_vnd

COOKIE = "fa_session"
FLASH = "fa_flash"  # the one-line confirmation after a change, shown once
LEARNED = " · lần sau mình nhớ"
UNCLASSIFIED = " (chưa phân loại được, chọn danh mục bên dưới)"
NOT_FOUND = "Không tìm thấy giao dịch"
NO_CATEGORY = "Không tìm thấy danh mục"
SETTINGS = "/?tab=settings"
BUDGETS = "/settings/budgets"
SUMMARY = "/settings/summary"
EXPORT = "/settings/export.csv"
WIPE = "/settings/delete"
DELETE_ASKED = "Đã gửi. Mở Telegram và gõ XOÁ trong 5 phút tới."
DELETE_NOT_ASKED = "Chưa gửi được tin tới Telegram nên chưa có gì bị xoá. Thử lại sau nhé."
SUMMARY_KINDS = {"daily": "Hàng ngày", "weekly": "Hàng tuần (Chủ nhật)", "off": "Tắt"}
UNREADABLE_AMOUNT = "Mình chưa đọc được số tiền. Ví dụ: 3tr hoặc 500k."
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
_env.globals.update(
    ICONS=ICONS, NAV_ICONS=NAV_ICONS, TABS=TABS, PRESETS=PRESETS, MONEY_IN=MONEY_IN_CHOICES
)
_env.filters["urlq"] = lambda value: quote(str(value), safe="")


Endpoint = Callable[[Request], Awaitable[Response]]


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
        return _shown_once(_html(f"{tab}.html", **values), flash)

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
        values.update(flash=flash, categories=app.categories(), dup=app.possible_duplicate(tx_id))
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
        if app.transaction(tx_id) is None:
            return _html("notfound.html", status=404, back=back, message=NOT_FOUND)
        action = form.get("action", "")
        if action == "delete":
            gone = app.delete_manual_entry(tx_id)
            if gone is None:  # a bank transaction: refused, nothing changes
                return _redirect(f"/tx/{tx_id}?back={quote(back, safe='')}")
            app.log_web_edit()
            return _redirect(back, gone)
        try:
            change = TxChange(action)
        except ValueError:
            change = None
        changed = (
            app.change_transaction(tx_id, change, form.get("category") or None) if change else None
        )
        if changed is None:
            return _redirect(f"/tx/{tx_id}?back={quote(back, safe='')}")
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
        return _html("new.html", f=form, back=back, csrf=session.csrf, categories=app.categories())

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
        categories = app.categories()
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

    def poster(act: Callable[[dict[str, str], Session], Response]) -> Endpoint:
        """A change that needs a session and its CSRF token."""

        def checked(request: Request, form: dict[str, str]) -> Response:
            _, session = current_session(request)
            if session is None:
                return _refused()
            if not app.web.csrf_ok(session, form.get("csrf") or None):
                return HTMLResponse("Forbidden", status_code=403)
            return act(form, session)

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

    def save_budget(form: dict[str, str], session: Session) -> Response:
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

    def save_summary(form: dict[str, str], session: Session) -> Response:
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

    def ask_wipe(form: dict[str, str], session: Session) -> Response:
        """Only asks: the data goes when Son types XOÁ in Telegram, never from here."""
        back = _back(form.get("back"), SETTINGS)
        if not app.request_delete():
            return wipe_form(back, session, DELETE_NOT_ASKED)
        return _redirect(back, DELETE_ASKED)

    return [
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
