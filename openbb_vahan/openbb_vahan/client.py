"""Client for the public VAHAN dashboard (aggregate registration counts only).

The dashboard is a JSF/PrimeFaces page. We replay what a browser does:
load the page, fire the dropdown change events in order, press Refresh,
then ask the results table for every row in one page.

Only aggregate counts are read. No vehicle-level or personal data is touched.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

HOST = "https://vahan.parivahan.gov.in"
REPORT_URL = f"{HOST}/vahan4dashboard/vahan/view/reportview.xhtml"
FORM = "masterLayout_formlogin"
IST = timezone(timedelta(hours=5, minutes=30))
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
          "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]

# Dashboard y-axis label for each dimension we expose.
DIMENSIONS = {
    "maker": "Maker",
    "fuel": "Fuel",
    "vehicle_category": "Vehicle Category",
    "vehicle_class": "Vehicle Class",
    "norms": "Norms",
}

# Element ids observed on the page (Dec 2026). JSF ids like j_idt36 can shift
# when the page is redeployed, so each is re-discovered from the page itself.
_REFRESH_RENDER = "VhCatg norms fuel VhClass combTablePnl groupingTable msg vhCatgPnl"

_cache: dict[tuple, tuple[float, VahanTable]] = {}
CACHE_SECONDS = 3600


class VahanError(RuntimeError):
    """The dashboard did not return what we expected."""


@dataclass
class VahanTable:
    """One Month Wise table as the dashboard served it."""

    dimension: str
    year: int
    state_code: str
    state_label: str
    title: str
    rows: list[dict]  # {"name": str, "month": "JAN", "value": int}
    fetched_at: datetime  # IST


def _form_defaults(form) -> dict[str, str]:
    fields: dict[str, str] = {}
    for inp in form.find_all("input"):
        name, typ = inp.get("name"), inp.get("type")
        if not name:
            continue
        if typ in ("checkbox", "radio"):
            if inp.has_attr("checked"):
                fields.setdefault(name, inp.get("value", "on"))
        elif typ not in ("submit", "button"):
            fields[name] = inp.get("value", "")
    for sel in form.find_all("select"):
        opt = sel.find("option", selected=True) or sel.find("option")
        fields[sel["name"]] = opt.get("value", "") if opt else ""
    return fields


def _find_select_id(soup, option_value: str, exclude: set[str]) -> str:
    """Id (without _input) of the select that offers `option_value`."""
    for sel in soup.find_all("select"):
        sid = (sel.get("id") or "").removesuffix("_input")
        if sid in exclude:
            continue
        if sel.find("option", attrs={"value": option_value}):
            return sid
    raise VahanError(f"no dropdown offers option {option_value!r}; page layout changed?")


def _find_refresh_button(soup) -> str:
    for b in soup.find_all("button"):
        onclick = b.get("onclick") or ""
        if "groupingTable" in onclick and "combTablePnl" in onclick:
            return b["id"]
    raise VahanError("main Refresh button not found; page layout changed?")


class _Session:
    def __init__(self, timeout: int = 120):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
        )
        self.timeout = timeout
        page = self.s.get(REPORT_URL, timeout=timeout)
        page.raise_for_status()
        self.soup = BeautifulSoup(page.text, "html.parser")
        form = self.soup.find("form", id=FORM)
        if form is None:
            raise VahanError("report form not found")
        self.action = HOST + str(form["action"])
        self.fields = _form_defaults(form)

    def post(self, source: str, execute: str, render: str,
             extra: dict | None = None, event: str | None = "change") -> str:
        data = dict(self.fields)
        if extra:
            data.update(extra)
        data.update({
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": source,
            "javax.faces.partial.execute": execute,
            "javax.faces.partial.render": render,
            FORM: FORM,
        })
        if event:
            data["javax.faces.behavior.event"] = event
            data["javax.faces.partial.event"] = event
        else:
            data[source] = source
        r = self.s.post(self.action, data=data, timeout=self.timeout, headers={
            "Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest"})
        r.raise_for_status()
        m = re.search(r'<update id="j_id1:javax.faces.ViewState:0"><!\[CDATA\[(.*?)\]\]>', r.text)
        if m:
            self.fields["javax.faces.ViewState"] = m.group(1)
        if "<error>" in r.text:
            raise VahanError(f"dashboard returned an error for {source}: {r.text[:300]}")
        return r.text

    def choose(self, widget: str, value: str, render: str) -> None:
        self.fields[f"{widget}_input"] = value
        self.post(widget, widget, render, {f"{widget}_input": value})


def _cdata(xml: str, update_id: str) -> str | None:
    m = re.search(rf'<update id="{re.escape(update_id)}"><!\[CDATA\[(.*?)\]\]></update>', xml, re.DOTALL)
    return m.group(1) if m else None


def _to_count(text: str) -> int:
    """Read a count such as "1,96,542". Anything else is an error, never a silent zero."""
    if not re.fullmatch(r"[0-9][0-9,]*", text):
        raise ValueError(f"{text!r} is not a count")
    return int(text.replace(",", ""))


def _clean(v) -> str:
    return str(v).replace("\xa0", " ").strip() if v is not None else ""


def _month_columns(sheet: list[list[str]], months_needed: list[str]) -> dict[str, int]:
    """Find the header row that lists the months, and map month -> column."""
    header = next((row for row in sheet[:10] if "JAN" in row), None)
    if header is None:
        raise VahanError("export has no month header row")
    month_cols = {v: i for i, v in enumerate(header) if v in MONTHS}
    missing = [mon for mon in months_needed if mon not in month_cols]
    if missing:
        raise VahanError(f"export has no column for {', '.join(missing)}; page layout changed?")
    return month_cols


def _export_rows(sess: _Session, months_needed: list[str],
                 on_export: Callable[[bytes], None] | None = None) -> tuple[list[dict], str, int]:
    """Download the results table as .xlsx and return month cells.

    Every month in `months_needed` must have a column.
    """
    import io
    import zipfile

    import openpyxl

    data = dict(sess.fields)
    data[FORM] = FORM
    data["groupingTable:xls"] = "groupingTable:xls"
    r = sess.s.post(sess.action, data=data, timeout=sess.timeout)
    r.raise_for_status()
    if on_export:
        on_export(r.content)
    if not r.content.startswith(b"PK"):
        raise VahanError("export did not return an Excel file")
    try:
        ws = openpyxl.load_workbook(io.BytesIO(r.content), read_only=True).active
    except (zipfile.BadZipFile, OSError) as e:  # read from memory, so never a disk error
        raise VahanError(f"export is damaged or incomplete: {e}") from e
    if ws is None:
        raise VahanError("export has no sheet")
    sheet = [[_clean(c) for c in row] for row in ws.iter_rows(values_only=True)]
    title = sheet[0][0] if sheet and sheet[0] else ""

    month_cols = _month_columns(sheet, months_needed)
    rows: list[dict] = []
    seen = 0
    for row in sheet:
        if not row or not row[0].isdigit():
            continue
        seen += 1
        name = " ".join(row[1].split())
        for mon, col in month_cols.items():
            try:
                value = _to_count(row[col] if col < len(row) else "")
            except ValueError as e:
                raise VahanError(f"export has an unreadable number for {name}, {mon}: {e}") from e
            rows.append({"name": name, "month": mon, "value": value})
    return rows, title, seen


def fetch_month_wise(dimension: str = "maker", year: int | None = None,
                     state: str = "-1", use_cache: bool = True,
                     on_export: Callable[[bytes], None] | None = None) -> VahanTable:
    """Registrations by `dimension` x month for one calendar year.

    state: two-letter state code from the dashboard (e.g. "MH"), or "-1" for all states.
    on_export: called with the exact bytes of the Excel export, before they are read, so a
        caller can keep them even if reading fails. Always reads the site, never the cache.
    """
    if dimension not in DIMENSIONS:
        raise ValueError(f"dimension must be one of {sorted(DIMENSIONS)}")
    now = datetime.now(IST)
    year = year or now.year
    key = (dimension, year, state)
    if use_cache and on_export is None and key in _cache and time.time() - _cache[key][0] < CACHE_SECONDS:
        return _cache[key][1]

    sess = _Session()
    soup = sess.soup
    unit_id = _find_select_id(soup, "A", exclude=set())          # "Actual Value"
    state_id = _find_select_id(soup, "MH", exclude={unit_id})     # state list
    state_select = soup.find(id=f"{state_id}_input")
    if state_select is None:
        raise VahanError("state dropdown not found; page layout changed?")
    state_label = next(
        (o.get_text(strip=True) for o in state_select.find_all("option")
         if o.get("value") == state), None)
    if state_label is None:
        raise VahanError(f"unknown state code {state!r}")
    refresh_id = _find_refresh_button(soup)

    sess.choose(unit_id, "A", unit_id)
    sess.choose(state_id, state, "selectedRto yaxisVar")
    sess.choose("yaxisVar", DIMENSIONS[dimension], "xaxisVar")
    sess.choose("xaxisVar", "Month Wise", "multipleYear")
    sess.choose("selectedYearType", "C", "selectedYear")
    sess.choose("selectedYear", str(year), "selectedYear")

    xml = sess.post(refresh_id, "@all", _REFRESH_RENDER, event=None)
    panel = _cdata(xml, "combTablePnl")
    if panel is None:
        raise VahanError("refresh did not return the results table")
    m = re.search(r"rowCount:(\d+)", panel)
    if m is None:
        raise VahanError("results table has no row count; page layout changed?")
    row_count = int(m.group(1))

    # The on-page table serves 25 rows at a time and rejects bigger pages,
    # so use the dashboard's own Excel export, which carries every row.
    # Later months of the current year may be absent; every month so far may not.
    months_needed = MONTHS if year < now.year else MONTHS[: now.month]
    rows, title, seen = _export_rows(sess, months_needed, on_export)
    if seen != row_count:
        raise VahanError(f"table says {row_count} rows, export had {seen}")

    table = VahanTable(dimension, year, state, state_label, title, rows, now)
    _cache[key] = (time.time(), table)
    return table


if __name__ == "__main__":  # quick manual check
    import sys
    t0 = time.time()
    t = fetch_month_wise(sys.argv[1] if len(sys.argv) > 1 else "maker",
                         int(sys.argv[2]) if len(sys.argv) > 2 else None)
    names = sorted({r["name"] for r in t.rows})
    print(t.title, "|", t.state_label, "|", len(names), "names |", len(t.rows), "cells |",
          f"{time.time() - t0:.1f}s")
    for n in names[:3]:
        print("  ", n)
