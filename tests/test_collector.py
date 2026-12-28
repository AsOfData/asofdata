"""The daily collector: raw copy, point-in-time rows and a record of every attempt."""

import hashlib
import io
import json
import smtplib
import zipfile
from dataclasses import replace
from datetime import date, datetime

import openpyxl
import pyarrow.parquet as pq
import pytest
import requests
from keyring.errors import KeyringError

from conftest import EXPORT, EXPORT_ROWS, Reply
from openbb_vahan import client, collector, notify, vahan_feed
from openbb_vahan.archive import ArchiveError
from openbb_vahan.client import DIMENSIONS, IST
from openbb_vahan.collector import collect, main
from openbb_vahan.feeds import FEEDS
from openbb_vahan.hf_upload import UploadError
from openbb_vahan.notify import EmailNotSet
from openbb_vahan.vahan_feed import VAHAN, daily_tables

NOW = datetime(2026, 12, 13, 16, 22, 5, 123456, tzinfo=IST)
MAKER = [("maker", 2026)]
SNAPSHOT = "vahan-20261213T162205123456-maker-2026-ALL-try1"


@pytest.fixture(autouse=True)
def only_vahan(monkeypatch):
    """These tests run every feed, and Vahan is the one with a stand-in here."""
    for name in set(FEEDS) - {"vahan"}:
        monkeypatch.delitem(FEEDS, name)


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Stop the clock. Tests can move it with clock.now_is."""

    class Clock(datetime):
        now_is = NOW

        @classmethod
        def now(cls, tz=None):
            return cls.now_is

    monkeypatch.setattr(client, "datetime", Clock)
    monkeypatch.setattr(collector, "datetime", Clock)
    return Clock


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    """Catch every email, so no test can send one."""
    sent = []
    monkeypatch.setattr(notify, "send", sent.append)
    return sent


@pytest.fixture(autouse=True)
def uploads(monkeypatch):
    """Catch every upload, so no test can start one. Notes how many records were saved by then."""
    calls = []

    def upload(root, dataset, source):
        calls.append((dataset, len(records(root))))
        return "30 new files sent and checked"

    monkeypatch.setattr(collector, "upload", upload)
    return calls


@pytest.fixture
def any_table(site, monkeypatch):
    """A site that serves a small export with the title of whichever table was asked for."""
    saved = list(openpyxl.load_workbook(EXPORT, read_only=True).active.iter_rows(max_row=6, values_only=True))
    plain_post = site.post

    def post(url, data, **kwargs):
        if "groupingTable:xls" not in data:
            return plain_post(url, data, **kwargs)
        book = openpyxl.Workbook()
        for row in saved:
            book.active.append(row)
        book.active["A1"] = (
            f"{data['yaxisVar_input']} Month Wise Data  For All State ({data['selectedYear_input']})"
        )
        out = io.BytesIO()
        book.save(out)
        return Reply(content=out.getvalue())

    site.panel = "rowCount:2"
    monkeypatch.setattr(site, "post", post)
    return site


def only_tables(monkeypatch, tables):
    """Make a full run collect just these."""
    monkeypatch.setitem(FEEDS, "vahan", replace(VAHAN, tables=lambda today: tables))


def table_rows(root):
    return [r for p in sorted(root.glob("table/**/*.parquet")) for r in pq.ParquetFile(p).read().to_pylist()]


def records(root):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(root.glob("captures/*/*.json"))]


def raw_files(root):
    return [p for p in root.glob("raw/*/*") if p.is_file()]


def test_exact_export_is_kept(site, tmp_path):
    collect(tmp_path, VAHAN, MAKER)
    assert [p.read_bytes() for p in raw_files(tmp_path)] == [EXPORT.read_bytes()]


def test_every_count_becomes_a_row(site, tmp_path):
    collect(tmp_path, VAHAN, MAKER)
    assert len(table_rows(tmp_path)) == EXPORT_ROWS * 12


def test_row_says_what_was_known_when_and_from_which_file(site, tmp_path):
    collect(tmp_path, VAHAN, MAKER)
    [row] = [r for r in table_rows(tmp_path)
             if r["entity"] == "MARUTI SUZUKI INDIA LTD" and r["period_start"] == date(2026, 11, 1)]
    assert row == {
        "source": "vahan",
        "metric": "registrations",
        "dimension": "maker",
        "state": "ALL",
        "entity": "MARUTI SUZUKI INDIA LTD",
        "period_start": date(2026, 11, 1),
        "period_end": date(2026, 11, 30),
        "frequency": "M",
        "is_period_complete": True,
        "value": 196542,
        "unit": "vehicles",
        "known_at": NOW,
        "source_hash": hashlib.sha256(EXPORT.read_bytes()).hexdigest(),
        "snapshot_id": SNAPSHOT,
        "schema_version": 3,
        "is_additive": True,
        "published_at": None,  # Vahan does not say
    }


def test_months_that_have_not_started_are_left_out(site, tmp_path, clock):
    """The export shows them as 0, which is not a count anyone reported."""
    clock.now_is = datetime(2026, 10, 15, 9, 0, tzinfo=IST)
    collect(tmp_path, VAHAN, MAKER)
    assert max(r["period_start"] for r in table_rows(tmp_path)) == date(2026, 10, 1)


@pytest.mark.parametrize(
    ("year", "month", "last_day"), [(2026, 2, 28), (2024, 2, 29), (2026, 4, 30), (2025, 12, 31)]
)
def test_period_end_is_the_last_day_of_the_month(any_table, tmp_path, year, month, last_day):
    collect(tmp_path, VAHAN, [("maker", year)])
    ends = {r["period_end"] for r in table_rows(tmp_path) if r["period_start"] == date(year, month, 1)}
    assert ends == {date(year, month, last_day)}


@pytest.mark.parametrize(
    ("now", "complete"),
    [
        (datetime(2026, 11, 30, 23, 59, tzinfo=IST), False),
        (datetime(2026, 12, 1, 0, 0, tzinfo=IST), True),
    ],
)
def test_month_is_complete_only_once_its_last_day_is_over(any_table, tmp_path, clock, now, complete):
    clock.now_is = now
    collect(tmp_path, VAHAN, MAKER)
    flags = {r["is_period_complete"] for r in table_rows(tmp_path) if r["period_start"] == date(2026, 11, 1)}
    assert flags == {complete}


def test_month_that_ended_during_the_download_is_not_called_complete(
    any_table, tmp_path, clock, monkeypatch
):
    """Vahan may have counted before midnight, even though the file arrived after it."""
    clock.now_is = datetime(2026, 11, 30, 23, 59, 58, tzinfo=IST)
    plain_post = any_table.post

    def slow_post(url, data, **kwargs):
        clock.now_is = datetime(2026, 12, 1, 0, 0, 5, tzinfo=IST)
        return plain_post(url, data, **kwargs)

    monkeypatch.setattr(any_table, "post", slow_post)
    collect(tmp_path, VAHAN, MAKER)
    [flag] = {r["is_period_complete"] for r in table_rows(tmp_path) if r["period_start"] == date(2026, 11, 1)}
    assert flag is False


def test_snapshot_id_leads_to_the_table_and_its_record(site, tmp_path):
    collect(tmp_path, VAHAN, MAKER)
    assert [p.stem for p in tmp_path.glob("table/**/*.parquet")] == [SNAPSHOT]
    assert [p.stem for p in tmp_path.glob("captures/*/*.json")] == [SNAPSHOT]


def test_known_at_is_when_the_file_arrived_not_when_we_asked(site, tmp_path, clock, monkeypatch):
    """An earlier time would claim we knew the numbers before we did."""
    arrived = datetime(2026, 12, 13, 16, 23, tzinfo=IST)
    plain_post = site.post

    def slow_post(url, data, **kwargs):
        clock.now_is = arrived
        return plain_post(url, data, **kwargs)

    monkeypatch.setattr(site, "post", slow_post)
    collect(tmp_path, VAHAN, MAKER)
    assert {r["known_at"] for r in table_rows(tmp_path)} == {arrived}


def test_good_read_is_recorded(site, tmp_path):
    result = collect(tmp_path, VAHAN, MAKER)
    assert records(tmp_path) == result == [{
        "snapshot_id": SNAPSHOT,
        "schema_version": 3,
        "source": "vahan",
        "source_url": client.REPORT_URL,
        "dimension": "maker",
        "year": 2026,
        "state": "ALL",
        "known_at": "2026-12-13T16:22:05.123456+05:30",
        "sha256": hashlib.sha256(EXPORT.read_bytes()).hexdigest(),
        "rows": EXPORT_ROWS * 12,
        "error": None,
    }]


def test_second_run_adds_and_changes_nothing(site, tmp_path, clock):
    collect(tmp_path, VAHAN, MAKER)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    clock.now_is = datetime(2026, 12, 14, 9, 0, tzinfo=IST)
    collect(tmp_path, VAHAN, MAKER)
    assert {p: p.read_bytes() for p in before} == before
    assert len(records(tmp_path)) == 2
    assert len({r["known_at"] for r in table_rows(tmp_path)}) == 2


def test_unreadable_export_is_kept_but_makes_no_rows(site, tmp_path):
    site.export = b"<html>new layout</html>"
    [result] = collect(tmp_path, VAHAN, MAKER, attempts=1)
    assert "did not return an Excel file" in result["error"]
    assert result["sha256"] == hashlib.sha256(site.export).hexdigest()
    assert [p.read_bytes() for p in raw_files(tmp_path)] == [site.export]
    assert table_rows(tmp_path) == []


def test_excel_file_without_a_workbook_does_not_stop_the_next(site, tmp_path):
    """openpyxl raises OSError for it, which must not pass for a problem with our disk."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
    site.export = out.getvalue()
    results = collect(tmp_path, VAHAN, [("fuel", 2026), ("maker", 2026)], attempts=1)
    assert ["export is damaged or incomplete" in r["error"] for r in results] == [True, True]
    assert len(records(tmp_path)) == 2


