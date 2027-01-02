"""
What a run may say in its log (26 Dec 2026).

On a GitHub runner the output carries counts only. The detail lives behind the dashboard key: findings in the
Complaints tab, held posts in the Held tab, every judged post in the Reviewed ledger, and each account's last sweep
and handle problem in the Targets panel.

Two layers:
  1. the callers print counts when `is_public()` (main._print_summary and the tools), and
  2. `install()` puts a filter on stdout and stderr that masks what slips through: links, @handles, picture names and
     every name registered with `register()`. A watched account reads as "account 12": the same account keeps one
     number inside a run, and the numbers mean nothing outside it.

On a computer (no GITHUB_ACTIONS) nothing changes: a local run still prints everything.

`seal` / `unseal` carry a list of links from one job to the next. GitHub prints a step's environment at the top of
its log, so a job output in clear is published however careful the script is.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List

_MIN_NAME = 2
# Words the log's own lines are made of. An account called one of these stays readable, because masking it would
# break the lines that the guide, the assistants and tools/platform_status.py read.
_KEEP = {"ok", "web", "posts", "post", "sweep", "order", "pushed", "skipped", "flagged", "errors", "error", "sheet",
         "insert", "new", "partial", "err", "account", "accounts", "public", "instagram", "facebook", "threads",
         "tiktok", "shopee", "link", "links", "handle", "handles", "run", "budget", "reviewer", "spend", "cost", "calls"}
_PLATS = "Instagram|Facebook|Threads|TikTok"

_numbers: Dict[str, int] = {}
_alias_of: Dict[str, str] = {}
_names_re = None

_URL = re.compile(r"\b(?:https?|wss?)://[^\s\"'<>|]+", re.I)
_BARE = re.compile(r"\b(?:www\.|m\.)?(?:instagram|facebook|threads|tiktok|shopee)\.(?:com|net|my|com\.my)/[^\s\"'<>|]+", re.I)
_KEEP_URL = re.compile(r"^https?://(?:docs\.|api\.)?github\.com/", re.I)
_PICTURE = re.compile(r"(?:[^\s\"'<>|]*[/\\])?[^\s\"'<>|/\\]+\.(?:png|jpe?g|webp)\b", re.I)
_AT = re.compile(r"(?<![\w.@/+-])@[A-Za-z0-9_][\w.\-]*")
_TAG = re.compile(r"\[(?!#|ads:)([^\[\]]{1,80}?)/(" + _PLATS + r")\]")


def is_public() -> bool:
    return os.environ.get("GITHUB_ACTIONS", "").lower() == "true"


def alias(name) -> str:
    """The number an account goes by in this run's log ('account 12')."""
    key = " ".join(str(name or "").split()).lower()
    if not key:
        return "account ?"
    if key not in _alias_of:
        _numbers[key] = len(_numbers) + 1
        _alias_of[key] = f"account {_numbers[key]}"
    return _alias_of[key]


_secrets: List[str] = []


def register_secret(value) -> None:
    """A key that must never be printed, in any shape of line, on a runner or a computer."""
    v = str(value or "").strip()
    if len(v) >= 8 and v not in _secrets:
        _secrets.append(v)


def scrub(text: str) -> str:
    for v in _secrets:
        text = text.replace(v, "***")
    return text


def register(name, *handles) -> str:
    """An account the run knows about. Its handles share the number of its name."""
    global _names_re
    label = alias(name)
    for h in handles:
        k = str(h or "").strip().lstrip("@").lower()
        if k:
            _alias_of.setdefault(k, label)
    _names_re = None
    return label


def register_brands(brands: Iterable[dict]) -> None:
    for b in brands or []:
        register(b.get("name"), *(b.get("handles") or {}).values())


def who(name) -> str:
    """A name for a log line: the name itself on a computer, its number on a runner."""
    return alias(name) if is_public() else str(name)


def _pattern():
    global _names_re
    if _names_re is None:
        words = [k for k in _alias_of if len(k) >= _MIN_NAME and k not in _KEEP and not k.isdigit()]
        words.sort(key=len, reverse=True)
        # Any run of spaces in the log matches a space in the name.
        body = "|".join(r"\s+".join(re.escape(p) for p in w.split()) for w in words)
        _names_re = re.compile(r"(?<![\w])(?:" + body + r")(?![\w])", re.I) if body else False
    return _names_re


