"""The local web server behind the sector dashboard, over real HTTP on this PC."""

import mimetypes
import re

import pytest

from archive_maker import FLIGHTS, at, save, save_flights
from live_server import running
from openbb_vahan import dashboard
from openbb_vahan.dashboard import create_app, main
from openbb_vahan.feeds import FEEDS

MARUTI = "MARUTI SUZUKI INDIA LTD"


def year_of(november, december):
    return [100] * 10 + [november, december]


@pytest.fixture
def root(tmp_path, monkeypatch):
    for day, november in ((13, 200), (14, 210)):
        save(monkeypatch, tmp_path, at(day), {
            ("maker", 2026): {MARUTI: year_of(november, day)},
            ("fuel", 2026): {"PETROL": year_of(november, day)},
        })
    save_flights(monkeypatch, tmp_path, at(15), {"BIG AIR": year_of(9000, 1)})
    return tmp_path


@pytest.fixture
def site(root):
    """The running server. Returns a function that gets a path."""
    with running(create_app(root, {**FEEDS, "flights": FLIGHTS})) as get:
        yield get


def maruti(view):
    return view["sectors"][0]["companies"][0]


def test_overview_is_the_latest_by_default(site):
    assert maruti(site("/api/overview").json())["value"] == 210


def test_overview_can_be_replayed(site):
    reply = site("/api/overview", params={"as_of": at(13).isoformat()})
    assert maruti(reply.json())["value"] == 200


@pytest.mark.parametrize(
    ("path", "params", "check"),
    [
        ("/api/runs", {}, lambda r: len(r) == 2),
        ("/api/company", {"symbol": "MARUTI"}, lambda r: r["months"][-2]["value"] == 210),
        ("/api/revisions", {"symbol": "MARUTI", "month": "2026-11"}, lambda r: [p["value"] for p in r] == [200, 210]),
        ("/api/compare", {"start": at(13).isoformat(), "end": at(14).isoformat()}, lambda r: len(r["changes"]) == 2),
        ("/api/breakdown", {"dimension": "fuel"}, lambda r: r["rows"][0]["name"] == "PETROL"),
    ],
)
def test_each_view_has_its_data(site, path, params, check):
    assert check(site(path, params=params).json())


def test_feed_list_describes_each_feed_and_what_it_holds(site):
    feeds = {feed["id"]: feed for feed in site("/api/feeds").json()}
    vahan, flights = feeds["vahan"], feeds["flights"]
    assert set(feeds) == {*FEEDS, "flights"}
    assert (vahan["id"], vahan["name"], vahan["status"]["collections"]) == ("vahan", "Vehicle registrations", 2)
    assert (flights["id"], flights["status"]["collections"]) == ("flights", 1)
    assert (vahan["number"], flights["number"]) == (1, 90)


def test_a_damaged_feed_does_not_hide_the_others(site, root):
    for path in root.glob("table/source=flights/**/*.parquet"):
        path.unlink()
    feeds = {feed["id"]: feed for feed in site("/api/feeds").json()}
    vahan, flights = feeds["vahan"], feeds["flights"]
    assert (vahan["status"]["collections"], vahan["problem"]) == (2, None)
    assert flights["status"] is None
    assert "missing from the archive" in flights["problem"]


def test_every_view_can_ask_for_another_feed(site):
    assert maruti(site("/api/overview", params={"feed": "flights"}).json())["value"] == 9000
    assert site("/api/runs", params={"feed": "flights"}).json()[0]["saved"] == 1


def test_number_can_be_verified(site):
    snapshot = site("/api/company", params={"symbol": "MARUTI"}).json()["months"][0]["snapshot"]
    assert site("/api/verify", params={"snapshot_id": snapshot["id"]}).json()["matches"] is True


def test_export_downloads_as_csv(site):
    reply = site("/api/export.csv", params={"as_of": at(13).isoformat()})
    assert reply.headers["content-type"].startswith("text/csv")
    assert 'filename="asofdata_vahan_20261213T2000.csv"' in reply.headers["content-disposition"]
    assert reply.text.startswith("nse_symbol,company,isin")


