"""Find sentences for a person to approve: what the government said, and what companies promised.

A sentence is copied exactly as it is. Nothing here decides whether it matters or whether a promise was kept.
"""

from __future__ import annotations

import calendar
import re
from collections.abc import Iterable
from datetime import date

from openbb_vahan.feed import Draft

SHORTEST = 40  # letters; anything shorter is a heading or a cell of a table
TOPICS = {"losses": r"under[- ]?recover|\bburden\b|\bloss(?:es)?\b", "compensation": r"compensat", "prices": r"\bprices?\b",
          "capacity": r"\bcapacit(?:y|ies)\b"}
OIL_COMPANIES = "public sector oil marketing companies"  # a person says which ones this means
COMPANIES = {
    "IOCL": r"\bIOCL\b|\bIndianOil\b|\bIndian Oil Corp", "BPCL": r"\bBPCL\b|\bBharat Petroleum\b",
    "HPCL": r"\bHPCL\b|\bHindustan Petroleum\b", "ONGC": r"\bONGC\b", "GAIL": r"\bGAIL\b", "OIL": r"\bOil India\b",
    "CPCL": r"\bCPCL\b|\bChennai Petroleum\b", "MRPL": r"\bMRPL\b", "NRL": r"\bNRL\b|\bNumaligarh Refinery\b",
    "HRRL": r"\bHRRL\b", "HMEL": r"\bHMEL\b", "Reliance": r"\bReliance\b", "Nayara": r"\bNayara\b",
    OIL_COMPANIES: r"\bOMCs?\b|\b[Oo]il [Mm]arketing [Cc]ompan",
}
SHORT_WORDS = r"(?:\b(?:Rs|Nos?|Dr|Mr|Ms|Smt|Ltd|Co|viz|approx)|i\.e|e\.g)\.$"  # a dot after these ends no sentence
COMMITS = (r"\b(?:expected|anticipated|target(?:s|ed|ing)?|scheduled|slated|envisage[sd]?|plan(?:s|ned)|proposed|will be"
           r"|would be|likely|aims? to|commitment|committed)\b")
ROUTINE = r"dividend|annual general meeting|\bAGM\b|book closure|record date|trading window|appoint|auditor|term of office"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_MONTH = "(?P<month>" + "|".join(MONTHS) + ")"
_YEARS = r"(?P<first>20\d\d)\s*[-\u2013]\s*(?:20)?\d\d\b"
_LEAD = r"\b(?:(?:by|before|till|until|in|during)\s+(?:the\s+)?(?:end\s+of\s+)?(?:the\s+)?|end\s+of\s+(?:the\s+)?)"
_DUE = [re.compile(_LEAD + form, re.IGNORECASE) for form in (
    rf"(?P<day>\d\d?)(?:st|nd|rd|th)?\s+{_MONTH},?\s+(?P<year>20\d\d)\b",
    rf"{_MONTH}\s+(?P<day>\d\d?)(?:st|nd|rd|th)?,?\s+(?P<year>20\d\d)\b",
    rf"{_MONTH},?\s+(?P<year>20\d\d)\b",
    rf"q(?P<quarter>[1-4])\s+(?:of\s+)?(?:the\s+)?(?:fy|financial year)\s*{_YEARS}",
    rf"(?:fy|financial year)\s*{_YEARS}",
    r"fy\s*(?:20)?(?P<short>\d\d)\b(?!\s*[-\u2013]\s*\d)",
    r"(?:year\s+)?(?P<year>20\d\d)\b(?!\s*[-\u2013]\s*\d)",
)]


def sentences(text: str) -> list[str]:
    """Each sentence as it is printed. PDFs have marks that nobody sees, and that Excel cannot hold."""
    text = re.sub(r"[\x00-\x08\x0e-\x1f\x7f\uffff]", "", re.sub(r"[\x02\ufffe]", "-", text))
    found: list[str] = []
    for part in re.split(r"(?<=[.;?!])\s+(?=[A-Z0-9\u201c\"\u20b9(\u2022])", " ".join(text.split())):
        if found and re.search(SHORT_WORDS, found[-1]):
            found[-1] += f" {part}"
        elif part:
            found.append(part)
    return found


def topics_in(said: str) -> list[str]:
    return [topic for topic, words in TOPICS.items() if re.search(words, said, re.IGNORECASE)]


def companies_in(said: str) -> list[str]:
    """Only those that are named."""
    return [company for company, names in COMPANIES.items() if re.search(names, said)]


def _last_day(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def _day(found: re.Match[str]) -> date | None:
    """The last day that the words allow."""
    said = found.groupdict()
    if said.get("month"):
        year, month = int(said["year"]), MONTHS.index(said["month"].lower()) + 1
        try:
            return date(year, month, int(said["day"])) if said.get("day") else _last_day(year, month)
        except ValueError:
            return None
    if said.get("first"):  # a financial year, from April
        quarter = int(said.get("quarter") or 4)
        return _last_day(int(said["first"]) + quarter // 4, quarter * 3 % 12 + 3)
    if said.get("short"):
        return date(2000 + int(said["short"]), 3, 31)
    return date(int(said["year"]), 12, 31)


def due_in(said: str) -> tuple[str, date] | None:
    """The words that say until when, and the last day they allow."""
    for form in _DUE:
        if found := form.search(said):
            day = _day(found)
            return (found[0], day) if day else None
    return None


def _with_words_before(texts: Iterable[str]) -> Iterable[tuple[int, str, str]]:
    """Each different sentence that is long enough, with the number of its text and the sentence before it."""
    seen = set()
    for number, text in enumerate(texts, start=1):
        before = ""
        for said in sentences(text):
            if len(said) >= SHORTEST and said not in seen:
                seen.add(said)
                yield number, before, said
            before = said


def statements(paragraphs: Iterable[str], document: str, said_on: date, said_by: str = "Government") -> list[Draft]:
    """Sentences about fuel losses, compensation, prices or capacity that have a number or name a company."""
    return [Draft("statement", said, about=before, said_on=said_on, said_by=said_by, document=document,
                  topics=topics_in(said), companies=companies_in(said))
            for _, before, said in _with_words_before(paragraphs)
            if topics_in(said) and (re.search(r"\d", said) or companies_in(said))]


def promises(texts: Iterable[str], document: str, after: date, said_on: date | None = None, said_by: str = "",
             company: str | None = None) -> list[Draft]:
    """Sentences that commit to something by a day later than `after`.

    company: whose document it is, whose texts are then its pages. Without it, a sentence must name a company.
    """
    found = []
    for number, before, said in _with_words_before(texts):
        due = due_in(said)
        companies = [company] if company else companies_in(said)
        if due and due[1] > after and companies and re.search(COMMITS, said, re.IGNORECASE) \
                and not re.search(ROUTINE, said, re.IGNORECASE):
            found.append(Draft("promise", said, about=before, said_on=said_on, said_by=said_by or company or "",
                               document=document, companies=companies, due=due[0], due_by=due[1],
                               page=number if company else None))
    return found
