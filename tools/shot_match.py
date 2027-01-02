#!/usr/bin/env python3
"""
Read the product off the SCREENSHOT, and match it to an NPRA notification number (Wan, 1 Dec 2026: "yes, look at the
screenshots too", after four daily NOT-matching runs wrote nothing).

READ-ONLY. This file decides and reports; it writes nothing to the sheet. A dry run says how many rows a screenshot
would unlock, with the production vision model, before anything is allowed to touch column L or M.

Why the daily matcher (not_match.py) comes up empty, measured 1 Dec 2026 on 4,430 open cosmetic rows that already carry
a product name: 2,544 "no confident entry" (of which 1,827 DO have a near entry in the open data that the matcher will
not choose between: "Eucerin Omega Ato cream" against "Eucerin Omega Ato-Calming Face Cream"), 1,003 a category or a
range, 846 the brand only. Another ~2,800 open cosmetic rows carry no product name at all. The caption cannot settle
either group; the packaging in the screenshot often can.

Two modes, because they are different questions and different risks:

  choose   the row has a product name and the matcher found near entries but would not pick. The model is shown the
           screenshot and the numbered list of REAL notified products, and may only pick one of them or none. It must
           quote the text it read. A free-text guess cannot become a number here: the number comes from the list.
  read     the row has no product name. The model reads the names printed on packaging or on screen (never inferred from
           a shape, a colour or the brand alone), then the usual matcher judges the name.

What counts as a hit (`accept`): one numbered pick, a quote that really contains words of that entry, a first
notification not later than the post, and no tie. Everything else is reported as it was.

    python tools/shot_match.py --mode choose --max 60 --out shot_match.json
"""
import argparse
import base64
import json
import os
import re
import sys
import tempfile
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "scraper"))

import not_match as nm  # noqa: E402
import public_log  # noqa: E402

OWN = ["facerinna", "facerina", "valorith", "lumixpert", "bodibreze", "nextprime", "body breze", "bodybreze", "next prime"]
THUMB = "https://drive.google.com/thumbnail?id={id}&sz=w1400"
MAX_OPTIONS = 6


# ----------------------------------------------------------------------------------------------------------------
# Which rows, and which real entries to offer
# ----------------------------------------------------------------------------------------------------------------
def drive_id(link):
    m = re.search(r"/d/([^/?#]+)", link or "") or re.search(r"[?&]id=([^&]+)", link or "")
    return m.group(1) if m else None


def is_candidate_row(r):
    """An open cosmetic complaint with a screenshot, no notification number yet and not an own brand."""
    st = (r.get("Status") or "New").strip()
    if st not in ("New", "In-Progress") or (r.get("KKM Feedback") or "").strip():
        return False
    if (r.get("Jenis Aduan") or "Iklan Kosmetik") != "Iklan Kosmetik":
        return False
    if nm.NOT_RE.match((r.get("Nombor Notifikasi") or "").strip()):
        return False
    blob = " ".join(str(r.get(k, "")) for k in ("Brand", "Remarks", "Nama Kosmetik")).lower()
    if any(o in blob for o in OWN):
        return False
    return bool(drive_id(r.get("Screenshot Link")))