def test_table_for_the_wrong_year_makes_no_rows(site, tmp_path):
    [result] = collect(tmp_path, VAHAN, [("maker", 2025)], attempts=1)
    assert "asked for 'Maker Month Wise Data For All State (2025)'" in result["error"]
    assert table_rows(tmp_path) == []


def drop_connection(site, monkeypatch, times):
    plain_get, calls = site.get, []

    def get(url, **kwargs):
        calls.append(url)
        if len(calls) <= times:
            raise requests.ConnectionError("connection dropped")
        return plain_get(url, **kwargs)

    monkeypatch.setattr(site, "get", get)
    return calls


def test_dropped_connection_is_tried_again_after_a_wait(site, tmp_path, monkeypatch, clock):
    drop_connection(site, monkeypatch, times=1)
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        clock.now_is = datetime(2026, 12, 13, 16, 23, tzinfo=IST)

    [result] = collect(tmp_path, VAHAN, MAKER, wait=30, sleep=sleep)
    assert result["error"] is None
    assert waits == [30]
    assert [r["error"] for r in records(tmp_path)] == ["ConnectionError: connection dropped", None]


def test_gives_up_after_the_last_attempt_without_waiting(site, tmp_path, monkeypatch):
    calls = drop_connection(site, monkeypatch, times=99)
    waits = []
    [result] = collect(tmp_path, VAHAN, MAKER, attempts=3, sleep=waits.append)
    assert result["error"] == "ConnectionError: connection dropped"
    assert len(calls) == 3
    assert len(waits) == 2
    assert len(records(tmp_path)) == 3


