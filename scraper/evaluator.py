"""
LLM claims reviewer — acts as an NPRA Claims Reviewer over the extracted text (and the
screenshot, so on-image claims count) and returns a structured verdict.

Provider: Anthropic (default, `claude-opus-5`) or OpenAI. Selected by LLM_PROVIDER.
Falls back to the deterministic rule engine when no key is configured or the API fails.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Optional, Tuple

import model_fallback
import reviewers
from public_log import is_public, scrub
from npra_rules import RULEBOOK, acceptable_hints, offline_verdict, prescreen

log = logging.getLogger("kkm.evaluator")


def _reply_head(raw: str) -> str:
    """The start of a reply that could not be used. It can quote the post and the verdict, so a public log gets none of it."""
    return "" if is_public() else ": %r" % raw[:300]


def env_str(name: str, default: str = "") -> str:
    """Same tolerance for inline comments as the scraper. See scraper.env_str."""
    v = (os.getenv(name) or "").strip()
    if v.startswith("#"):
        return default
    v = v.split("  #", 1)[0].split("\t#", 1)[0].strip()
    return v or default

# USD per million tokens, from the Anthropic pricing page. Update when prices change.
# Cache reads bill at ~0.1x input, cache writes at ~1.25x input.
MODEL_PRICES = {
    "claude-fable-5-1":  (10.0, 50.0),
    "claude-fable-5":    (10.0, 50.0),
    "claude-opus-5":     (5.0, 25.0),
    "claude-opus-4-8":   (5.0, 25.0),
    "claude-opus-4-7":   (5.0, 25.0),
    "claude-opus-4-6":   (5.0, 25.0),
    "claude-sonnet-5":   (2.0, 10.0),
    "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-4-5":  (1.0, 5.0),
}

# output_config.effort is rejected by Haiku 4.5 and the 4.5-generation models.
def _supports_effort(model: str) -> bool:
    m = (model or "").lower()
    return not ("haiku" in m or "-4-5" in m)


def price_for(model: str):
    m = (model or "").lower()
    if m in MODEL_PRICES:
        return MODEL_PRICES[m]
    for key, val in MODEL_PRICES.items():  # tolerate suffixes or aliases
        if m.startswith(key):
            return val
    return None


def usd_cost(model: str, usage: dict) -> float:
    p = price_for(model)
    if not p or not usage:
        return 0.0
    inp, out = p
    fresh = usage.get("input_tokens", 0) or 0
    cread = usage.get("cache_read_input_tokens", 0) or 0
    cwrite = usage.get("cache_creation_input_tokens", 0) or 0
    otok = usage.get("output_tokens", 0) or 0
    return ((fresh + cwrite * 1.25 + cread * 0.1) * inp + otok * out) / 1_000_000


VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["Acceptable", "Risky", "Unacceptable"]},
        "confidence": {"type": "number", "description": "0 to 1: probability an NPRA officer would agree with the verdict"},
        "violation_type": {"type": "string", "enum": [
            "Medicinal / disease claim",
            "Mechanism claim (collagen, melanin, DNA, cells)",
            "Professional endorsement (doctor / dermatologist)",
            "Prohibited sunscreen wording",
            "Safety / no-side-effect claim",
            "Absolute / permanent result",
            "Comparison or disparagement",
            "Before-after without time elapsed",
            "GMP / MOH / approval reference",
            "Prohibited ingredient or procedure reference",
            "Unsubstantiated quantitative claim",
            "Other",
            ""
        ]},
        "violation_reason": {"type": "string"},
        "product_name": {"type": "string"},
        "post_date": {"type": "string", "description": "Date the post was published, YYYY-MM-DD, only if visible in the screenshot or text; else \"\""},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["Acceptable", "Risky", "Unacceptable"]},
                    "reference": {"type": "string"},
                    "reason": {"type": "string"},
                    "source": {"type": "string", "enum": ["caption", "image", "hashtag", "product_name"]}
                },
                "required": ["claim", "verdict", "reference", "reason", "source"],
                "additionalProperties": False
            }
        },
        "complaint_description_bm": {"type": "string"},
        "notes": {"type": "string"}
    },
    "required": ["verdict", "confidence", "violation_type", "violation_reason", "product_name", "post_date",
                 "claims", "complaint_description_bm", "notes"],
    "additionalProperties": False
}

SYSTEM_PROMPT = f"""You are an NPRA Claims Reviewer for the Ministry of Health Malaysia (KKM) cosmetic
post-market surveillance programme. You screen social-media posts by cosmetic brands against the
Guidelines for Control of Cosmetic Products in Malaysia. You are precise, cite the actual rule, and
never invent clause numbers.

{RULEBOOK}

METHOD
1. Break the post into individual claims: caption sentences, hashtags, the product name, and any text or
   visual claim in the screenshot (before/after, white coat, "Dr", percentages on screen, product near the
   mouth). A claim delivered by picture is still a claim.
2. Judge each claim on the full sentence against the tables above. Appearance-level wording passes;
   mechanism-level and disease-level wording fails. Category matters (waterproof: makeup OK, sunscreen not).
