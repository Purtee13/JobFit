"""Rule-based requirement extraction, used three ways:

1. Offline mode: run the whole pipeline with no API key (CI, quick checks).
2. Safety net: `scan_blocker_phrases` looks for blocker wording the LLM may
   have missed. A hit that the extracted requirements do not explain becomes
   a CAVEAT ("possible blocker, verify"), so a missed blocker is never silent.
3. Baseline for the evaluation experiments.

It works sentence by sentence and resolves conflicts toward the most
restrictive reading, because a missed blocker costs more than a false alarm.
"""

from __future__ import annotations

import re
from datetime import date

from .schemas import GradWindow, Requirements
from .skills import find_skills

# --------------------------------------------------------------------------
# Text helpers
# --------------------------------------------------------------------------

_BULLET = re.compile(r"^\s*(?:[-*•·◦▪]|\d+[.)])\s+")


def sentences(text: str) -> list[str]:
    """Split a posting into sentences / bullet items, keeping original wording."""
    out: list[str] = []
    for raw in text.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        # Split on sentence ends, but not on "U.S." / "e.g." style abbreviations.
        parts = re.split(r"(?<![A-Z]\.[A-Z]\.)(?<!\b[A-Z]\.)(?<!e\.g\.)(?<!i\.e\.)(?<=[.!?;])\s+(?=[A-Z(\"'])", line)
        out.extend(p.strip() for p in parts if p.strip())
    return out


def _norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("–", "-").replace("—", "-").replace("\u2011", "-").replace("\u2010", "-")
    s = re.sub(r"\bu\.\s?s\.?(?=\s|$|,|\))", "us", s)
    s = s.replace("united states", "us")
    return re.sub(r"\s+", " ", s)


def _clip(s: str, n: int = 300) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


_NEGATED_REQ = re.compile(
    r"\b(not required|not a requirement|is not necessary|not needed|no (?:security )?clearance (?:is )?(?:required|needed)"
    r"|does not require|do not require|doesn't require|don't require|without the need for (?:a )?clearance"
    r"|regardless of (?:citizenship|immigration)"
    # a green card offered as a benefit is not a green-card requirement
    r"|green card (?:sponsorship|process|application|filing)|sponsor(?:ship)? (?:for |of )?(?:your |a |the )?green cards?)"
)

# --------------------------------------------------------------------------
# Sponsorship
# --------------------------------------------------------------------------

_SPONSOR_NEVER = [
    r"now or in the future", r"now or in future", r"currently or in the future", r"now or at any (?:point|time) in the future",
    r"(?:will|does|do|can|could|is|are) not (?:be )?(?:able to )?(?:provide |offer )?(?:visa |immigration |employment )?sponsor",
    r"(?:won't|cannot|can't|doesn't|don't|unable to|not able to) (?:provide |offer )?(?:visa |immigration )?sponsor",
    r"no (?:visa |immigration |h-?1b )?sponsorship",
    r"not (?:be )?eligible for (?:visa |immigration )?sponsorship",
    r"sponsorship (?:is |will )?not (?:be )?(?:available|offered|provided)",
    r"without (?:the need for )?(?:current or future |present or future |future )?(?:visa |employer |company |employment )?sponsorship",
    r"without (?:requiring|needing|requiring the need for) (?:visa |employer )?sponsorship",
    r"not (?:require|need) (?:visa |employer |employment )?sponsorship",
    r"(?:visa )?sponsorship\s*:\s*(?:no|not available|none)",
    r"(?:this|the) (?:role|position|opening|job) (?:is not|isn't|does not|doesn't) (?:eligible for|offer|qualify for) (?:visa )?sponsorship",
    r"(?:opt|cpt|f-?1|h-?1b)[^.]{0,40}(?:not (?:eligible|accepted|considered)|will not be considered)",
]
_SPONSOR_NOT_NOW = [r"at this time", r"currently (?:unable|not able|cannot)", r"for this (?:cycle|year)"]
_SPONSOR_AVAILABLE = [
    r"(?:will|can|do|does|happy to|able to|we) (?:provide |offer )?(?:visa |h-?1b |immigration )?sponsor",
    r"sponsorship (?:is |will be )?(?:available|offered|provided)",
    r"(?:visa )?sponsorship\s*:\s*(?:yes|available)",
    r"open to (?:candidates )?(?:requiring|needing) sponsorship",
    r"opt (?:and|/) (?:stem )?opt",
]
_WORK_AUTH = r"(?:legally )?authorized to work in the us|work authorization|eligible to work in the us|right to work"


