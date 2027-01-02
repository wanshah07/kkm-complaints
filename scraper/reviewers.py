"""
The AI reviewers saved in the dashboard's Admin panel (Wan, 2 Jan 2027: "allow me to add multiple API keys, model and
reasoning, make sure got feature fallback if primary ai fail").

Until now a run had two keys, both GitHub secrets. Both were refused from 27 Dec 2026 and every review failed for a week.
The Admin panel now keeps a list, in order: each entry has a name, a provider, a web address, a key, a model and a
reasoning level. A run reads the list once at the start (action reviewer_keys, machine token only) and asks the first
reviewer for each post; when that one cannot answer, the next one is asked.

What makes the chain move on, and for how long the failed reviewer is left alone:
  key refused, out of credit, model gone   the rest of the run
  rate limited, too slow, provider error   5 minutes, then it is tried again
  an answer that cannot be used            this post only; after 3 in a row, 5 minutes

When the list is empty, unreadable, or nobody on it answers, the GitHub keys are used as before. When they fail too the
post is neither filed nor ledgered (main.py, reviewer_failed), so a later run reviews it.

Keys never reach a log: each one is registered with public_log, and errors are reduced to a short reason before they are
stored or sent back to the dashboard.
"""
from __future__ import annotations

import logging
import re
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
    """Nobody on the list gave a usable answer."""


_list: List[Reviewer] = []
_board = model_fallback.Board()
_streak: Dict[str, int] = {}
_state: Dict[str, dict] = {}


def configure(rows: List[dict]) -> int:
    """Take the list as the dashboard sends it. Anything incomplete is left out."""
    global _list, _board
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


def ask(call: Callable[[Reviewer], T]) -> T:
    """call(reviewer) for each reviewer in order until one gives an answer. call() raises when the answer is unusable."""
    first: Optional[str] = None
    for r in list(_list):
        if _board.is_off(r.id):
            first = first or f"{r.name}: {_board.why.get(r.id, 'off')}"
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
                _board.mark(r.id, kind, why)
                _streak[r.id] = 0
            _note(r, False, why)
            first = first or f"{r.name}: {why}"
            log.warning("AI reviewer '%s' (%s) did not answer: %s%s", r.name, r.model, why,
                        "; left out for the rest of this run" if kind == "permanent" else "; trying the next one")
            continue
        _streak[r.id] = 0
        _note(r, True)
        if first:
            log.info("AI reviewer '%s' answered instead (%s)", r.name, first)
        return out
    raise AllDown(f"no AI reviewer on the list answered ({first or 'the list is empty'})")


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