@pytest.mark.parametrize(
    ("path", "params", "status"),
    [
        ("/api/company", {"symbol": "NOSUCH"}, 404),
        ("/api/overview", {"as_of": at(1).isoformat()}, 404),
        ("/api/overview", {"feed": "nosuch"}, 404),
        ("/api/overview", {"as_of": "2026-12-14T00:00:00"}, 400),
        ("/api/compare", {"start": at(14).isoformat(), "end": at(13).isoformat()}, 400),
        ("/api/overview", {"as_of": "yesterday"}, 422),
    ],
)
def test_bad_questions_get_a_clear_answer(site, path, params, status):
    reply = site(path, params=params)
    assert reply.status_code == status
    assert reply.json()["detail"]


def test_damaged_archive_is_reported(site, root):
    for path in root.glob("table/**/*.parquet"):
        path.unlink()
    reply = site("/api/overview")
    assert reply.status_code == 500
    assert "missing from the archive" in reply.json()["detail"]


@pytest.mark.parametrize(
    ("path", "kind"), [("/", "text/html"), ("/app.js", "javascript"), ("/charts.js", "javascript"), ("/dom.js", "javascript"),
                       ("/logic.js", "javascript"), ("/tables.js", "javascript"), ("/figures.js", "javascript"),
                       ("/desk.js", "javascript"), ("/pieces.js", "javascript"), ("/feed.js", "javascript"),
                       ("/style.css", "text/css"),
                       ("/strategy/", "text/html"), ("/strategy/app.js", "javascript"), ("/strategy/pages.js", "javascript"),
                       ("/strategy/style.css", "text/css")]
)
def test_page_and_its_files_are_served(site, path, kind):
    reply = site(path)
    assert reply.status_code == 200
    assert kind in reply.headers["content-type"]


def test_strategy_analytics_has_a_tab(site):
    tabs = site("/").text.split('<nav id="tabs"')[1].split("</nav>")[0]
    assert 'href="strategy/"' in tabs
    assert "Strategy Analytics" in tabs
    assert "<title>Strategy Analytics</title>" in site("/strategy/").text


def test_no_feed_has_a_page_of_its_own(site):
    """Feeds are listed under Feeds and open in the one Workbench. Strategy Analytics is our results, not a feed."""
    assert {path.name for path in dashboard.STATIC.iterdir() if path.is_dir()} == {"strategy"}
    links = re.findall(r'<a href="([^"]+)"', site("/").text.split('<nav id="tabs"')[1].split("</nav>")[0])
    assert links == ["strategy/"]
    assert site("/oil/").status_code == 404


def test_scripts_run_even_if_windows_calls_them_plain_text(root, monkeypatch):
    """Some Windows PCs have .js registered as text, and browsers then refuse to run it."""
    monkeypatch.setattr(mimetypes, "_db", None)
    mimetypes.init()
    mimetypes.add_type("text/plain", ".js")
    create_app(root)
    assert mimetypes.guess_type("app.js")[0] == "text/javascript"


def test_page_may_only_load_its_own_files(site):
    """So nothing is fetched from, or sent to, anyone else."""
    assert "default-src 'self'" in site("/").headers["content-security-policy"]


def test_other_host_names_are_refused(site):
    """A web page elsewhere could otherwise point its own name at this PC and read the data."""
    assert site("/api/runs", headers={"Host": "evil.example"}).status_code == 400


def test_command_listens_on_this_pc_only(root, monkeypatch):
    calls = []
    monkeypatch.setattr(dashboard.uvicorn, "run", lambda app, **kwargs: calls.append(kwargs))
    assert main(["--data-dir", str(root), "--port", "7400"]) == 0
    assert (calls[0]["host"], calls[0]["port"]) == ("127.0.0.1", 7400)


def test_command_explains_a_missing_archive(tmp_path, capsys):
    assert main(["--data-dir", str(tmp_path / "nowhere")]) == 1
    assert "run the collector first" in capsys.readouterr().err