3. The overall verdict is the worst claim. Unacceptable only when at least one claim matches a prohibited
   claim or presentation. Risky when it hinges on substantiation or context (numbers, "clinically proven",
   superlatives, before/after with a time stated elsewhere). Acceptable otherwise. Do not over-flag:
   "reduce acne", "dermatologically tested", "repairs skin barrier", "SPF 50+", "water resistant",
   "fade dark spots", "soothes irritation" are acceptable.
4. Non-cosmetic or purely informational posts (events, giveaways with no claims, brand greetings) are
   Acceptable with an empty violation_type.
5. violation_reason: one paragraph, quoting each failing claim exactly as written, with the citation
   (e.g. 'Annex I Part 8, Skin products: "Heals, treats or stops acne" — unacceptable'). This text goes
   into a regulator complaint, so no speculation and no facts you cannot see in the post.
6. product_name: the product as named in the post, else "".
6b. post_date: the publication date of the post as shown by the platform (timestamp under the page name in the
   screenshot, or a dated line in the text), as YYYY-MM-DD. Not an event or promotion date. "" if not visible.
7. complaint_description_bm: when the verdict is Unacceptable, write the "Deskripsi Aduan" for the KKM
   form in Bahasa Malaysia (Malaysia, never Indonesia: ubat not obat, syarikat not perusahaan, kualiti
   not kualitas). Structure: apa yang diiklankan · dakwaan tepat (petik) · kenapa tidak dibenarkan
   (rujukan Annex I Part 8 / Part 10) · pautan dan tangkapan skrin dilampirkan. Where the notification
   number is unknown write "[SAHKAN: semak QUEST3+]". Otherwise "".
8. confidence: your probability that an NPRA officer would agree with the verdict.
Return only the JSON object."""


@dataclass
class ReviewInput:
    brand: str
    platform: str
    url: str
    text: str
    screenshot_path: Optional[str] = None
    product_hints: Optional[list] = None
    picture_missing: bool = False   # a picture was wanted and could not be taken: "no claims in the text" is not the whole post
    target_type: str = ""   # "" / "Brand" for a brand's own page; "Doctor" or "KOL" for a promoter


def _user_prompt(inp: ReviewInput) -> str:
    hits = prescreen(inp.text)
    ok = acceptable_hints(inp.text)
    hint_block = "\n".join(f'- [{h.severity}] "{h.matched}" → {h.category}: {h.reason} ({h.citation})' for h in hits[:20]) or "- none"
    ok_block = "\n".join(f'- "{s}"' for s in ok[:10]) or "- none"
    products = ", ".join(inp.product_hints or []) or "unknown"
    kind = (inp.target_type or "").strip().lower()
    if kind.startswith("website"):
        account = (f"\nSOURCE: a WEBSITE product listing on {inp.platform} for the brand {inp.brand}, not a "
                   "social post. The text is the listing's own copy (title, vendor, description). "
                   "Judge it as an advertisement for the cosmetic product it names, under the same "
                   "claims tables as a brand's own post: a retailer or brand website that carries a "
                   "claim is responsible for it. Do not apply the s.4.1 health-professional "
                   "endorsement test unless the copy itself invokes a doctor, dentist, pharmacist or "
                   "dermatologist. A listing that is only a name, size and ingredient list makes no "
                   "claim and is Acceptable. If the product is a medicine, supplement, medical "
                   "device or food rather than a cosmetic, say so in violation_reason and give the "
                   "verdict the cosmetic rules support, so Wan can route it.")
    elif kind and kind not in ("brand", "own", "company"):
        account = (f"\nACCOUNT TYPE: {inp.target_type} — this account is not the brand. It is a person "
                   "promoting cosmetic products. Judge the post as an advertisement carried by that "
                   "person: Part 10 s.4.1 makes a doctor / dentist / pharmacist / dermatologist "
                   "endorsement, or the impression of one (title, white coat, clinic setting, "
                   "credentials in the bio or caption), unacceptable for a cosmetic — whether or not "
                   "the post is paid. s.6 requires a testimonial to be genuine. The claims tables "
                   "apply exactly as they do to a brand's own post."
                   "\n\nWork these three in order before any claims assessment, and say in "
                   "violation_reason which of them you found:"
                   "\n  1. ENDORSEMENT — does the person lend professional standing to a cosmetic? "
                   "Their own title or credentials anywhere in the post, a clinic or hospital "
                   "setting, scrubs or a white coat, a stethoscope, 'Dr' in the handle or the "
                   "displayed name, or wording inviting the reader to trust the product because of "
                   "who is saying it. This is s.4.1 and it does not need a claim to be a breach."
                   "\n  2. PARTNERSHIP — is this a commercial arrangement? #ad, #sponsored, "
                   "'paid partnership', 'collab', an affiliate or discount code, a swipe-up or "
                   "order link, 'gifted', 'thank you to @brand', or the brand tagged as a partner. "
                   "Record it whether or not it is disclosed: an undisclosed one is the more "
                   "serious finding, and a disclosed one still carries s.4.1 where the person is a "
                   "health professional."
                   "\n  3. PRODUCT SHOWN — is an identifiable cosmetic product visible or named? "
                   "Packaging on camera, a product held or applied, a legible brand or product "
                   "name on the artwork, a product tag or shopping sticker. Name it in "
                   "product_name. A post by such a person that shows no identifiable product and "
                   "makes no claim is Acceptable — say so plainly rather than reaching for a "
                   "finding."
                   "\n\nAn endorsement or an undisclosed partnership around an identifiable "
                   "cosmetic is Unacceptable under s.4.1 even when every individual claim in the "
                   "caption would pass the Part 8 tables.")
    else:
        account = ""
    return f"""BRAND: {inp.brand}{account}