def _sponsorship(sents: list[tuple[str, str]], req: Requirements) -> None:
    best: tuple[int, str, str] | None = None  # (rank, value, quote)
    rank = {"never": 4, "not_now": 3, "ambiguous": 2, "available": 1}

    def offer(value: str, quote: str) -> None:
        nonlocal best
        if best is None or rank[value] > best[0]:
            best = (rank[value], value, quote)

    for orig, s in sents:
        if "sponsor" in s or "opt" in s.split() or "h-1b" in s or "h1b" in s:
            if any(re.search(p, s) for p in _SPONSOR_NEVER):
                not_now = any(re.search(p, s) for p in _SPONSOR_NOT_NOW) and "future" not in s
                offer("not_now" if not_now else "never", orig)
            elif any(re.search(p, s) for p in _SPONSOR_AVAILABLE):
                offer("available", orig)
        elif re.search(_WORK_AUTH, s):
            offer("ambiguous", orig)
    if best and best[1] == "ambiguous" and opt_accepted(sents):
        best = None
    if best:
        req.sponsorship, req.sponsorship_quote = best[1], _clip(best[2])  # type: ignore[assignment]


# --------------------------------------------------------------------------
# Citizenship / U.S. Person / clearance
# --------------------------------------------------------------------------

_US_PERSON = r"us persons?\b|\bitar\b|export control|export administration regulations|\bear\b(?! ?ring)|22 cfr|deemed export"
_CITIZEN_ONLY = r"(?:must|required to|need to|should) (?:be|hold) (?:a )?us citizen(?!.{0,30}(?:or|and/or) (?:a )?(?:lawful |us )?(?:permanent|green))|us citizenship (?:is )?(?:required|mandatory)|us citizens only|citizenship required|only us citizens"
_CITIZEN_OR_GC = r"citizens? (?:or|and/or|,) (?:a )?(?:lawful |us )?permanent residents?|green card|permanent residen(?:t|cy)"
_CLEARANCE = r"security clearance|\bclearance\b|top secret|\bts/sci\b|\bts-sci\b|secret clearance|public trust|polygraph|\bdod\b secret"


_OPT_ACCEPTED = re.compile(r"\b(?:f-?1|stem opt|opt|cpt)\b(?![- ](?:in|out)\b)")
_NEGATION = re.compile(r"\b(?:not|no|unable|cannot|can't|won't|ineligible|excluding|except)\b")
_INLINE_PREF = re.compile(r"preferred|a plus|nice[- ]to[- ]have|bonus|desired|advantageous")


def opt_accepted(sents: list[tuple[str, str]]) -> str | None:
    """The sentence that lists F-1 / OPT as an accepted work authorization, if any."""
    for orig, s in sents:
        if _OPT_ACCEPTED.search(s) and not _NEGATION.search(s) and not any(re.search(p, s) for p in _SPONSOR_NEVER):
            return orig
    return None


def _citizenship(sents: list[tuple[str, str]], req: Requirements, pref: set[str] | None = None) -> None:
    pref = pref or set()
    order = {"us_citizen": 3, "us_person": 2, "citizen_or_green_card": 1, "preferred": 0}
    best: tuple[int, str, str] | None = None
    for orig, s in sents:
        if _NEGATED_REQ.search(s):
            continue
        for value, pat in (("us_citizen", _CITIZEN_ONLY), ("us_person", _US_PERSON), ("citizen_or_green_card", _CITIZEN_OR_GC)):
            if not re.search(pat, s):
                continue
            if value != "us_person" and (orig in pref or (_INLINE_PREF.search(s) and not re.search(r"required|must", s))):
                value = "preferred"
            if best is None or order[value] > best[0]:
                best = (order[value], value, orig)
    opt = opt_accepted(sents)
    if opt and (best is None or best[1] in ("citizen_or_green_card", "preferred")):
        # "Eligible: F-1 OPT, STEM OPT, H-4 EAD, Green Card, U.S. Citizens" is an open list, not a restriction.
        best = (0, "none", opt)
    if best:
        req.citizenship, req.citizenship_quote = best[1], _clip(best[2])  # type: ignore[assignment]