def test_one_bad_table_does_not_stop_the_next(site, tmp_path):
    results = collect(tmp_path, VAHAN, [("fuel", 2026), ("maker", 2026)], attempts=1)
    assert [r["error"] is None for r in results] == [False, True]


def test_unexpected_error_does_not_stop_the_next(site, tmp_path, monkeypatch):
    real = vahan_feed.fetch_month_wise

    def fetch(dimension, *args, **kwargs):
        if dimension == "fuel":
            raise KeyError("surprise")
        return real(dimension, *args, **kwargs)

    monkeypatch.setattr(vahan_feed, "fetch_month_wise", fetch)
    results = collect(tmp_path, VAHAN, [("fuel", 2026), ("maker", 2026)], attempts=1)
    assert [r["error"] for r in results] == ["KeyError: 'surprise'", None]


@pytest.mark.parametrize("problem", [OSError("disk full"), ArchiveError("damaged")])
def test_storage_problem_stops_the_run(site, tmp_path, monkeypatch, problem):
    """Asking Vahan again cannot fix our disk."""
    def broken(*args):
        raise problem

    monkeypatch.setattr(collector, "save_raw", broken)
    with pytest.raises(type(problem)):
        collect(tmp_path, VAHAN, MAKER, sleep=lambda s: pytest.fail("tried again"))