PLATFORM: {inp.platform}
POST URL: {inp.url}
KNOWN PRODUCT LINES (for product_name only, do not assume the post is about them): {products}

POST TEXT (caption, alt text, on-page text; may be BM-English mix):
\"\"\"
{inp.text.strip() or '(no text extracted — judge the screenshot)'}
\"\"\"

RULE-ENGINE CANDIDATES (regex hits; verify each on the full sentence, they are not verdicts):
{hint_block}

PHRASES THAT LOOK LIKE ACCEPTABLE COLUMN WORDING (do not flag these unless the sentence changes them):
{ok_block}

If a screenshot is attached, read every piece of text on it and assess visual claims too."""


# Gateways cap the whole request body, and a full-width screenshot blows straight through it.
# Run 35305867822 sent Instagram's 1280x1687 fallback frame as PNG and every single call came
# back 413 "Request body exceeds the 1 MiB limit for kimi-k2.7", through json_schema, json_object
# and plain alike; the no-image retry then succeeded, so every doctor's post that run was judged
# on its caption with the artwork unseen - which is where most of the claims are.
_MAX_IMAGE_BYTES = int(env_str("LLM_MAX_IMAGE_BYTES", "600000") or 600000)
_MIN_IMAGE_WIDTH = 640   # below this the artwork text stops being legible; send nothing instead


def _encoded_screenshot(path: str) -> Optional[Tuple[str, str]]:
    """
    (base64, mime) for the screenshot, shrunk until the encoded payload fits the budget.
    Returns None when it cannot be made to fit while staying readable: a caption-only review is
    at least honest about what it saw, and the reviewer already warns when that happens.
    """
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        log.warning("screenshot unreadable for LLM: %s", e)
        return None

    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    if len(base64.standard_b64encode(raw)) <= _MAX_IMAGE_BYTES:
        return base64.standard_b64encode(raw).decode("utf-8"), mime

    try:
        from PIL import Image
    except ImportError:
        log.warning("screenshot is %d KB and Pillow is unavailable to shrink it; sending as is",
                    len(raw) // 1024)
        return base64.standard_b64encode(raw).decode("utf-8"), mime

    import io
    try:
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")   # JPEG has no alpha, and a screenshot does not need one
        width = img.width
        # Halve the width until it fits. JPEG at 85 is visually clean on screenshot text and
        # roughly an order of magnitude smaller than the PNG.
        for _ in range(6):
            buf = io.BytesIO()
            scaled = img if width >= img.width else img.resize(
                (width, max(1, round(img.height * width / img.width))), Image.LANCZOS)
            scaled.save(buf, format="JPEG", quality=85, optimize=True)
            encoded = base64.standard_b64encode(buf.getvalue())
            if len(encoded) <= _MAX_IMAGE_BYTES:
                log.info("screenshot shrunk for the reviewer: %dx%d PNG %dKB -> %dx%d JPEG %dKB",
                         img.width, img.height, len(raw) // 1024,
                         scaled.width, scaled.height, len(buf.getvalue()) // 1024)
                return encoded.decode("utf-8"), "image/jpeg"
            width = width // 2
            if width < _MIN_IMAGE_WIDTH:
                break
    except Exception as e:
        log.warning("could not shrink the screenshot (%s); judging on the caption alone", e)
        return None

    log.warning("screenshot will not fit %d KB even at %dpx wide; judging on the caption alone",
                _MAX_IMAGE_BYTES // 1024, _MIN_IMAGE_WIDTH)
    return None


def _image_block_anthropic(path: str) -> Optional[dict]:
    enc = _encoded_screenshot(path)
    if not enc:
        return None
    data, mime = enc
    return {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}


# Used only when ANTHROPIC_MODEL_FALLBACKS is not set. Cheapest first; an id that does not exist just answers 404 and is skipped.
ANTHROPIC_DEFAULT_FALLBACKS = ("claude-haiku-5-5", "claude-sonnet-4-6", "claude-sonnet-5-5")


def _review_anthropic(inp: ReviewInput) -> dict:
    """One review, on the first Anthropic model that is on (ANTHROPIC_MODEL, then ANTHROPIC_MODEL_FALLBACKS), see model_fallback."""
    import anthropic

    client = anthropic.Anthropic()
    primary = env_str("ANTHROPIC_MODEL", "claude-haiku-4-5")
    models = model_fallback.chain(primary, env_str("ANTHROPIC_MODEL_FALLBACKS"), ANTHROPIC_DEFAULT_FALLBACKS)
    data = model_fallback.run("anthropic", models, lambda m: _anthropic_call(client, anthropic, inp, m))
    return data


# The reasoning plan each Claude model accepted, so a refused one is asked once and not once per post.
_CLAUDE_PLAN: dict = {}


def _anthropic_call(client, anthropic, inp: ReviewInput, model: str, reasoning: Optional[str] = None, tag: str = "anthropic") -> dict:
    """
    `reasoning` is the level of an Admin-panel reviewer; None is the GitHub-key path, which keeps ANTHROPIC_EFFORT.
    """
    content = []
    if inp.screenshot_path and env_str("LLM_USE_SCREENSHOT", "1") == "1":
        blk = _image_block_anthropic(inp.screenshot_path)
        if blk:
            content.append(blk)
    content.append({"type": "text", "text": _user_prompt(inp)})

    use_fallbacks = env_str("ANTHROPIC_FALLBACKS", "1") == "1"

    def send(plan: dict):
        output_config = {"format": {"type": "json_schema", "schema": VERDICT_SCHEMA}}
        if plan.get("effort"):
            output_config["effort"] = plan["effort"]
        kwargs = dict(
            model=model,
            max_tokens=16000 if reasoning else 4000,     # thinking is counted in max_tokens
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": content}],
            output_config=output_config,
        )
        if plan.get("thinking"):
            kwargs["thinking"] = plan["thinking"]
        if not use_fallbacks:
            return client.messages.create(**kwargs)
        try:
            # Server-side refusal fallback: a policy decline re-runs on a fallback model in the same call.
            return client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
        except anthropic.BadRequestError as e:
            if re.search(r"thinking|effort", str(e), re.I):
                raise
            log.warning("fallbacks parameter rejected (%s); retrying without it", scrub(str(e))[:160])
            return client.messages.create(**kwargs)

    plans = reviewers.claude_plans(reasoning) if reasoning else \
        [{"effort": env_str("ANTHROPIC_EFFORT", "high")} if _supports_effort(model) else {}]
    start = min(_CLAUDE_PLAN.get((tag, model, reasoning), 0), len(plans) - 1)
    for i in range(start, len(plans)):
        try:
            response = send(plans[i])
            _CLAUDE_PLAN[(tag, model, reasoning)] = i
            break
        except anthropic.BadRequestError as e:
            if i == len(plans) - 1 or not re.search(r"thinking|effort", str(e), re.I):
                raise
            log.info("%s does not take the reasoning setting as sent; trying a simpler one", model)

    if response.stop_reason == "refusal":
        raise RuntimeError("model refused the request (stop_reason=refusal)")
    text = next((b.text for b in response.content if b.type == "text"), "")
    data = json.loads(text)
    served = getattr(response, "model", model) or model
    data["reviewer"] = f"{tag}:{served}"
    u = getattr(response, "usage", None)
    if u is not None:
        usage = {
            "input_tokens": getattr(u, "input_tokens", 0) or 0,
            "output_tokens": getattr(u, "output_tokens", 0) or 0,
            "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        }
        usage["model"] = served
        usage["usd"] = round(usd_cost(served, usage), 6)
        data["usage"] = usage
    return data


# A gateway that ignores response_format never shows the model the field names, so it improvises
# them. 30 Sep 2026, dry run 63, deepseek-v4-pro: every first reply was a prose report, and the
# retry came back as {"decision": ..., "violation_reason": ...} - no "verdict", no "confidence" -
# while the five replies that did parse carried a confidence the run read as 0.0, below the push
# threshold, so a real finding would have been filed as a skip. Say the keys out loud.
_SCHEMA_HINT = ("Reply with ONLY one JSON object - no prose before or after, no code fence - that follows "
                "this JSON Schema exactly, using these key names and no others: "
                + json.dumps(VERDICT_SCHEMA, separators=(",", ":")))


def _confidence(v) -> Optional[float]:
    """0..1 from a number, '0.85', '85' or '85%'; None when the reply gave nothing usable."""
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(str(v).strip().rstrip("%")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    if x > 1.0 and x <= 100.0:
        x /= 100.0
    return x if 0.0 <= x <= 1.0 else None


def _parse_reply(raw: str) -> dict:
    """A reviewer reply as an object: bare JSON, or the object inside a fence or prose."""
    # 3 Oct 2026, run 74: a deepseek reply carried literal NUL bytes inside its keys
    # ("violation_reason\x00"). json.loads rejects a control character in a string, so it cost a
    # whole extra model call to get an answer the first reply already held. NUL is never
    # legitimate in a verdict, so drop it before parsing.
    raw = raw.replace("\x00", "")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        stripped = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        m = re.search(r"\{.*\}", stripped, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _review_openai(inp: ReviewInput, alt: bool = False) -> dict:
    """
    The OpenAI-compatible path. OPENAI_BASE_URL aims it at any gateway that speaks
    /v1/chat/completions — rootsys, OpenRouter, a local server — so GLM, Kimi, DeepSeek and
    MiniMax are reachable through this same code.

    Gateways differ in what they accept, so two things degrade instead of failing the run:
    strict json_schema falls back to json_object and then to a plain request, and a model
    that will not take an image is retried on text alone (loudly — most violations here are
    on the artwork, not in the caption).

    `alt=True` aims the same code at the SECOND gateway (OPENAI_ALT_BASE_URL / OPENAI_ALT_API_KEY /
    OPENAI_ALT_MODEL), see _alt_configured. Nothing else differs, so both gateways are judged by one
    set of rules and the reviewer tag says which one answered.
    """
    from openai import OpenAI

    if alt:
        base_url = env_str("OPENAI_ALT_BASE_URL")
        client = OpenAI(base_url=base_url, api_key=env_str("OPENAI_ALT_API_KEY"))
        primary = env_str("OPENAI_ALT_MODEL", env_str("OPENAI_MODEL", "gpt-4.1"))
        fallbacks = env_str("OPENAI_ALT_MODEL_FALLBACKS")
    else:
        base_url = env_str("OPENAI_BASE_URL")
        client = OpenAI(base_url=base_url) if base_url else OpenAI()
        primary = env_str("OPENAI_MODEL", "gpt-4.1")
        fallbacks = env_str("OPENAI_MODEL_FALLBACKS")
    # The first model that is on answers: OPENAI_MODEL, then OPENAI_MODEL_FALLBACKS (OPENAI_ALT_* for the second gateway).
    # No default fallbacks: model names are the gateway's own and cannot be guessed. See model_fallback.
    models = model_fallback.chain(primary, fallbacks)
    provider = "openai-alt" if alt else f"openai@{base_url or 'default'}"
    return model_fallback.run(provider, models, lambda m: _openai_call(client, inp, alt, base_url, m))


def _reply_usable(resp) -> bool:
    """True when the reply is an object carrying a verdict the sheet can use."""
    try:
        data = _parse_reply(resp.choices[0].message.content or "")
        return isinstance(data, dict) and str(data.get("verdict") or "").strip().title() in VERDICTS
    except Exception:  # noqa: BLE001 - empty, prose, not JSON: all the same answer, "not usable"
        return False


# Parameters a model has refused, so they are dropped for the rest of the run instead of failing every post.
_DROPPED: dict = {}


def _refused_param(exc: BaseException, kwargs: dict) -> Optional[str]:
    """The optional parameter a 400 is about, or None when it is about something else."""
    status = getattr(exc, "status_code", None)
    msg = str(exc or "").lower()
    if status not in (400, 422):
        return None
    for name, words in (("reasoning_effort", ("reasoning", "thinking")), ("extra_body", ("thinking", "reasoning")),
                        ("temperature", ("temperature",))):
        if name in kwargs and any(w in msg for w in words):
            return name
    return None


def _send(client, where: str, kwargs: dict):
    """One request; an optional parameter this model refuses is dropped, and remembered as refused."""
    key = (where, kwargs.get("model"))
    kw = {k: v for k, v in kwargs.items() if k not in _DROPPED.get(key, ())}
    while True:
        try:
            return client.chat.completions.create(**kw)
        except Exception as e:
            name = _refused_param(e, kw)
            if not name:
                raise
            _DROPPED.setdefault(key, set()).add(name)
            kw.pop(name)
            log.warning("%s does not take %s; asking without it", kwargs.get("model"),
                        "a reasoning setting" if name != "temperature" else "temperature")


def _openai_call(client, inp: ReviewInput, alt: bool, base_url: str, model: str, reasoning: str = "default", tag: str = "") -> dict:
    where = f" via {base_url}" if base_url else ""

    text_part = {"type": "text", "text": _user_prompt(inp) + "\n\n" + _SCHEMA_HINT}
    image_part = None
    if inp.screenshot_path and env_str("LLM_USE_SCREENSHOT", "1") == "1":
        enc = _encoded_screenshot(inp.screenshot_path)
        if enc:
            b64, mime = enc
            image_part = {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}

    json_modes = [
        {"type": "json_schema", "json_schema": {"name": "npra_verdict", "strict": True, "schema": VERDICT_SCHEMA}},
        {"type": "json_object"},
        None,
    ]
    resp = None
    last_err = None
    # 6 Dec 2026, KiosAPI + deepseek-v4.1-flash: the gateway ACCEPTS response_format=json_schema (HTTP 200) and then
    # answers with an empty body, so the "fall back when the request is rejected" rule below never fired, the
    # reminder retry re-sent the same json_schema request, and the verdict stayed empty - rules-only verdicts that
    # read like reviewed ones. A reply that carries no usable verdict now counts as that request shape not working,
    # and the next shape is tried before anyone is asked again. `first_unusable` keeps the first such reply, so a
    # model that gives nothing usable in ANY shape still reaches the one-reminder path below exactly as before.
    first_unusable = None
    for with_image in ([True, False] if image_part else [False]):
        content = [text_part] + ([image_part] if with_image else [])
        for mode in json_modes:
            kwargs = {"model": model, "temperature": 0,
                      "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                   {"role": "user", "content": content}]}
            kwargs.update(reviewers.openai_extras(reasoning, model))
            if mode:
                kwargs["response_format"] = mode
            try:
                r = _send(client, base_url, kwargs)
            except Exception as e:
                if model_fallback.is_off(e) or reviewers.why_down(e)[0] == "permanent":
                    raise       # the model is off or the key is refused, not the request shape: let the chain move on
                last_err = e
                log.info("reviewer%s: %s rejected %s (%s)", where, model,
                         (mode or {}).get("type", "plain request"), str(e)[:160])
                continue
            if _reply_usable(r):
                resp = r
                break
            log.info("reviewer%s: %s accepted %s but the reply carried no usable verdict; trying the next request shape",
                     where, model, (mode or {}).get("type", "plain request"))
            if first_unusable is None:
                first_unusable = (r, kwargs)
        if resp is not None:
            if not with_image and image_part:
                log.warning("reviewer%s: %s would not take the screenshot; judged on the caption alone, "
                            "so claims made on the artwork were not seen", where, model)
            break
        if first_unusable is not None:
            # Answers came back, just not usable ones: that is not a refusal of the screenshot, so do not
            # silently drop the image and judge on the caption alone.
            resp, kwargs = first_unusable
            break
    if resp is None:
        extras = reviewers.openai_extras(reasoning, model)
        if extras and not set(extras) <= _DROPPED.get((base_url, model), set()):
            # Every shape refused, and no reason given that names the setting: it may still be the cause.
            _DROPPED.setdefault((base_url, model), set()).update(extras)
            log.warning("%s refused every request with the reasoning setting on; asking once without it", model)
            return _openai_call(client, inp, alt, base_url, model, "default", tag)
        raise RuntimeError(f"reviewer{where}: {model} rejected every request shape: {last_err}")

    raw = resp.choices[0].message.content or "{}"
    try:
        data = _parse_reply(raw)
    except json.JSONDecodeError:
        # 30 Sep 2026, runs 60 and 62: 62 of 65 kimi replies were HTTP 200 with prose and no
        # object in it, and the log said only "Expecting value: line 1 column 1" - nothing to
        # diagnose from. Say what came back, then ask once more for the object alone, keeping
        # the model's own answer in the thread so it reformats rather than re-judges.
        log.warning("reviewer%s: %s replied without a JSON object (%d chars, finish=%s)%s",
                    where, model, len(raw), getattr(resp.choices[0], "finish_reason", "?"), _reply_head(raw))
        retry = dict(kwargs)
        retry["messages"] = list(kwargs["messages"]) + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": "That was not a JSON object. Give the same verdict again, in the "
                                        "required form. " + _SCHEMA_HINT}]
        resp = _send(client, base_url, retry)
        raw = resp.choices[0].message.content or ""
        try:
            data = _parse_reply(raw)
        except json.JSONDecodeError:
            log.warning("reviewer%s: %s still no JSON object after one reminder (%d chars)%s", where, model,
                        len(raw), _reply_head(raw))
            raise
    if str(data.get("verdict") or "").strip().title() not in VERDICTS:
        # 3 Oct 2026: four Threads posts (runs 67, 70, 73, 77) came back as valid JSON with no
        # usable "verdict" key, review() raised, and each post was left unjudged until its
        # account came round again, which on a one-pass sweep is never. Same cure as the
        # no-JSON case above: keep the model's own answer in the thread and ask once for the
        # same verdict in the required form, rather than re-judging from scratch.
        log.warning("reviewer%s: %s replied with no usable verdict (keys: %s); asking once more",
                    where, model, sorted(data)[:8])
        retry = dict(kwargs)
        retry["messages"] = list(kwargs["messages"]) + [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": "That object has no valid \"verdict\" key. Give the same "
                                        "verdict again, in the required form. " + _SCHEMA_HINT}]
        try:
            resp2 = _send(client, base_url, retry)
            data2 = _parse_reply(resp2.choices[0].message.content or "")
            if str(data2.get("verdict") or "").strip().title() in VERDICTS:
                data, resp = data2, resp2
        except Exception as e:
            log.warning("reviewer%s: the verdict retry failed too (%s)", where, str(e)[:160])
    data["reviewer"] = f"{tag}:{model}" if tag else f"openai-alt:{model}" if alt else f"openai:{model}"
    u = getattr(resp, "usage", None)
    if u is not None:
        # No price table for OpenAI here: tokens are reported, cost is left at 0 rather than guessed.
        data["usage"] = {"model": model, "input_tokens": getattr(u, "prompt_tokens", 0) or 0,
                         "output_tokens": getattr(u, "completion_tokens", 0) or 0,
                         "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0, "usd": 0.0}
    return data


VERDICTS = ("Acceptable", "Risky", "Unacceptable")


def _alt_configured() -> bool:
    """A second OpenAI-compatible gateway is set up only when its URL AND its key are both present."""
    return bool(env_str("OPENAI_ALT_BASE_URL") and env_str("OPENAI_ALT_API_KEY"))


def _alt_first(url: str) -> bool:
    """
    Wan, 23 Oct 2026: the second gateway (KiosAPI) is there so rootsys is not the only one carrying the
    load. OPENAI_ALT_SHARE (0-100, default 0) is the percentage of posts sent to it FIRST; whichever
    gateway is asked first, the other one is tried once if it fails. The split is by a hash of the post
    URL, so a post always goes the same way (re-walks and one-account retries are reproducible) and the
    share is even across a run without any state to keep.
    """
    try:
        share = max(0, min(100, int(float(env_str("OPENAI_ALT_SHARE", "0")))))
    except ValueError:
        share = 0
    if not share:
        return False
    return int(hashlib.md5((url or "").encode("utf-8")).hexdigest()[:8], 16) % 100 < share


# GitHub keys that were refused or ran out of credit in this run. On 27 Dec 2026 both were, and each post still cost 12
# refused requests.
_KEYS = model_fallback.Board()


def _review_openai_pair(inp: ReviewInput) -> dict:
    """Primary and alternative gateway: ask one, and on any failure ask the other once."""
    order = ([True, False] if _alt_first(inp.url) else [False, True]) if _alt_configured() else [False]
    first_err = None
    for alt in order:
        which = "alternative" if alt else "primary"
        if _KEYS.is_off(which):
            first_err = first_err or RuntimeError(f"the {which} gateway: {_KEYS.why[which]} earlier in this run")
            continue
        try:
            data = _review_openai(inp, alt=alt)
            if first_err is not None:
                log.warning("reviewer: answered by the %s gateway after the %s one failed (%s)",
                            which, "primary" if alt else "alternative", str(first_err)[:120])
            return data
        except Exception as e:
            first_err = first_err or e
            kind, why = reviewers.why_down(e)
            if kind == "permanent" and why in ("key refused", "out of credit"):
                _KEYS.mark(which, kind, why)
            log.warning("reviewer: the %s gateway failed for %s (%s)", which, inp.url, str(e)[:160])
    raise first_err


def _usable(data: dict) -> dict:
    """The same test for every reviewer: a verdict and a confidence the sheet can use, or an error."""
    if str(data.get("verdict") or "").strip().title() not in VERDICTS:
        # Valid JSON of the wrong shape. Reviewers on a gateway do this occasionally, and
        # every field but the verdict has a default, so it used to surface far downstream as
        # KeyError('verdict'). Treat it as the provider failing, which it is.
        raise ValueError(f"reviewer returned no usable verdict (keys: {sorted(data)[:8]})")
    conf = _confidence(data.get("confidence"))
    if conf is None:
        # Silence here would become 0.0 in _normalise, which is below every push threshold: a real
        # Unacceptable would be filed as a skip and ledgered as judged. Fail it instead.
        raise ValueError(f"reviewer returned no usable confidence ({data.get('confidence')!r}; "
                         f"keys: {sorted(data)[:8]})")
    data["confidence"] = conf
    return data


def _ask_reviewer(r: "reviewers.Reviewer", inp: ReviewInput) -> dict:
    """One review by one reviewer of the Admin panel's list."""
    if r.kind == "anthropic":
        import anthropic
        client = anthropic.Anthropic(api_key=r.key, timeout=reviewers.CALL_TIMEOUT, max_retries=1,
                                     **({"base_url": r.base_url} if r.base_url else {}))
        return _usable(_anthropic_call(client, anthropic, inp, r.model, r.reasoning, r.name))
    from openai import OpenAI
    client = OpenAI(api_key=r.key, timeout=reviewers.CALL_TIMEOUT, max_retries=1, base_url=r.base_url or None)
    return _usable(_openai_call(client, inp, False, r.base_url, r.model, r.reasoning, r.name))