def redact(text: str) -> str:
    if not text:
        return text
    text = scrub(text)
    text = _URL.sub(lambda m: m.group(0) if _KEEP_URL.match(m.group(0)) else "[link]", text)
    text = _BARE.sub("[link]", text)
    text = _PICTURE.sub("[picture]", text)
    text = _TAG.sub(lambda m: f"[{m.group(1) if re.fullmatch(r'account (?:[0-9]+|[?])', m.group(1)) else alias(m.group(1))}/{m.group(2)}]", text)
    pat = _pattern()
    if pat:
        text = pat.sub(lambda m: _alias_of.get(" ".join(m.group(0).split()).lower(), "account ?"), text)
    return _AT.sub("@[account]", text)


class _Redacting:
    """A text stream that masks whole lines. A line is held until it is complete, so a name cannot be split in two."""

    def __init__(self, stream):
        self._s = stream
        self._buf = ""

    def write(self, data) -> int:
        self._buf += str(data)
        cut = self._buf.rfind("\n")
        if cut >= 0:
            self._s.write(redact(self._buf[:cut + 1]))
            self._buf = self._buf[cut + 1:]
        return len(data)

    def writelines(self, lines) -> None:
        for x in lines:
            self.write(x)

    def flush(self) -> None:
        # A half line is kept back; close-of-process prints it through finish().
        self._s.flush()

    def finish(self) -> None:
        if self._buf:
            self._s.write(redact(self._buf))
            self._buf = ""
        self._s.flush()

    def __getattr__(self, k):
        return getattr(self._s, k)


_installed: List[_Redacting] = []


def install(force: bool = False) -> bool:
    """Mask stdout and stderr from here on. Does nothing on a computer unless forced (the tests)."""
    if _installed or not (force or is_public()):
        return bool(_installed)
    old = {id(sys.stdout): None, id(sys.stderr): None}
    for name in ("stdout", "stderr"):
        cur = getattr(sys, name)
        w = old[id(cur)] or _Redacting(cur)
        old[id(cur)] = w
        setattr(sys, name, w)
        if w not in _installed:
            _installed.append(w)
    # logging keeps the stream it was given at start-up: point it at the masked one.
    loggers = [logging.getLogger()] + [x for x in logging.Logger.manager.loggerDict.values() if isinstance(x, logging.Logger)]
    for lg in loggers:
        for h in lg.handlers:
            if isinstance(h, logging.StreamHandler) and old.get(id(getattr(h, "stream", None))):
                h.stream = old[id(h.stream)]
    import atexit
    atexit.register(finish)
    return True


def finish() -> None:
    for w in _installed:
        try:
            w.finish()
        except Exception:  # noqa: BLE001 - never fail a finished run over its last line
            pass


# --- a value handed from one job to the next ------------------------------------------------------------------
_SEALED = "sealed:"
_OPENSSL = ["-aes-256-cbc", "-pbkdf2", "-iter", "100000", "-md", "sha256", "-a", "-A", "-pass", "env:KKM_SEAL_KEY"]


def _openssl(args, data: str) -> str:
    key = os.environ.get("APPS_SCRIPT_API_TOKEN", "")
    if len(key) < 20:
        raise RuntimeError("APPS_SCRIPT_API_TOKEN is not set, so the links cannot be passed between the jobs")
    r = subprocess.run(["openssl", "enc", *args, *_OPENSSL], input=data.encode("utf-8"), capture_output=True,
                       env=dict(os.environ, KKM_SEAL_KEY=key), timeout=30)
    if r.returncode != 0:
        raise RuntimeError("openssl could not process the links: " + r.stderr.decode("utf-8", "replace").strip()[:120])
    return r.stdout.decode("utf-8")


def seal(text: str) -> str:
    """Encrypted with the scraper's own token (40 random characters), which both jobs already hold."""
    return _SEALED + _openssl(["-e", "-salt"], text).strip() if text else ""


def unseal(text: str) -> str:
    """The value back; one that was never sealed (typed by hand, a local run) is returned as it is."""
    text = (text or "").strip()
    return _openssl(["-d"], text[len(_SEALED):]) if text.startswith(_SEALED) else text