def near_entries(row, entries, idx, limit=MAX_OPTIONS):
    """
    Real notified products that share at least two distinctive words with the row's product name, best first. This is
    deliberately looser than match_one (which refuses to choose): it only builds the list the model must pick from.
    A named brand must be in the entry's product or company, as in match_one.
    """
    L = row.get("L", "")
    if nm.HEDGE.search(L):
        return []
    bt = nm.brand_tokens_of(row.get("brand", ""), row.get("plat", ""))
    want = set(nm.tokens(L, bt))
    if len(want) < 2:
        return []
    rare = sorted(want, key=lambda t: len(idx.get(t, ())))
    pool = set()
    for t in rare[:2]:
        pool |= idx.get(t, set())
    scored = []
    for i in pool:
        e = entries[i]
        if bt and not all(t in (e["norm"] + " " + nm.norm(e["company"])).split() for t in bt):
            continue
        et = {t for t in e["toks"] if t not in bt}
        inter = len(want & et)
        if inter < 2:
            continue
        scored.append((-inter, -(inter / len(want | et)), e["no"], i))
    scored.sort()
    seen, out = set(), []
    for _, _, _, i in scored:
        e = entries[i]
        key = (e["norm"], e["company"].lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(e)
        if len(out) >= limit:
            break
    return out


# ----------------------------------------------------------------------------------------------------------------
# Prompts and answers
# ----------------------------------------------------------------------------------------------------------------
def choose_prompt(row, options):
    lines = "\n".join(f"{i + 1}. {e['product']}  [{e['company']}]" for i, e in enumerate(options))
    return (
        "A Malaysian cosmetic advertisement is shown in the screenshot (a social media post, a TikTok frame or an ad). "
        f"The account is \"{row.get('brand', '')}\" and a reviewer wrote that the product is \"{row.get('L', '')}\".\n"
        "Below are products that are officially notified in Malaysia. Decide which ONE of them, if any, is the product "
        "this post is about.\n\n" + lines + "\n\n"
        "Rules: choose only when the screenshot or the caption itself shows text that settles it (the name or the "
        "variant on the packaging, an on-screen title, the caption). A similar name is not enough: the form (cream, "
        "serum, lotion), the SPF, the percentage and the variant must agree. If two entries could both fit, or the "
        "text is too small to read, answer 0. Never guess from the brand or from the shape of a bottle.\n"
        "Reply with JSON only: {\"pick\": <number from the list, or 0>, \"quote\": \"<the exact words you read that settle it, or empty>\", "
        "\"seen_in\": \"package|on_screen|caption|none\"}"
    )


def read_prompt(row):
    return (
        "A Malaysian cosmetic advertisement is shown in the screenshot (a social media post, a TikTok frame or an ad). "
        f"The account is \"{row.get('brand', '')}\".\n"
        "List the cosmetic products whose NAME is legibly printed in the image: on packaging, a label, an on-screen title "
        "or a price card. Copy the name exactly as printed, with its variant and size if printed. Do not name a product "
        "from its shape, colour or the account alone. Ignore products that are only mentioned as an ingredient or a hashtag.\n"
        "Reply with JSON only: {\"products\": [{\"name\": \"<as printed>\", \"seen_in\": \"package|on_screen\"}], "
        "\"main\": <index of the product the post is about, or -1 if it is not one product>}"
    )


def _json_of(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def parse_choice(text, n):
    """-> (index or None, quote). A pick outside the list, or without a quote, is no pick."""
    d = _json_of(text)
    if not isinstance(d, dict):
        return None, ""
    try:
        pick = int(d.get("pick", 0))
    except (TypeError, ValueError):
        return None, ""
    quote = str(d.get("quote") or "").strip()
    if pick < 1 or pick > n or not quote or str(d.get("seen_in", "")).lower() == "none":
        return None, quote
    return pick - 1, quote


def parse_reading(text):
    """-> the name of the one product the post is about, or ''. Several products or a missing 'main' give ''."""
    d = _json_of(text)
    if not isinstance(d, dict):
        return ""
    prods = [p for p in (d.get("products") or []) if isinstance(p, dict) and str(p.get("name") or "").strip()]
    try:
        main = int(d.get("main", -1))
    except (TypeError, ValueError):
        main = -1
    if len(prods) == 1 and main in (0, -1):
        return str(prods[0]["name"]).strip()
    if 0 <= main < len(prods):
        return str(prods[main]["name"]).strip()
    return ""


# A word that makes a DIFFERENT product ("Hyseac 3-Regul" is not "Hyseac 3-Regul+", "Serum" is not "Intense Serum"): if the
# quote has one the entry lacks, the pick is refused.
MODIFIERS = {"plus", "intense", "intensive", "max", "maxi", "pro", "ultra", "advanced", "extra", "night", "day", "forte",
             "mini", "travel", "refill", "duo", "twin", "kit", "set", "bundle"}
MIN_COVERAGE = 0.6


def accept(entry, quote, post_date, others, brand_tokens=frozenset()):
    """
    May this pick become a number? -> (True, "") or (False, why). Measured on a 60-row dry run (1 Dec 2026): the first
    rule ("shares two words") let through six picks a person would not file ("Cica Daily Intense Repairing Serum" for
    "Bariederm Cica-Daily Serum"; "Hyseac 3-Regul+" for "Hyseac 3-Regul"; a caption that only said "hydrogel mask" and
    #nuuhabeauty). So now all of these must hold:
      - the quote covers at least MIN_COVERAGE of the entry's own words (its brand and the account's brand left out),
      - the quote has no modifier (plus, intense, pro, ultra...) or form word (serum, cream...) the entry lacks,
        and no number (SPF 30, 15%) the entry lacks,
      - the first notification is not later than the post,
      - the quote does not fit another offered option at least as well.
    """
    q = set(nm.tokens(quote))
    mine = set(entry["toks"])
    core = mine - set(brand_tokens)
    if not core or len(q & core) / len(core) < MIN_COVERAGE:
        return False, "the quoted text covers too little of the entry's name"
    extra = (q - mine) - set(brand_tokens)
    if extra & (MODIFIERS | nm.VARIANT):
        return False, "the quote has a word the entry lacks (" + ", ".join(sorted(extra & (MODIFIERS | nm.VARIANT))) + ")"
    if nm._numbers(q) ^ nm._numbers(mine) and nm._numbers(q) - nm._numbers(mine):
        return False, "the quote has a number the entry lacks"
    after = nm.notified_after(entry, post_date)
    if after:
        return False, "notified after the post (%s)" % after
    for o in others:
        if o is not entry and o["norm"] != entry["norm"] and len(q & (set(o["toks"]) - set(brand_tokens))) >= len(q & core):
            return False, "the quote fits another option equally well"
    return True, ""


# ----------------------------------------------------------------------------------------------------------------
# The model
# ----------------------------------------------------------------------------------------------------------------
def fetch_image(fid, tmpdir):
    import requests
    r = requests.get(THUMB.format(id=fid), timeout=40, allow_redirects=True)
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/") or len(r.content) < 3000:
        return None
    p = os.path.join(tmpdir, fid + ".jpg")
    with open(p, "wb") as f:
        f.write(r.content)
    return p


def vision(prompt, path):
    """One answer from the same gateways the reviewer uses: the first, then the second, each with its model chain."""
    import evaluator
    import model_fallback
    enc = evaluator._encoded_screenshot(path)
    if not enc:
        raise RuntimeError("screenshot too small to read")
    b64, mime = enc
    content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]
    errs = []
    from openai import OpenAI
    import reviewers
    from public_log import scrub

    def one(client, model):
        r = client.chat.completions.create(model=model, messages=[{"role": "user", "content": content}],
                                           response_format={"type": "json_object"}, temperature=0, timeout=90)
        return r.choices[0].message.content or ""

    # The Admin panel's list first (its OpenAI-compatible entries), then the keys saved in GitHub.
    for r in reviewers.active():
        if r.kind != "openai":
            continue
        try:
            return one(OpenAI(api_key=r.key, base_url=r.base_url or None, max_retries=1), r.model)
        except Exception as e:  # noqa: BLE001 - try the next reviewer
            errs.append(scrub(f"{r.name}: {reviewers.why_down(e)[1]}"))
    for alt in (False, True):
        pre = "OPENAI_ALT_" if alt else "OPENAI_"
        base = evaluator.env_str(pre + "BASE_URL")
        key = evaluator.env_str(pre + "API_KEY")
        if alt and not (base and key):
            continue
        client = OpenAI(base_url=base, api_key=key) if (alt or base) and key else OpenAI()
        primary = evaluator.env_str("OPENAI_ALT_MODEL", evaluator.env_str("OPENAI_MODEL", "gpt-4.1")) if alt else evaluator.env_str("OPENAI_MODEL", "gpt-4.1")
        models = model_fallback.chain(primary, evaluator.env_str(pre + "MODEL_FALLBACKS"))

        def call(model, client=client):
            return one(client, model)
        try:
            return model_fallback.run("openai-alt" if alt else f"openai@{base or 'default'}", models, call)
        except Exception as e:  # noqa: BLE001 - try the other gateway
            errs.append(str(e)[:120])
    raise RuntimeError("no gateway answered: " + " | ".join(errs))


# ----------------------------------------------------------------------------------------------------------------
# The run
# ----------------------------------------------------------------------------------------------------------------
def save_results(path, results):
    """Write via a temp file so a run cancelled mid-write never leaves a half file behind."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def load_rows(client, pool_cap=20000):
    out, off = [], 0
    while off < pool_cap:
        d = client._post({"action": "export", "offset": off, "limit": 500})
        rows = d.get("rows", [])
        out += rows
        off += len(rows)
        if not rows or off >= d.get("total", 0):
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["choose", "read"], required=True)
    ap.add_argument("--max", type=int, default=60)
    ap.add_argument("--out", default="shot_match.json")
    ap.add_argument("--parquet", default="")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--max-minutes", type=float, default=0,
                    help="stop starting new rows after this many minutes and write what is done (0 = no limit)")
    a = ap.parse_args()
    public_log.install()

    import random
    import urllib.request
    import pyarrow.parquet as pq
    from uploader import AppsScriptClient

    pq_path = a.parquet or os.path.join(tempfile.mkdtemp(), "cn.parquet")
    if not a.parquet:
        urllib.request.urlretrieve("https://storage.data.gov.my/healthcare/cosmetic_notifications.parquet", pq_path)
    t = pq.read_table(pq_path)
    cols = [t["notif_no"].to_pylist(), t["product"].to_pylist(), t["company"].to_pylist()]
    if "date_notif" in getattr(t, "column_names", []):
        cols.append(t["date_notif"].to_pylist())
    entries, idx = nm.build_index(zip(*cols))

    backend = AppsScriptClient()
    if a.mode == "read":
        import reviewers
        reviewers.load(backend)
    rows = [r for r in load_rows(backend) if is_candidate_row(r)]
    pool = []
    for r in rows:
        row = {"id": r["ID"], "date": r.get("Date", ""), "brand": r.get("Brand", ""), "plat": r.get("Platform", ""),
               "L": r.get("Nama Kosmetik", "") or ""}
        if a.mode == "read":
            if not row["L"].strip():
                pool.append((r, row, []))
        elif row["L"].strip() and nm.match_one(row, entries, idx).get("why") == "no confident entry in the open data":
            opts = near_entries(row, entries, idx)
            if opts:
                pool.append((r, row, opts))
    print(f"{len(rows)} open cosmetic rows with a screenshot; {len(pool)} fit mode {a.mode}")
    random.Random(a.seed).shuffle(pool)
    pool = pool[:a.max]

    tmp = tempfile.mkdtemp()
    results, tally = [], Counter()
    started = time.time()
    stopped_early = False
    for r, row, opts in pool:
        # 9 Dec 2026: two batches (250 and 150 rows) were cancelled at the workflow's 45-minute limit with NOTHING saved,
        # because the file was only written after the last row and the model had slowed to over 14 s a row. Stop starting
        # rows in time, and keep the file current as we go, so a slow gateway costs rows, not the whole run.
        if a.max_minutes and time.time() - started > a.max_minutes * 60:
            stopped_early = True
            break
        res = {"id": row["id"], "brand": row["brand"], "plat": row["plat"], "L": row["L"]}
        try:
            path = fetch_image(drive_id(r["Screenshot Link"]), tmp)
            if not path:
                tally["screenshot not fetchable"] += 1
                res["result"] = "screenshot not fetchable"
                results.append(res)
                continue
            if a.mode == "choose":
                i, quote = parse_choice(vision(choose_prompt(row, opts), path), len(opts))
                if i is None:
                    tally["no pick"] += 1
                    res["result"] = "no pick"
                else:
                    ok, why = accept(opts[i], quote, row["date"], opts, nm.brand_tokens_of(row["brand"], row["plat"]))
                    res.update(result="hit" if ok else "refused: " + why, no=opts[i]["no"], product=opts[i]["product"], quote=quote[:120])
                    tally["hit" if ok else "refused"] += 1
            else:
                name = parse_reading(vision(read_prompt(row), path))
                if not name:
                    tally["no single product read"] += 1
                    res["result"] = "no single product read"
                else:
                    m = nm.match_one(dict(row, L=name), entries, idx)
                    res.update(read=name, tier=m.get("tier"), why=m.get("why", ""), no=m.get("no", ""), product=m.get("product", ""))
                    tally["named"] += 1
                    tally["named+" + str(m.get("tier") or "none")] += 1
        except Exception as e:  # noqa: BLE001 - one row never ends the run
            tally["error"] += 1
            res["result"] = "error: " + str(e)[:100]
        results.append(res)
        if len(results) % 5 == 0:
            save_results(a.out, results)
        time.sleep(0.3)
    save_results(a.out, results)
    if stopped_early:
        print(f"STOPPED EARLY after {a.max_minutes:g} minutes: {len(results)} of {len(pool)} rows read")
    print("TALLY", dict(tally))
    if public_log.is_public():
        print("The rows and their matches are written only by a run on your own computer: this log is public.")
        return 0
    for res in results:
        if res.get("result") == "hit" or res.get("tier") in ("exact", "strong"):
            print("  ", res["id"], res["brand"], "|", res["L"][:45] or res.get("read", "")[:45], "->", res.get("no"), res.get("product", "")[:50])
    return 0


if __name__ == "__main__":
    sys.exit(main())