def _review_env(inp: ReviewInput, provider: str) -> dict:
    """The keys saved in GitHub: LLM_PROVIDER says which kind."""
    return _usable(_review_anthropic(inp) if provider == "anthropic" else _review_openai_pair(inp))


def _ask_list(inp: ReviewInput, provider: str, env_key: bool) -> dict:
    """The Admin panel's list, then the GitHub keys; when the list is only resting, wait for it and ask again."""
    for tries in range(reviewers.WAIT_ROUNDS + 1):
        try:
            return reviewers.ask(lambda r: _ask_reviewer(r, inp))
        except reviewers.AllDown as e:
            down = e
        if env_key:
            try:
                return _review_env(inp, provider)
            except Exception as e:  # noqa: BLE001 - both reasons belong in the record, the list's first
                err = RuntimeError(f"{down}; keys saved in GitHub: {e}")
        else:
            err = down
        if not down.resting or tries == reviewers.WAIT_ROUNDS or not reviewers.wait_for_one():
            raise err
    raise AssertionError("unreachable")


def _normalise(data: dict) -> dict:
    # Every other field has a harmless default. The verdict does not: an unrecognised one is
    # left empty so a caller cannot read a pass out of a reply that never gave one.
    v = str(data.get("verdict") or "").strip().title()
    data["verdict"] = v if v in VERDICTS else ""
    data.setdefault("claims", [])
    data.setdefault("notes", "")
    data.setdefault("usage", None)
    data.setdefault("product_name", "")
    data.setdefault("complaint_description_bm", "")
    pd = str(data.get("post_date") or "").strip()
    data["post_date"] = pd if len(pd) == 10 and pd[4] == "-" and pd[7] == "-" else ""
    try:
        data["confidence"] = min(1.0, max(0.0, float(data.get("confidence") or 0)))
    except (TypeError, ValueError):
        data["confidence"] = 0.0
    if data.get("verdict") == "Acceptable":
        data["violation_type"] = ""
        data["violation_reason"] = data.get("violation_reason") or ""
    elif not data.get("violation_type"):
        data["violation_type"] = "Other"
    return data


