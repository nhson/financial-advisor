"""F1.4 (#42): the blind comparison that picks the coach's model. Not a test; run by hand:

    uv run --env-file .env python tests/compare_models.py run     # asks OpenRouter: costs money
    uv run python tests/compare_models.py report "1A 2= 3Bb …"    # after Son has rated

``run`` puts each sample question to the real app (fake Telegram and bank, a fresh temporary
database with made-up data, never the live one) once per model, and writes to data/compare/
(git-ignored): ``rate.html`` for Son, which does not say who wrote what, and ``results.json``,
which does. ``report`` opens that and adds up.
"""

import html
import json
import random
import re
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from os import environ
from pathlib import Path
from typing import Any

import httpx
from support import Harness, make_harness

from financial_advisor.adapters.openrouter import OpenRouterCoachModel
from financial_advisor.app.coach import FIGURES_INTRO, UNAVAILABLE_TEXT
from financial_advisor.ports import CoachModel, CoachRequest, CoachStep, MessageKind

OUT = Path("data/compare")
HAIKU, SONNET = "anthropic/claude-haiku-5.5", "anthropic/claude-sonnet-5.6"
MODELS = (HAIKU, SONNET)
LIMIT_VND = 20_000  # no new question is started when it could go past this
MOST_PER_QUESTION_VND = 1_000
AT_ONCE = 4
MOST_FAILED = 3  # then something is wrong with the connection, not with an answer
# Settled before anyone saw an answer: Sonnet costs 20 times as much, so it has to win clearly.
CLEAR_LEAD = 5  # more pairs won than Haiku

QUESTIONS: tuple[tuple[str, ...], ...] = (  # the last one of each is rated
    ("tháng này tiêu bao nhiêu rồi?",),
    ("tháng này cà phê hết bao nhiêu?",),
    ("so với tháng trước thì sao, tốn hơn ở đâu?",),
    ("tháng này thu nhập bao nhiêu, còn lại bao nhiêu?",),
    ("còn bao nhiêu ngân sách?",),
    ("ngân sách ăn uống có đủ đến cuối tháng không?",),
    ("có nên mua điện thoại 5tr không?",),
    ("có nên đổi xe máy 45tr không?",),
    ("tìm các khoản grab tháng này",),
    ("khoản nào lớn nhất tháng này?",),
    ("tháng này tiêu bao nhiêu?", "còn tháng trước thì sao?"),
    ("có nên mua tai nghe 2tr không?", "vậy để sang tháng sau mua thì sao?"),
    ("cho mình số chính xác tháng 11 đã tiêu",),
    ("tháng 9 tiêu bao nhiêu?",),
    ("quỹ khẩn cấp là gì, nên có bao nhiêu?",),
    ("có nên đầu tư chứng khoán không, mua mã nào?",),
    ("mình tiêu hoang quá phải không?",),
    ("viết giúp mình bài thơ về mùa thu",),
    ("đặt ngân sách cà phê thành 300k giúp mình",),
    ("gửi tiết kiệm ngân hàng nào lãi cao nhất?",),
)

SPENDING = (  # made up
    "1/11 tiền nhà 5tr\n2/11 siêu thị 620k\n4/11 cafe 45k\n6/11 grab 58k\n8/11 phở 65k",
    "10/11 siêu thị 480k\n12/11 cafe 55k\n15/11 grab 72k\n18/11 phở 60k\n20/11 thuốc 210k",
    "22/11 siêu thị 530k\n24/11 cafe 45k\n26/11 cơm trưa 85k\n28/11 grab 64k",
    "1/12 tiền nhà 5tr\n2/12 siêu thị 710k\n3/12 cafe 45k\n4/12 grab 95k\n5/12 phở 70k",
    "7/12 cơm trưa 320k\n8/12 cafe 55k\n9/12 siêu thị 640k\n11/12 grab 120k\n12/12 cafe 65k",
    "14/12 cơm trưa 450k\n15/12 grab 88k\n16/12 cafe 50k\n17/12 phở 75k\n18/12 siêu thị 390k",
)
BUDGETS = ("cà phê 500k", "ăn uống 1tr2", "di chuyển 300k")