def test_daily_tables_are_every_breakdown_for_this_year_and_last():
    """Last year's months still rise as late entries arrive."""
    assert sorted(daily_tables(NOW)) == sorted((d, y) for d in DIMENSIONS for y in (2025, 2026))


def test_command_collects_every_table(any_table, tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path)]) == 0
    assert {(r["dimension"], r["year"]) for r in records(tmp_path)} == set(daily_tables(NOW))
    assert "10 of 10 tables saved" in capsys.readouterr().out


def test_command_fails_when_a_table_fails(site, tmp_path, monkeypatch, capsys):
    only_tables(monkeypatch, [("fuel", 2026), ("maker", 2026)])
    monkeypatch.setattr(collector.time, "sleep", lambda s: None)
    assert main(["--data-dir", str(tmp_path)]) == 1
    printed = capsys.readouterr()
    assert "1 of 2 tables saved" in printed.out
    assert "FAILED Vahan fuel 2026" in printed.err


def test_command_needs_a_data_folder(capsys):
    with pytest.raises(SystemExit):
        main([])
    assert "--data-dir" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("now", "year", "believable"),
    [
        (datetime(2027, 1, 1, 9, 0, tzinfo=IST), 2027, True),
        (datetime(2027, 1, 1, 9, 0, tzinfo=IST), 2026, False),
        (datetime(2027, 2, 1, 9, 0, tzinfo=IST), 2027, False),
    ],
)
def test_empty_table_is_believed_only_in_january_of_its_year(
    any_table, tmp_path, clock, monkeypatch, now, year, believable
):
    """Otherwise a bad moment at Vahan would look as if every maker had vanished."""
    clock.now_is = now
    plain_post = any_table.post

    def empty_post(url, data, **kwargs):
        reply = plain_post(url, data, **kwargs)
        if reply.content:
            book = openpyxl.load_workbook(io.BytesIO(reply.content))
            book.active.delete_rows(5, 2)
            out = io.BytesIO()
            book.save(out)
            reply.content = out.getvalue()
        return reply

    any_table.panel = "rowCount:0"
    monkeypatch.setattr(any_table, "post", empty_post)
    [result] = collect(tmp_path, VAHAN, [("maker", year)], attempts=1)
    if believable:
        assert result["error"] is None
    else:
        assert "table is empty" in result["error"]
    assert len(list(tmp_path.glob("table/**/*.parquet"))) == believable


def test_good_run_is_reported_by_email(any_table, tmp_path, outbox):
    main(["--data-dir", str(tmp_path)])
    [mail] = outbox
    assert mail["Subject"] == "Vahan collector OK: 10 of 10 tables saved, 2026-12-13"


def test_run_with_failures_is_reported_by_email(site, tmp_path, monkeypatch, outbox):
    only_tables(monkeypatch, [("fuel", 2026), ("maker", 2026)])
    monkeypatch.setattr(collector.time, "sleep", lambda s: None)
    main(["--data-dir", str(tmp_path)])
    [mail] = outbox
    assert "Tables saved: 1 of 2" in mail.get_content()
    assert "- fuel 2026: VahanError: asked for" in mail.get_content()


def test_run_stopped_by_a_storage_problem_is_reported_before_it_fails(
    any_table, tmp_path, monkeypatch, outbox
):
    real = collector.save_raw
    saved = []

    def fills_up(root, content):
        if saved:
            raise OSError("disk full")
        saved.append(content)
        return real(root, content)

    monkeypatch.setattr(collector, "save_raw", fills_up)
    with pytest.raises(OSError, match="disk full"):
        main(["--data-dir", str(tmp_path)])
    [mail] = outbox
    assert "Tables saved: 1 of 10" in mail.get_content()
    assert "the run stopped here: OSError: disk full" in mail.get_content()


def test_email_is_sent_only_after_everything_is_saved(any_table, tmp_path, monkeypatch):
    on_disk = []
    monkeypatch.setattr(notify, "send", lambda mail: on_disk.append((len(records(tmp_path)),
                                                                     len(list(tmp_path.glob("table/**/*.parquet"))))))
    main(["--data-dir", str(tmp_path)])
    assert on_disk == [(10, 10)]