def _clearance(sents: list[tuple[str, str]], req: Requirements) -> None:
    order = {"required": 3, "obtain": 2, "public_trust": 1, "preferred": 0}
    best: tuple[int, str, str] | None = None
    for orig, s in sents:
        if not re.search(_CLEARANCE, s) or _NEGATED_REQ.search(s):
            continue
        if (re.search(r"public trust", s) and not re.search(r"secret|\bts\b|ts/sci|polygraph|security clearance", s)):
            value = "public_trust"
        elif re.search(r"preferred|a plus|nice to have|bonus|desired", s) and not re.search(r"required|must", s):
            value = "preferred"
        elif re.search(r"(?:able|ability|eligible|eligibility) to (?:obtain|get|receive)|obtain and maintain|expected to obtain|required to obtain|willing(?:ness)? to obtain|may (?:be required|need) to|sponsor(?:ship)? (?:for|of) (?:a )?clearance", s):
            value = "obtain"
        else:
            value = "required"
        if best is None or order[value] > best[0]:
            best = (order[value], value, orig)
    if best:
        req.clearance, req.clearance_quote = best[1], _clip(best[2])  # type: ignore[assignment]


_NUM = r"(\d+|one|two|three|four|five|six|seven|eight|ten)"


def _residency(sents: list[tuple[str, str]], req: Requirements) -> None:
    for orig, s in sents:
        m = re.search(
            r"(?:lived|resided|residency|residence)[^.]{0,40}\bus\b[^.]{0,30}?(?:for )?(?:at least )?" + _NUM
            + r"(?: \(\d\))?(?: years?)? (?:out )?of the (?:past|last|previous|preceding) " + _NUM, s)
        m = m or re.search(r"(?:at least )?" + _NUM + r"(?: \(\d\))? (?:consecutive )?years? of (?:continuous )?us residency", s)
        if m:
            g = m.group(1)
            req.min_us_residency_years = _WORDNUM.get(g) if g in _WORDNUM else int(g)
            req.residency_quote = _clip(orig)
            return


# --------------------------------------------------------------------------
# Graduation window
# --------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_SEASONS = {"spring": 5, "summer": 8, "fall": 12, "autumn": 12, "winter": 12}
_DATE = re.compile(
    r"\b(?:(?P<mon>jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?|(?P<season>spring|summer|fall|autumn|winter))?\s*(?P<year>20\d\d)\b"
)


def _dates(s: str) -> list[tuple[int, int | None]]:
    out = []
    for m in _DATE.finditer(s):
        y = int(m.group("year"))
        mon = None
        if m.group("mon"):
            mon = _MONTHS[m.group("mon")[:3]]
        elif m.group("season"):
            mon = _SEASONS[m.group("season")]
        out.append((y, mon))
    return out


def _grad_window(sents: list[tuple[str, str]], req: Requirements, today: date | None = None) -> None:
    today = today or date.today()
    for orig, s in sents:
        if not re.search(
            r"graduat|class of|degree (?:conferred|completion|completed)|completing (?:your|a) degree"
            r"|completion of (?:their|your|the) degree|available to (?:start|join)[^.]{0,40}full[- ]time[^.]{0,20}between",
            s,
        ):
            continue
        m = re.search(r"graduated (?:with)?in the (?:last|past) (\d+|one|two|three) (month|year)s?", s)
        if m:
            n = {"one": 1, "two": 2, "three": 3}.get(m.group(1)) or int(m.group(1))
            months = n * (12 if m.group(2) == "year" else 1)
            y, mo = today.year, today.month - months
            while mo <= 0:
                y, mo = y - 1, mo + 12
            req.grad_window = GradWindow(start=f"{y:04d}-{mo:02d}", end=None)
            req.grad_window_quote = _clip(orig)
            return
        ds = _dates(s)
        if not ds:
            continue
        first, last = ds[0], ds[-1]
        start = f"{first[0]:04d}-{(first[1] or 1):02d}"
        end = f"{last[0]:04d}-{(last[1] or 12):02d}"
        if len(ds) == 1:
            y, mon = first
            if re.search(r"\b(?:by|before|no later than|prior to|on or before)\b", s):
                req.grad_window = GradWindow(start=None, end=f"{y:04d}-{(mon or 12):02d}")
            elif re.search(r"\b(?:after|since|from|on or after|between .* and present)\b", s):
                req.grad_window = GradWindow(start=f"{y:04d}-{(mon or 1):02d}", end=None)
            else:
                req.grad_window = GradWindow(start=f"{y:04d}-{(mon or 1):02d}", end=f"{y:04d}-{(mon or 12):02d}")
        else:
            req.grad_window = GradWindow(start=start, end=end)
        req.grad_window_quote = _clip(orig)
        return


