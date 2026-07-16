"""Deliverability linter — score each outreach touch for inbox-placement risk.

Trust and speed-to-inbox are not bought from a warm-up vendor; they are earned by
(1) authentication (SPF/DKIM/DMARC — already live) and (2) mail that reads like a
real person wrote it to one recipient. This module scores the second part so a
touch that would land in spam gets caught BEFORE it sends, not after the domain
is already burned.

It is a heuristic lint, not a guarantee — but it enforces the rules that actually
move inbox placement for cold B2B mail:

* **Spam-trigger words** (free, guarantee!!!, act now, $$$, risk-free, …) — each
  hit adds risk; ALL-CAPS words and exclamation pile-ups add more.
* **Link load** — 0–1 links is ideal for cold mail; 3+ looks like bulk marketing.
* **Image/HTML heaviness** — plain text places better cold; flag embedded HTML.
* **Subject hygiene** — too long, ALL CAPS, or trailing !!! all hurt.
* **Personalization present** — a merge token actually filled (firm name, first
  name) is a positive signal; its absence on a cold email is a risk.
* **Unsubscribe + physical address** — required by CAN-SPAM and their absence is
  both illegal and a spam signal.

Score is 0 (clean) upward; anything at or above ``FAIL_AT`` should be rewritten
before sending. Pure functions, no I/O beyond an optional CSV convenience reader.
"""

from __future__ import annotations

import csv
import re

FAIL_AT = 5          # cumulative risk score at/above which a touch should be fixed

# Weighted spam-trigger phrases common in cold B2B that filters score against.
TRIGGER_WEIGHTS = {
    3: ["free money", "risk-free", "100% free", "guarantee", "act now", "urgent",
        "limited time", "cash bonus", "wire transfer", "no obligation", "winner"],
    2: ["free", "cheap", "discount", "offer expires", "buy now", "click here",
        "order now", "extra income", "double your", "make money"],
    1: ["deal", "save", "bonus", "trial", "cancel", "promise"],
}


def _links(text: str) -> int:
    return len(re.findall(r"https?://|www\.", text, flags=re.I))


def _allcaps_words(text: str) -> int:
    return sum(1 for w in re.findall(r"\b[A-Z]{4,}\b", text)
               if w not in ("CAN-SPAM",))


def lint_touch(subject: str, body: str, *, company: str = "", first_name: str = "") -> dict:
    """Return {'score': int, 'flags': [str, ...]} for one email touch."""
    flags: list[str] = []
    score = 0
    blob = f"{subject}\n{body}"
    low = blob.lower()

    for weight, phrases in TRIGGER_WEIGHTS.items():
        for p in phrases:
            n = low.count(p)
            if n:
                score += weight * n
                flags.append(f"spam-phrase '{p}' x{n} (+{weight*n})")

    caps = _allcaps_words(blob)
    if caps:
        score += caps
        flags.append(f"{caps} ALL-CAPS word(s) (+{caps})")

    bangs = blob.count("!")
    if bangs >= 2:
        score += bangs - 1
        flags.append(f"{bangs} exclamation marks (+{bangs-1})")

    links = _links(body)
    if links >= 3:
        score += links - 1
        flags.append(f"{links} links — cold mail should have 0–1 (+{links-1})")

    if re.search(r"<[a-z][\s\S]*>", body, flags=re.I):
        score += 3
        flags.append("embedded HTML — send plain text for cold (+3)")

    if len(subject) > 60:
        score += 2
        flags.append(f"subject {len(subject)} chars — aim < 60 (+2)")
    if subject and subject.upper() == subject and any(c.isalpha() for c in subject):
        score += 3
        flags.append("subject is ALL CAPS (+3)")

    # Personalization: a filled firm/first-name token is a trust signal.
    personalized = bool(company and company.lower() in low) or \
                   bool(first_name and first_name.lower() in low)
    if not personalized:
        score += 2
        flags.append("no personalization detected — cold mail needs it (+2)")

    # CAN-SPAM essentials.
    if not re.search(r"unsubscrib|opt.?out|reply .*stop|no longer", low):
        score += 3
        flags.append("no unsubscribe / opt-out line (+3, and legally required)")
    if not re.search(r"\d{1,5}\s+\w+.*(st|street|ave|road|rd|blvd|suite|ste|on |,)", low):
        # loose check for a postal address block
        if "{company_address}" not in body and "address" not in low:
            score += 2
            flags.append("no physical mailing address found (+2, CAN-SPAM)")

    return {"score": score, "flags": flags, "pass": score < FAIL_AT}


def lint_csv(path: str) -> dict:
    """Lint every row of an outreach_sequences.csv; summarize risk."""
    rows_out = []
    worst = 0
    failing = 0
    with open(path, encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            res = lint_touch(r.get("subject", ""), r.get("body", ""),
                             company=r.get("company", ""), first_name=r.get("first_name", ""))
            worst = max(worst, res["score"])
            if not res["pass"]:
                failing += 1
            rows_out.append({"company": r.get("company", ""),
                             "touch": r.get("touch", ""), **res})
    return {"rows": rows_out, "worst_score": worst, "failing": failing,
            "total": len(rows_out), "all_pass": failing == 0}