@pytest.mark.parametrize(
    "problem", [smtplib.SMTPAuthenticationError(535, b"rejected"), OSError("no internet"), KeyringError("locked"),
                EmailNotSet("no password saved")]
)
def test_email_problem_keeps_the_data_but_is_not_hidden(any_table, tmp_path, monkeypatch, capsys, problem):
    def broken(mail):
        raise problem

    monkeypatch.setattr(notify, "send", broken)
    assert main(["--data-dir", str(tmp_path)]) == 2
    assert len(records(tmp_path)) == 10
    printed = capsys.readouterr()
    assert "10 of 10 tables saved" in printed.out
    assert f"EMAIL NOT SENT: {type(problem).__name__}" in printed.err


def test_failed_table_outranks_a_failed_email(site, tmp_path, monkeypatch):
    def broken(mail):
        raise OSError("no internet")

    monkeypatch.setattr(notify, "send", broken)
    only_tables(monkeypatch, [("fuel", 2026)])
    monkeypatch.setattr(collector.time, "sleep", lambda s: None)
    assert main(["--data-dir", str(tmp_path)]) == 1


def upload_fails(monkeypatch):
    def broken(root, dataset, source):
        raise UploadError("offline")

    monkeypatch.setattr(collector, "upload", broken)


def test_nothing_is_uploaded_unless_asked(any_table, tmp_path, uploads, outbox):
    assert main(["--data-dir", str(tmp_path)]) == 0
    assert uploads == []
    assert "Upload: not set up" in outbox[0].get_content()


def test_upload_starts_after_every_table_is_saved(any_table, tmp_path, uploads, outbox, capsys):
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"]) == 0
    assert uploads == [("someone/archive", 10)]
    assert "Upload: 30 new files sent and checked" in outbox[0].get_content()
    assert "Upload: 30 new files sent and checked" in capsys.readouterr().out


def test_failed_upload_keeps_the_data_and_is_reported(any_table, tmp_path, monkeypatch, outbox, capsys):
    upload_fails(monkeypatch)
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"]) == 3
    assert len(records(tmp_path)) == 10
    [mail] = outbox
    assert mail["Subject"].startswith("Vahan collector UPLOAD FAILED: 10 of 10")
    assert "UPLOAD FAILED: offline" in capsys.readouterr().err


def test_failed_upload_outranks_a_failed_email(any_table, tmp_path, monkeypatch):
    def broken(mail):
        raise OSError("no internet")

    upload_fails(monkeypatch)
    monkeypatch.setattr(notify, "send", broken)
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"]) == 3


def test_failed_table_outranks_a_failed_upload(site, tmp_path, monkeypatch):
    upload_fails(monkeypatch)
    only_tables(monkeypatch, [("fuel", 2026)])
    monkeypatch.setattr(collector.time, "sleep", lambda s: None)
    assert main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"]) == 1


def test_run_stopped_by_a_storage_problem_still_uploads_what_was_saved(
    any_table, tmp_path, monkeypatch, uploads, outbox
):
    real = collector.save_raw
    saved = []

    def fills_up(root, content):
        if saved:
            raise OSError("disk full")
        saved.append(content)
        return real(root, content)

    monkeypatch.setattr(collector, "save_raw", fills_up)
    with pytest.raises(OSError, match="disk full"):
        main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"])
    assert uploads == [("someone/archive", 1)]
    assert "Upload: 30 new files sent" in outbox[0].get_content()


def test_email_gives_both_places_after_a_good_upload(any_table, tmp_path, outbox):
    main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"])
    text = outbox[0].get_content()
    assert f"- This PC: {tmp_path.resolve()}\n" in text
    assert "- Hugging Face (private): https://huggingface.co/datasets/someone/archive\n" in text


def test_email_leaves_out_hugging_face_if_the_upload_failed(any_table, tmp_path, monkeypatch, outbox):
    upload_fails(monkeypatch)
    main(["--data-dir", str(tmp_path), "--hf-dataset", "someone/archive"])
    text = outbox[0].get_content()
    assert f"- This PC: {tmp_path.resolve()}\n" in text
    assert "huggingface.co" not in text


def test_email_leaves_out_hugging_face_if_it_is_not_set_up(any_table, tmp_path, outbox):
    main(["--data-dir", str(tmp_path)])
    text = outbox[0].get_content()
    assert f"- This PC: {tmp_path.resolve()}\n" in text
    assert "huggingface.co" not in text