# --------------------------------------------------------------------------
# Degree, seniority, location, salary, skills
# --------------------------------------------------------------------------


def _degree(sents: list[tuple[str, str]], req: Requirements) -> None:
    for orig, s in sents:
        if re.search(
            r"(?:currently |actively )?enrolled in (?:a |an )?(?:bachelor'?s?|undergraduate|b\.?s\.?)"
            r"|(?:currently |actively )enrolled undergraduates?|undergraduate students? only",
            s,
        ):
            req.degree_level, req.degree_quote = "BS_enrolled", _clip(orig)
            return
    for orig, s in sents:
        if re.search(
            r"bachelor'?s?(?: degree)? (?:candidates )?only|\bbs only\b|undergraduate (?:students|degree) only"
            r"|(?:advanced|graduate|master'?s|ms|phd) (?:degree )?(?:candidates|students|holders) (?:are|will) not (?:be )?(?:considered|eligible)"
            r"|not open to (?:candidates (?:with|pursuing) )?(?:master|graduate|advanced|ms|phd)"
            r"|(?:must|should) not (?:have|hold) (?:a|an) (?:advanced|graduate|master)",
            s,
        ):
            req.degree_level, req.degree_quote = "BS_only", _clip(orig)
            return
    pats = (("BS", r"bachelor'?s|\bb\.?s\.?\b|\bb\.?e\.?\b|undergraduate degree"),
            ("MS", r"master'?s|\bm\.?s\.?\b"), ("PhD", r"ph\.?d\.?"))
    for orig, s in sents:
        if not re.search(r"degree|bachelor|master|ph\.?d|\b(?:bs|ms|b\.s|m\.s)\b", s):
            continue
        if re.search(r"preferred|a plus|nice to have|bonus", s):
            continue
        levels = [lvl for lvl, pat in pats if re.search(pat, s)]
        if levels:
            # "BS or MS", "MS/PhD": the lowest listed degree is enough.
            req.degree_level, req.degree_quote = levels[0], _clip(orig)  # type: ignore[assignment]
            return


_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "ten": 10}


def _experience(sents: list[tuple[str, str]], req: Requirements, title: str) -> None:
    t = _norm(title)
    if re.search(r"\b(?:staff|principal|distinguished|lead)\b", t):
        req.seniority = "staff_plus"
    elif re.search(r"\b(?:senior|sr\.?)\b", t):
        req.seniority = "senior"
    elif re.search(r"\bintern(?:ship)?\b", t):
        req.seniority = "intern"
    elif re.search(r"new grad|university grad|early career|entry[- ]level|graduate|junior|associate|\bi\b$", t):
        req.seniority = "new_grad"
    for orig, s in sents:
        m = re.search(r"(\d+|one|two|three|four|five|six|seven|eight|ten)\s*(?:\+|or more|plus)?\s*(?:-|to)?\s*(?:\d+)?\s*\+?\s*years?(?: of)?(?: [a-z/-]+){0,4} (?:experience|exp\b)", s)
        if m and not re.search(r"preferred|a plus|nice to have", s):
            n = _WORDNUM.get(m.group(1)) if m.group(1) in _WORDNUM else int(m.group(1))
            req.min_years_experience = n
            req.experience_quote = _clip(orig)
            if req.seniority == "not_mentioned" and n >= 5:
                req.seniority = "senior"
            return
    if req.seniority == "not_mentioned":
        for orig, s in sents:
            if re.search(r"new grad|recent graduates?|early[- ]career|entry[- ]level|university graduates?", s):
                req.seniority, req.experience_quote = "new_grad", _clip(orig)
                return