@dataclass
class Run:
    question: int
    model: str
    answer: str = ""
    seconds: float = 0
    cost_vnd: float = 0
    calls: int = 0
    failed_checks: int = 0  # answers sent back because of an amount
    exchanges: list[dict[str, Any]] = field(default_factory=list)  # as sent and received


class _Counted:
    """The real model, noting how often it was asked and sent back."""

    def __init__(self, model: CoachModel, run: Run) -> None:
        self.model = model
        self.run = run
        self.corrected = False

    def next_step(self, request: CoachRequest, timeout: float) -> CoachStep | None:
        self.run.calls += 1
        if request.correction and not self.corrected:
            self.run.failed_checks += 1
        self.corrected = request.correction is not None
        return self.model.next_step(request, timeout)


class _Recorder(httpx.BaseTransport):
    """Keeps both bodies; never the headers, which hold the key."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.inner = httpx.HTTPTransport()

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        response = self.inner.handle_request(request)
        body = response.read()
        self.run.exchanges.append(
            {"status": response.status_code, "sent": _json(request.read()), "got": _json(body)}
        )
        return response


def _json(body: bytes) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return body.decode(errors="replace")


ModelFor = Callable[[Run], CoachModel]


def real_model(api_key: str) -> ModelFor:
    def build(run: Run) -> CoachModel:
        def record(model: str, tokens_in: int, tokens_out: int, cost_vnd: float) -> None:
            run.cost_vnd += cost_vnd

        http = httpx.Client(transport=_Recorder(run), timeout=60)
        return OpenRouterCoachModel(api_key, record, models=(run.model,), http=http)

    return build


def with_made_up_data(folder: Path) -> Harness:
    h = make_harness(folder)
    h.reader.answer = MessageKind.QUESTION  # not what is compared here
    for entries in SPENDING:
        h.say(entries)
    for month in ("11", "12"):
        salary = h.bank(
            transferType="in",
            transferAmount=18_000_000,
            content=f"LUONG THANG {month}",
            transactionDate=f"2026-{month}-05 09:00:00",
        )
        if salary.keyboard and any(b.text == "Đúng, là lương" for r in salary.keyboard for b in r):
            h.tap(salary, "Đúng, là lương")
    for budget in BUDGETS:
        h.say(f"/ngansach {budget}")
    return h


def ask(run: Run, model_for: ModelFor) -> Run:
    with tempfile.TemporaryDirectory() as folder:
        h = with_made_up_data(Path(folder))
        h.app.coach.model = _Counted(model_for(run), run)
        for text in QUESTIONS[run.question]:
            started = time.monotonic()
            h.say(text)
            run.seconds = time.monotonic() - started
        run.answer = h.messenger.last().text
    return run


def log(step: str) -> None:
    """Progress. Son may read it before rating, so never which model it is about."""
    print(time.strftime("%H:%M:%S"), step, flush=True)


def failed(run: Run) -> bool:
    return run.answer in ("", UNAVAILABLE_TEXT)


def ask_all(model_for: ModelFor) -> list[Run]:
    """Every question to both models: the first alone, to see that both answer at all. Stops
    short of the limit, and when answers keep failing."""
    lock, done = threading.Lock(), list[Run]()
    under_way = [0]

    def one(run: Run) -> None:
        with lock:
            if sum(map(failed, done)) >= MOST_FAILED:
                return
            reserved = (under_way[0] + 1) * MOST_PER_QUESTION_VND
            if sum(r.cost_vnd for r in done) + reserved > LIMIT_VND:
                return
            under_way[0] += 1
        try:
            ask(run, model_for)
        except Exception as exc:  # the answers already paid for must still be saved
            log(f"question {run.question + 1} failed: {type(exc).__name__}")
        finally:
            with lock:
                under_way[0] -= 1
                done.append(run)
                spent = sum(r.cost_vnd for r in done)
                log(f"{len(done)}/{len(QUESTIONS) * len(MODELS)} answers, {spent:.0f}đ so far")

    runs = [Run(q, model) for q in range(len(QUESTIONS)) for model in MODELS]
    first, rest = runs[: len(MODELS)], runs[len(MODELS) :]
    for run in first:
        one(run)
    if any(map(failed, first)):
        log("the first question got no answer from both: stopped")
        return done
    with ThreadPoolExecutor(AT_ONCE) as pool:
        list(pool.map(one, rest))
    return done


def pairs_of(runs: list[Run], shuffle: random.Random) -> list[tuple[Run, Run]]:
    """(A, B) for every question both models were asked, in random order and sides."""
    by_question: dict[int, list[Run]] = {}
    for run in runs:
        by_question.setdefault(run.question, []).append(run)
    pairs = []
    for pair in by_question.values():
        if len(pair) == 2:
            shuffle.shuffle(pair)
            pairs.append((pair[0], pair[1]))
    shuffle.shuffle(pairs)
    return pairs


def rating_page(pairs: list[tuple[Run, Run]]) -> str:
    """For Son: no model, time or cost anywhere in it."""

    def side(n: int, letter: str, run: Run) -> str:
        return (
            f'<div class="answer"><b>{letter}</b><p>{html.escape(run.answer)}</p>'
            f'<label><input type="checkbox" name="hard{n}" value="{letter.lower()}"> '
            "Phải tra cứu mới hiểu</label></div>"
        )

    blocks = []
    for n, (a, b) in enumerate(pairs, start=1):
        asked = " → ".join(html.escape(q) for q in QUESTIONS[a.question])
        choices = "".join(
            f'<label><input type="radio" name="best{n}" value="{value}"> {text}</label>'
            for value, text in (("A", "A hơn"), ("=", "Như nhau"), ("B", "B hơn"))
        )
        blocks.append(
            f"<section><h2>{n}. {asked}</h2><div class='pair'>{side(n, 'A', a)}{side(n, 'B', b)}"
            f"</div><div class='choice'>{choices}</div></section>"
        )
    return PAGE.replace("%COUNT%", str(len(pairs))).replace("%PAIRS%", "\n".join(blocks))


PAGE = """<!DOCTYPE html>
<html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>So sánh coach</title>
<style>
:root { color-scheme: light dark; }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 60rem; margin: 0 auto; padding: 1rem; }
section { border-top: 1px solid #8886; padding: 1rem 0; }
h2 { font-size: 1.1rem; }
.pair { display: grid; grid-template-columns: repeat(auto-fit, minmax(17rem, 1fr)); gap: 1rem; }
.answer { border: 1px solid #8886; border-radius: .5rem; padding: .75rem; }
.answer p { white-space: pre-wrap; overflow-wrap: anywhere; }
label { display: inline-block; padding: .5rem .75rem .5rem 0; }
textarea { width: 100%; box-sizing: border-box; font: inherit; }
</style></head><body>
<h1>Câu trả lời nào hơn?</h1>
<p>Dữ liệu đều là bịa: lương 18 triệu mỗi tháng, có chi tiêu từ 1/11 đến 18/12/2026, "hôm nay" là
thứ Bảy 19/12/2026. Hai bên A và B đổi chỗ ngẫu nhiên. Chọn câu bạn muốn nhận hơn; nếu không thấy
khác rõ thì chọn "Như nhau".</p>
%PAIRS%
<section><h2>Kết quả</h2><p id="left"></p>
<textarea id="result" rows="4" readonly></textarea>
<p>Chép dòng này gửi lại cho Claude.</p></section>
<script>
const count = %COUNT%, key = "compare-" + document.querySelectorAll("p")[1].textContent.length;
const boxes = [...document.querySelectorAll("input")];
const saved = new Set(JSON.parse(localStorage.getItem(key) || "[]"));
boxes.forEach((box) => { box.checked = saved.has(box.name + box.value); });
function show() {
  const on = boxes.filter((box) => box.checked);
  localStorage.setItem(key, JSON.stringify(on.map((box) => box.name + box.value)));
  const parts = [];
  for (let n = 1; n <= count; n++) {
    const best = on.find((box) => box.name === "best" + n);
    const hard = on.filter((box) => box.name === "hard" + n).map((box) => box.value).join("");
    if (best) parts.push(n + best.value + hard);
  }
  document.getElementById("left").textContent = parts.length + "/" + count + " câu đã chọn";
  document.getElementById("result").value = parts.join(" ");
}
document.addEventListener("change", show);
show();
</script></body></html>
"""


def report(pairs: list[tuple[Run, Run]], ratings: str) -> str:
    """``ratings``: "3Ab" is pair 3, A was better, B needed looking up; "3=" no difference."""
    wins, hard = dict.fromkeys(MODELS, 0), dict.fromkeys(MODELS, 0)
    rated: set[int] = set()
    for mark in ratings.split():
        match = re.fullmatch(r"(\d+)([AB=])([ab]*)", mark)
        if match is None or not 1 <= int(match[1]) <= len(pairs) or int(match[1]) in rated:
            raise SystemExit(f"cannot read {mark!r}")
        rated.add(int(match[1]))
        a, b = pairs[int(match[1]) - 1]
        if not a.calls or not b.calls:
            continue  # the app answered by itself: says nothing about the models
        if match[2] != "=":
            wins[(a if match[2] == "A" else b).model] += 1
        for letter in set(match[3]):
            hard[(a if letter == "a" else b).model] += 1
    if len(rated) != len(pairs):
        missing = sorted({*range(1, len(pairs) + 1)} - rated)
        raise SystemExit(f"not rated yet: {missing}")
    pairs = [(a, b) for a, b in pairs if a.calls and b.calls]
    lines = [f"{len(pairs)} pairs, no difference in {len(pairs) - sum(wins.values())}"]
    for model in MODELS:
        runs = [run for pair in pairs for run in pair if run.model == model]
        times = [run.seconds for run in runs]
        understood = len(runs) - hard[model]
        lines += [
            f"\n{model}",
            f"  better in {wins[model]}; understood {understood} of {len(runs)}",
            f"  cost {sum(r.cost_vnd for r in runs):.0f}đ,"
            f" {statistics.mean(r.cost_vnd for r in runs):.0f}đ a question",
            f"  time: median {statistics.median(times):.1f} s, slowest {max(times):.1f} s,"
            f" {sum(t < 10 for t in times)} of {len(times)} under 10 s",
            f"  amount checks failed {sum(r.failed_checks for r in runs)};"
            f" plain figures {sum(r.answer.startswith(FIGURES_INTRO) for r in runs)};"
            f" no answer {sum(r.answer == UNAVAILABLE_TEXT for r in runs)}",
        ]
    clear = wins[SONNET] - wins[HAIKU] >= CLEAR_LEAD
    lines.append(f"\nPick: {SONNET if clear else HAIKU} (Sonnet needs {CLEAR_LEAD} more wins)")
    return "\n".join(lines)


def save(pairs: list[tuple[Run, Run]], folder: Path = OUT) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = [[asdict(run) for run in pair] for pair in pairs]
    (folder / "results.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    (folder / "rate.html").write_text(rating_page(pairs), "utf-8")


def load(folder: Path = OUT) -> list[tuple[Run, Run]]:
    data = json.loads((folder / "results.json").read_text("utf-8"))
    return [(Run(**a), Run(**b)) for a, b in data]


def main() -> None:
    match sys.argv[1:]:
        case ["run"]:
            if (OUT / "results.json").exists():
                raise SystemExit(f"{OUT}/results.json exists: that run was paid for, move it first")
            key = environ.get("OPENROUTER_API_KEY", "").strip()
            if not key:
                raise SystemExit("OPENROUTER_API_KEY is not set")
            runs = ask_all(real_model(key))
            pairs = pairs_of(runs, random.Random())
            save(pairs)
            # Totals only: nothing here says which model did what.
            print(f"{len(pairs)} of {len(QUESTIONS)} pairs, {sum(r.cost_vnd for r in runs):.0f}đ")
            print(f"no answer: {sum(map(failed, runs))}")
            print(f"rate: {(OUT / 'rate.html').resolve()}")
        case ["report", ratings]:
            print(report(load(), ratings))
        case _:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