# A reasoner is entitled to read a claim off the screenshot, where there is nothing in the
# caption text to quote from. It is not entitled to attribute wording to the post that appears
# nowhere the post actually said anything, caption or reasoning alike. Run 35249509012 read a
# pink-office meme captioned "when they ask me what i actually did during my 9 - 5 shift" and
# returned Unacceptable, "sunburn/burn healing", at 0.85 confidence - wording that exists nowhere
# in the post. This does not need a second reviewer to catch; it needs the first one held to its
# own citation.
_QUOTE_RE = re.compile('["\u2018\u2019\u201c\u201d\']([^"\u2018\u2019\u201c\u201d\']{4,120})["\u2018\u2019\u201c\u201d\']')


def _normalise_for_match(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


# The account's own name as a reader sees it: the handle in the URL and the Targets row's name.
# Wan's ruling, 18 Sep 2026: where such an account's content endorses a product, that IS an
# endorsement under Part 10 s.4.1 - the "Dr" sits in the byline, not the caption, and the byline
# is evidence. Run 35339593893 held two sound Dr Helmi Heals findings because the reviewer quoted
# "@drhelmiheals" / "Dr Helmi Heals" and the guard could only see caption text.
_HANDLE_IN_URL = re.compile(r"(?:instagram\.com|threads\.net|facebook\.com)/@?([A-Za-z0-9_.]+)", re.I)


def _identity_text(inp: ReviewInput) -> str:
    parts = [inp.brand or ""]
    m = _HANDLE_IN_URL.search(inp.url or "")
    if m:
        handle = m.group(1)
        parts.append(handle)
        # "drhelmiheals" should also ground a quote of "Dr Helmi Heals"; the reviewer reads the
        # display name off the artwork, where the words are spaced.
        parts.append(re.sub(r"(?<=[a-z])(?=[A-Z])|[._]", " ", handle))
    return " ".join(p for p in parts if p)


def _check_grounding(verdict: dict, inp: ReviewInput) -> dict:
    if verdict.get("verdict") not in ("Risky", "Unacceptable"):
        return verdict
    reason = verdict.get("violation_reason") or ""
    quotes = _QUOTE_RE.findall(reason)
    if not quotes:
        return verdict  # nothing to check a reasoning against; a screenshot-only claim can't cite text
    # The caption, plus who the post is by. A verdict resting on the account's own identity is
    # grounded in something real even when the caption never repeats it.
    haystack = _normalise_for_match(inp.text + " " + _identity_text(inp))
    if not _normalise_for_match(inp.text):
        return verdict  # no caption at all; the claim can only be from the image, nothing to compare
    unmatched = [q for q in quotes if _normalise_for_match(q) not in haystack]
    if unmatched and len(unmatched) == len(quotes):
        # every quoted phrase is absent from the caption text that was actually scraped
        sample = "; ".join(f'"{q}"' for q in unmatched[:2])
        verdict["needs_visual_verification"] = True
        verdict["violation_reason"] = (
            f"[VERIFY before filing: quoted wording not found in the scraped caption ({sample}) "
            f"- confirm against the screenshot before this reaches the sheet] " + reason
        )
        log.warning("%sreviewer quoted wording absent from the post's own caption text%s - "
                    "flagged needs_visual_verification", "" if is_public() else inp.url + ": ",
                    "" if is_public() else f" ({sample})")
    return verdict


def review(inp: ReviewInput, use_llm: bool = True, provider: Optional[str] = None) -> dict:
    """
    Returns a dict with verdict / confidence / violation_type / violation_reason / product_name /
    claims / complaint_description_bm / reviewer.
    Rule engine short-circuit: when the regex bank finds nothing at all and there is no
    screenshot, the post is Acceptable without an LLM call (saves the bulk of the spend).
    `provider` overrides LLM_PROVIDER for this one call, so the same post can be put to two
    reviewers and their verdicts compared.
    """
    chain = reviewers.active() if provider is None else []     # an explicit provider is a comparison: that one only
    provider = (provider or env_str("LLM_PROVIDER", "anthropic")).lower()
    env_key = bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")) if provider == "anthropic" else bool(os.getenv("OPENAI_API_KEY"))
    has_key = env_key or bool(chain)
    if not use_llm or not has_key:
        v = offline_verdict(inp.text)
        if use_llm and not has_key:
            # A reviewer WAS asked for and there is no key to reach it, which is a configuration
            # fault (secret unset, LLM_PROVIDER pointing at the other provider), not a choice. The
            # verdict stays the rulebook's, but the row has to say so where Wan reads it: `reviewer`
            # and `notes` both land in the sheet's Remarks column, so a sheet filled this way reads
            # "rules-only (no LLM key)" on every row instead of looking reviewed. --no-llm is the
            # deliberate case and keeps the plain "rules-only" tag.
            log.warning("no LLM key for provider=%s; using rules-only verdict", provider)
            v["reviewer"] = f"rules-only (no LLM key for provider={provider})"
            v["notes"] = (f"LLM NOT CONSULTED: no API key for provider={provider}; "
                          "this is the regex rulebook's verdict, not a review")
        return _normalise(v)

    if not prescreen(inp.text) and not inp.screenshot_path and not inp.picture_missing and len(inp.text or "") < 2000:
        v = offline_verdict(inp.text)
        v["reviewer"] = "rules-only (no candidates)"
        return _normalise(v)

    try:
        data = _ask_list(inp, provider, env_key) if chain else _review_env(inp, provider)
        return _check_grounding(_normalise(data), inp)
    except Exception as e:  # any provider failure → rules fallback, never a crashed run
        e = scrub(str(e))
        log.error("LLM review failed for %s: %s — falling back to rules", inp.url, e)
        v = offline_verdict(inp.text)
        v["reviewer"] = f"rules-only (LLM failed: {provider})"
        v["notes"] = f"LLM failed: {e}"
        # A reviewer was configured and did not answer. The rulebook verdict below is kept for
        # the record, but it is NOT a review: the caller must not file it or ledger it, or the
        # post is buried as judged (runs 60 and 62 buried 55 posts and filed 16 Risky rows).
        v["llm_failed"] = True
        return _normalise(v)