_NON_US = (
    r"canada|toronto|vancouver|montreal|waterloo|ontario|british columbia|\bon\b, canada|united kingdom|\buk\b|london|england"
    r"|ireland|dublin|germany|berlin|munich|france|paris|india|bangalore|bengaluru|hyderabad|pune|singapore|israel|tel aviv"
    r"|netherlands|amsterdam|switzerland|zurich|poland|japan|tokyo|australia|sydney|mexico|brazil|spain|madrid|sweden|stockholm"
)
_US_PLACES = (
    r"\bus\b|usa|united states|remote[- ]us|new york|nyc|san francisco|bay area|seattle|austin|boston|chicago|los angeles|"
    r"mountain view|palo alto|sunnyvale|san jose|menlo park|redmond|denver|atlanta|washington|arlington|pittsburgh|"
    r"\b(?:ca|ny|wa|tx|ma|il|co|ga|va|pa|nj|nc|md|or|az|ut|mn|mi|fl|oh|dc)\b"
)


def _location(sents: list[tuple[str, str]], req: Requirements) -> None:
    for orig, s in sents:
        if re.match(r"(?:location|locations|office|based in)s?\s*:", s):
            req.locations = [p.strip() for p in re.split(r"[;|/]| or ", orig.split(":", 1)[1]) if p.strip()]
            req.location_quote = _clip(orig)
            loc = _norm(orig.split(":", 1)[1])
            has_non_us = re.search(rf"\b(?:{_NON_US})\b", loc) is not None
            has_us = re.search(_US_PLACES, loc) is not None
            req.non_us_only = has_non_us and not has_us
            break
    for orig, s in sents:
        m = re.search(r"(\d|one|two|three|four|five)\s*(?:days?|x)\s*(?:a|per|/)\s*week", s)
        if m and re.search(r"office|onsite|on-site|in person|in-person", s):
            req.onsite_days = _WORDNUM.get(m.group(1)) if m.group(1) in _WORDNUM else int(m.group(1))
            req.work_mode = "onsite" if req.onsite_days >= 5 else "hybrid"
            req.onsite_quote = _clip(orig)
            return
        if re.search(r"fully on-?site|100% on-?site|in[- ]office full[- ]time|onsite full[- ]time|5 days in (?:the )?office|in-person, five days|this (?:role|position) is (?:fully )?on-?site", s):
            req.work_mode, req.onsite_days, req.onsite_quote = "onsite", 5, _clip(orig)
            return
    for orig, s in sents:
        if re.search(r"\bhybrid\b(?! (?:cloud|multi-?cloud|it\b|infrastructure|environments?|platforms?|ai\b|search|models?|approach|architectures?|data))", s):
            req.work_mode, req.onsite_quote = "hybrid", _clip(orig)
            return
        if re.search(r"\b(?:fully |100% )?remote\b", s) and not re.search(r"not remote|no remote", s):
            req.work_mode, req.onsite_quote = "remote", _clip(orig)
            return
    for orig, s in sents:
        if re.search(r"(?:able|willing|required|expected) to work on-?site\b|work(?:s|ing)? on-?site (?:at|in) our", s):
            req.work_mode, req.onsite_days, req.onsite_quote = "onsite", 5, _clip(orig)
            return


_MONEY = r"(?:(?P<cur>us\$|ca\$|c\$|cad\s?|usd\s?)?\$?\s?(?P<n>\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d)?\s?k))"


def _money(n: str) -> int:
    n = n.replace(",", "").replace(" ", "").lower()
    return int(float(n[:-1]) * 1000) if n.endswith("k") else int(n)


def _salary(sents: list[tuple[str, str]], req: Requirements) -> None:
    pat = re.compile(_MONEY + r"\s*(?:-|to)\s*" + _MONEY.replace("cur", "cur2").replace("<n>", "<n2>"))
    for orig, s in sents:
        if "$" not in orig and not re.search(r"salary|compensation|pay range|base pay", s):
            continue
        m = pat.search(s)
        if m:
            lo, hi = _money(m.group("n")), _money(m.group("n2"))
            if lo < 1000 or hi < lo:
                continue
            req.salary_min, req.salary_max = lo, hi
            cur = (m.group("cur") or m.group("cur2") or "")
            req.salary_currency = "CAD" if re.search(r"ca|cad", cur) or re.search(r"\bcad\b", s) else "USD"
            req.salary_quote = _clip(orig)
            return


_PREF_HDR = re.compile(r"preferred|nice[- ]to[- ]have|bonus|pluses|a plus|good[- ]to[- ]have|desired|extra credit", re.IGNORECASE)
_REQ_HDR = re.compile(r"requirement|qualification|what you'?ll need|what we'?re looking for|you have|you bring|must[- ]have|skills|about you|who you are", re.IGNORECASE)
_OTHER_HDR = re.compile(r"about|benefit|perks|company|team|who we are|role|responsibilit|what you'?ll do", re.IGNORECASE)


