"""
The AI reviewers saved in the dashboard's Admin panel (Wan, 2 Jan 2027: "allow me to add multiple API keys, model and
reasoning, make sure got feature fallback if primary ai fail").

Until now a run had two keys, both GitHub secrets. Both were refused from 27 Dec 2026 and every review failed for a week.
The Admin panel now keeps a list, in order: each entry has a name, a provider, a web address, a key, a model and a
reasoning level. A run reads the list once at the start (action reviewer_keys, machine token only) and asks the first
reviewer for each post; when that one cannot answer, the next one is asked.

What makes the chain move on, and for how long the failed reviewer is left alone:
  key refused, out of credit, model gone   the rest of the run
  rate limited                             the time the service asks for, or 1 minute, longer each time it repeats (5 at most)
  too slow, provider error                 5 minutes, then it is tried again
  an answer that cannot be used            this post only; after 3 in a row, 5 minutes

When the list is empty, unreadable, or nobody on it answers, the GitHub keys are used as before. When they fail too the
post is neither filed nor ledgered (main.py, reviewer_failed), so a later run reviews it.

When nobody answers but one of them is only rate limited, the review waits for it (wait_for_one) instead of failing.
On 2 Jan 2027 a free model allowed about 16 reviews a minute; once it was rate limited and the second reviewer timed out, 139
posts that had taken 80 minutes to open were given up within one second. The waiting has a limit per run (WAIT_MINUTES).

Keys never reach a log: each one is registered with public_log, and errors are reduced to a short reason before they are
stored or sent back to the dashboard.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, TypeVar

import model_fallback
import public_log

log = logging.getLogger("kkm.reviewers")
T = TypeVar("T")

LEVELS = ("default", "off", "low", "medium", "high")
CALL_TIMEOUT = 180          # seconds for one request; a reasoning model on "high" needs more than a minute
UNUSABLE_LIMIT = 3
RATE_REST, REST_MAX = 60, model_fallback.TRANSIENT_SECONDS    # seconds
WAIT_MINUTES = 30           # all the waiting of one run together; config.yaml run.review_wait_minutes
WAIT_ROUNDS = 5             # and at most this many waits for one post

_CREDIT = re.compile(r"insufficient[_ ]?(user[_ ]?)?(quota|balance|credit|fund)|out of credit|credit balance|billing|payment required"
                     r"|exceeded your current quota|quota[_ ]?(is )?(exhausted|not enough)|not enough (credit|balance|quota)|arrears"
                     r"|余额|额度", re.I)


@dataclass
class Reviewer:
    id: str
    name: str
    kind: str                # 'openai' (any /chat/completions service) or 'anthropic'
    base_url: str
    model: str
    reasoning: str = "default"
    key: str = field(default="", repr=False)


class AllDown(RuntimeError):
    """Nobody on the list gave a usable answer. `resting`: at least one is only rate limited and will be back."""
    resting = False


_list: List[Reviewer] = []
_board = model_fallback.Board()
_streak: Dict[str, int] = {}
_state: Dict[str, dict] = {}
_rests: Dict[str, float] = {}        # the last rate-limit rest of each reviewer, for the next one to be longer
_busy: set = set()                   # resting for a rate limit: worth waiting for, a broken service is not
_lock = threading.Lock()
_wait_limit = WAIT_MINUTES * 60.0
_waited, _waited_to = 0.0, 0.0
_sleep = time.sleep


def set_wait(minutes) -> None:
    """How long one run may wait for resting reviewers, all waits together. 0 turns the waiting off."""
    global _wait_limit
    _wait_limit = max(0.0, float(minutes)) * 60


def configure(rows: List[dict]) -> int:
    """Take the list as the dashboard sends it. Anything incomplete is left out."""
    global _list, _board, _waited, _waited_to
    out = []
    for r in rows or []:
        key, model = str(r.get("key") or "").strip(), str(r.get("model") or "").strip()
        kind = str(r.get("kind") or "openai")
        if not key or not model or kind not in ("openai", "anthropic"):
            continue
        public_log.register_secret(key)
        level = str(r.get("reasoning") or "default").lower()
        out.append(Reviewer(id=str(r.get("id") or len(out)), name=str(r.get("name") or model), kind=kind,
                            base_url=str(r.get("baseUrl") or "").strip(), model=model,
                            reasoning=level if level in LEVELS else "default", key=key))
    _list, _board = out, model_fallback.Board()
    _streak.clear()
    _state.clear()
    _rests.clear()
    _busy.clear()
    _waited = _waited_to = 0.0
    return len(out)


def load(client) -> int:
    """Read the list from the dashboard. Never fails a run: without it the GitHub keys are used, as before."""
    try:
        n = configure(client._post({"action": "reviewer_keys"}, retries=2).get("reviewers") or [])
    except Exception as e:  # noqa: BLE001
        log.warning("the AI reviewer list could not be read (%s); using the keys saved in GitHub", str(e)[:160])
        return configure([])
    log.info("AI reviewers from the Admin panel: %d%s", n, "" if n else "; using the keys saved in GitHub")
    return n


def active() -> List[Reviewer]:
    return list(_list)


def why_down(exc: BaseException) -> tuple:
    """(how long to leave it alone: 'permanent' | 'transient' | None, the reason in plain words)."""
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    msg = str(exc or "")
    if status == 402 or (isinstance(status, int) and status >= 400 and _CREDIT.search(msg)):
        return "permanent", "out of credit"
    if status == 401:
        return "permanent", "key refused"
    off = model_fallback.is_off(exc)
    if off == "permanent":
        return "permanent", "model not available"
    if status == 403:
        return "permanent", "key refused"
    if off == "transient":
        if status == 429:
            return "transient", "rate limited"
        return "transient", "provider error" if isinstance(status, int) and status >= 500 else "too slow or no answer"
    if isinstance(status, int):
        return None, f"request refused ({status})"
    return None, "answer could not be used"


def _note(r: Reviewer, ok: bool, why: str = "") -> None:
    _state[r.id] = {"id": r.id, "ok": ok, "why": why, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def _retry_after(exc: BaseException) -> Optional[float]:
    """Seconds the service asked us to stay away, when it says so in plain seconds."""
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    try:
        secs = float(headers.get("retry-after"))
    except (TypeError, ValueError, AttributeError):
        return None
    return secs if secs > 0 else None


def _rest(r: Reviewer, exc: BaseException, kind: str, why: str) -> None:
    """Leave a reviewer alone for a while. Calls run side by side, so one limit is often reported by several at once:
    only the first report counts."""
    with _lock:
        if kind == "permanent":
            _busy.discard(r.id)
            _board.mark(r.id, kind, why)
        elif not _board.is_off(r.id):
            secs = float(model_fallback.TRANSIENT_SECONDS)
            _busy.discard(r.id)
            if why == "rate limited":
                _busy.add(r.id)
                last = _rests.get(r.id)
                secs = min(REST_MAX, _retry_after(exc) or (last * 2 if last else RATE_REST))
                _rests[r.id] = secs
            _board.mark(r.id, kind, why, secs)


def wait_for_one() -> bool:
    """Wait until the first rate-limited reviewer may be asked again. False when there is none or the run has waited enough."""
    global _waited, _waited_to
    with _lock:
        now = _board.clock()
        back = [_board.off_until.get(r.id, 0) for r in _list if r.id in _busy]
        if not back:
            return False
        until = min(back)
        if until <= now:
            return True
        # Reviews run side by side and wait for the same moment: that time counts once.
        cost = max(0.0, until - max(now, _waited_to))
        if _waited + cost > _wait_limit:
            return False
        if cost:
            log.info("no AI reviewer is free; waiting %.0f s for the first rate limit to end", until - now)
        _waited, _waited_to = _waited + cost, max(_waited_to, until)
    _sleep(until - now + 0.1)
    return True


def ask(call: Callable[[Reviewer], T]) -> T:
    """call(reviewer) for each reviewer in order until one gives an answer. call() raises when the answer is unusable."""
    first: Optional[str] = None
    resting = False
    for r in list(_list):
        if _board.is_off(r.id):
            first = first or f"{r.name}: {_board.why.get(r.id, 'off')}"
            resting = resting or r.id in _busy
            continue
        try:
            out = call(r)
        except Exception as e:  # noqa: BLE001 - any failure of one reviewer hands over to the next
            kind, why = why_down(e)
            if kind is None:
                _streak[r.id] = _streak.get(r.id, 0) + 1
                if _streak[r.id] >= UNUSABLE_LIMIT:
                    kind = "transient"
            if kind:
                _rest(r, e, kind, why)
                _streak[r.id] = 0
                resting = resting or r.id in _busy
            _note(r, False, why)
            first = first or f"{r.name}: {why}"
            log.warning("AI reviewer '%s' (%s) did not answer: %s%s", r.name, r.model, why,
                        "; left out for the rest of this run" if kind == "permanent" else "; trying the next one")
            continue
        _streak[r.id] = 0
        if not _board.is_off(r.id):        # an answer that was already under way when the limit hit proves nothing
            _rests.pop(r.id, None)
        _note(r, True)
        if first:
            log.info("AI reviewer '%s' answered instead (%s)", r.name, first)
        return out
    down = AllDown(f"no AI reviewer on the list answered ({first or 'the list is empty'})")
    down.resting = resting
    raise down


def report(client) -> None:
    """Tell the dashboard which reviewers worked, for the dots in the Admin panel. Never fails a run."""
    if not _state or client is None:
        return
    try:
        client._post({"action": "reviewer_report", "states": list(_state.values())}, retries=2)
    except Exception as e:  # noqa: BLE001
        log.warning("could not send the AI reviewers' status to the dashboard (%s)", str(e)[:160])


# --- what each provider calls "reasoning" ------------------------------------------------------------------------
def openai_extras(level: str, model: str) -> dict:
    """Request fields for an OpenAI-compatible service. 'default' sends nothing: the service decides."""
    if level in ("low", "medium", "high"):
        return {"reasoning_effort": level}
    if level == "off":
        # DeepSeek turns thinking off with its own field; the others that can, take "none".
        return {"extra_body": {"thinking": {"type": "disabled"}}} if "deepseek" in model.lower() else {"reasoning_effort": "none"}
    return {}


def claude_plans(level: str) -> List[dict]:
    """
    Request fields for Claude, best first. Models differ: Haiku 4.5 takes no effort at all, and the newest Opus and
    Sonnet cannot turn thinking off. A plan the model refuses (HTTP 400) is replaced by the next; the last one is plain.
    """
    if level in ("low", "medium", "high"):
        return [{"effort": level, "thinking": {"type": "adaptive"}}, {"effort": level}, {}]
    if level == "off":
        return [{"thinking": {"type": "disabled"}}, {"effort": "low"}, {}]
    return [{}]