def _header_kind(raw: str, line: str) -> str | None:
    """'preferred', 'required' or 'other' when the line is a section heading, else None."""
    explicit = line.endswith(":") or raw.lstrip().startswith("#") or (line.isupper() and len(line) > 5 and not find_skills(line))
    # Pasted postings often lose the colon: "Nice-to-Have Qualifications" on its own line.
    bare = (not _BULLET.match(raw) and len(line.split()) <= 5 and not line.endswith((".", ",", ";"))
            and not find_skills(line) and (_PREF_HDR.search(line) or _REQ_HDR.search(line)))
    if len(line) >= 60 or not (explicit or bare):
        return None
    if _PREF_HDR.search(line):
        return "preferred"
    if _REQ_HDR.search(line):
        return "required"
    if _OTHER_HDR.search(line):
        return "other"
    return "unknown" if explicit else None


def preferred_sentences(text: str) -> set[str]:
    """Sentences that sit under a nice-to-have / preferred heading."""
    out: set[str] = set()
    section = None
    for raw in text.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        kind = _header_kind(raw, line)
        if kind:
            section = kind if kind != "unknown" else section
            continue
        if section == "preferred":
            out.update(sentences(line))
    return out


def _skills(text: str, req: Requirements) -> None:
    section = "required"
    required: list[str] = []
    preferred: list[str] = []
    for raw in text.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        kind = _header_kind(raw, line)
        if kind:
            if kind != "unknown":
                section = kind
            continue
        if re.match(r"(?:company|title|location|locations|salary|compensation)\s*:", line, re.IGNORECASE):
            continue
        found = find_skills(line)
        if not found:
            continue
        inline_pref = re.search(r"preferred|a plus|nice to have|bonus|familiarity with|exposure to", line, re.IGNORECASE)
        bucket = preferred if (section == "preferred" or inline_pref) else required
        if section == "other" and not re.search(r"experience|proficien|knowledge|familiar|skill|strong|expert", line, re.IGNORECASE):
            continue
        for sk in found:
            if sk not in bucket:
                bucket.append(sk)
    req.required_skills = required
    req.preferred_skills = [s for s in preferred if s not in required]


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def _header(text: str, key: str) -> str | None:
    m = re.search(rf"^\s*{key}\s*:\s*(.+)$", text, re.IGNORECASE | re.MULTILINE)
    return m.group(1).strip() if m else None


def heuristic_extract(text: str, today: date | None = None) -> Requirements:
    """Extract requirements from a posting with rules only (no API call)."""
    sents = [(s, _norm(s)) for s in sentences(text)]
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    title = _header(text, "title") or first_line
    req = Requirements(company=_header(text, "company"), title=title)
    _sponsorship(sents, req)
    _citizenship(sents, req, preferred_sentences(text))
    _clearance(sents, req)
    _residency(sents, req)
    _grad_window(sents, req, today)
    _degree(sents, req)
    _experience(sents, req, title)
    _location(sents, req)
    _salary(sents, req)
    _skills(text, req)
    return req


BLOCKER_FAMILIES = {
    "us_person": _US_PERSON + "|" + _CITIZEN_ONLY + "|" + _CITIZEN_OR_GC + r"|us citizen",
    "clearance": _CLEARANCE,
    "sponsorship": "|".join(_SPONSOR_NEVER),
    "residency": r"(?:lived|resided|residency|residence)[^.]{0,40}\bus\b[^.]{0,40}\byears?\b",
}


def scan_blocker_phrases(text: str) -> list[tuple[str, str]]:
    """Every (family, sentence) where blocker wording appears.

    Deliberately broad: it ignores context except explicit negations such as
    "U.S. citizenship is not required". The rule engine turns an unexplained
    hit into a CAVEAT, never a BLOCKED verdict.
    """
    hits: list[tuple[str, str]] = []
    for orig in sentences(text):
        s = _norm(orig)
        if _NEGATED_REQ.search(s):
            continue
        for fam, pat in BLOCKER_FAMILIES.items():
            if re.search(pat, s):
                hits.append((fam, _clip(orig)))
    return hits
