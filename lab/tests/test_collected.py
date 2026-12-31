"""Reading what the collector saved, from its private dataset. The dataset here is made up."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import keyring
import pandas as pd
import pytest

from lab import collected
from lab.collected import Collected, CollectedError, connect

NOON = "2026-12-30T12:00:00+05:30"


def value(item, amount, known=NOON, **more):
    return {"dataset": "crude", "item": item, "company": None, "period_type": "month", "period": "2026-11", "is_total": False,
            "value": amount, "unit": "tonnes", "known_at": known, "version": 1} | more


class FakeHub:
    """A dataset with one version. It answers the questions that the lab asks."""

    def __init__(self, files):
        self.files, self.downloads, self.broken, self.private = files, [], False, True

    def dataset_info(self, dataset, timeout):
        if self.broken:
            raise ConnectionError("no answer for hf_secret123")
        return SimpleNamespace(sha="v1", private=self.private)

    def list_repo_tree(self, dataset, folder, *, repo_type, revision, recursive):
        assert (repo_type, revision, recursive) == ("dataset", "v1", True)
        return [self._about(name) for name in self.files if name.startswith(f"{folder}/")]

    def get_paths_info(self, dataset, names, *, repo_type, revision):
        return [self._about(name) for name in names if name in self.files]

    def _about(self, name):
        content = self.files[name]
        blob = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
        return SimpleNamespace(path=name, blob_id=blob, lfs=None)

    def hf_hub_download(self, dataset, name, *, repo_type, revision, local_dir):
        self.downloads.append(name)
        path = Path(local_dir) / "file"
        path.write_bytes(self.files[name] if not self.broken else b"cut off")
        return str(path)


def text(rows):
    return json.dumps(rows).encode()


CATALOGUE = {"feeds": [
    {"number": 1, "id": "cars", "name": "Cars", "files": {"tables": "table/source=cars", "values": None}},
    {"number": 4, "id": "oil", "name": "Oil", "files": {"tables": "table/source=oil", "values": "exports/oil"}}]}


@pytest.fixture
def parquet(tmp_path):
    def make(amount):
        path = tmp_path / "made.parquet"
        pd.DataFrame({"entity": ["A"], "value": [amount], "period_start": [pd.Timestamp("2026-11-01")],
                      "known_at": [pd.Timestamp(NOON)]}).to_parquet(path)
        return path.read_bytes()

    return make


@pytest.fixture
def hub(parquet):
    start = "table/source=cars/known_month=2026-12/cars-2026"
    return FakeHub({
        "catalogue.json": text(CATALOGUE),
        "exports/oil/crude/2026-27.json": text([value("A", 1), value("B", 2)]),
        "exports/oil/price/2026-27.json": text([value("P", 70, dataset="price")]),
        "exports/oil/said/2026-27.json": text([{"said": "yes", "review": "approved", "first_seen_at": NOON},
                                               {"said": "no", "review": "draft", "first_seen_at": NOON}]),
        f"{start}1229T200000000000-maker-2026-ALL-try1.parquet": parquet(5),
        f"{start}1230T200000000000-maker-2026-ALL-try2.parquet": parquet(6),
        f"{start}1230T200000000000-fuel-2026-ALL-try1.parquet": parquet(7),
    })


@pytest.fixture
def data(hub, tmp_path):
    return Collected(hub, tmp_path / "cache")


def test_every_feed_in_the_catalogue_is_listed(data):
    assert [(feed["number"], feed["name"]) for feed in data.feeds] == [(1, "Cars"), (4, "Oil")]


def test_a_feeds_values_come_with_the_day_each_was_known(data):
    found = data.values("oil", "crude")
    assert found[["item", "value"]].values.tolist() == [["A", 1], ["B", 2]]
    assert found["known_at"].tolist() == [pd.Timestamp(NOON)] * 2


def test_a_feed_without_value_files_gives_the_newest_copy_of_each_table(data):
    found = data.values("cars")
    assert sorted(found["value"]) == [6, 7]
    assert found["known_at"].notna().all()


def test_every_feed_can_be_read(data):
    for feed in data.feeds:
        assert data.values(feed["id"])["known_at"].notna().all()


def test_only_approved_sentences_are_read(data):
    assert data.values("oil", "said")["said"].tolist() == ["yes"]


def test_a_value_without_the_day_it_was_known_is_refused(hub, tmp_path):
    hub.files["exports/oil/crude/2026-27.json"] = text([value("A", 1, known=None)])
    with pytest.raises(CollectedError, match="when it was known"):
        Collected(hub, tmp_path).values("oil")


def test_each_copy_of_a_table_has_its_time(data):
    copies = data.copies("cars", "maker")
    assert [(copy.year, str(copy.known_at)) for copy in copies] == [
        (2026, "2026-12-29 20:00:00+05:30"), (2026, "2026-12-30 20:00:00+05:30")]


def test_a_file_is_downloaded_once(hub, tmp_path):
    for _ in range(2):
        Collected(hub, tmp_path).values("oil", "crude")
    assert hub.downloads.count("exports/oil/crude/2026-27.json") == 1


def test_a_damaged_copy_on_this_pc_is_downloaded_again(hub, tmp_path):
    Collected(hub, tmp_path).values("oil", "crude")
    for path in tmp_path.glob("*"):
        path.write_bytes(b"damaged")
    assert Collected(hub, tmp_path).values("oil", "crude")["value"].tolist() == [1, 2]


def test_a_dataset_that_cannot_be_read_is_said_even_with_old_files_here(hub, tmp_path):
    Collected(hub, tmp_path).values("oil")
    hub.broken = True
    with pytest.raises(CollectedError, match="could not be read") as told:
        Collected(hub, tmp_path)
    assert "secret123" not in str(told.value)


def test_a_file_that_arrives_damaged_is_refused(hub, tmp_path):
    data = Collected(hub, tmp_path)
    hub.broken = True
    with pytest.raises(CollectedError, match="intact"):
        data.values("oil")


def test_a_public_dataset_is_refused(hub, tmp_path):
    hub.private = False
    with pytest.raises(CollectedError, match="not private"):
        Collected(hub, tmp_path)


def test_says_when_there_is_no_catalogue_yet(hub, tmp_path):
    del hub.files["catalogue.json"]
    with pytest.raises(CollectedError, match="next run of the collector"):
        Collected(hub, tmp_path)


def test_an_unknown_feed_is_an_error(data):
    with pytest.raises(CollectedError, match="no feed called boats"):
        data.values("boats")


def test_the_token_comes_from_the_password_store(hub, tmp_path, monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, name: f"{service}/{name}")
    monkeypatch.setattr(collected, "HfApi", lambda token: setattr(hub, "token", token) or hub)
    connect(tmp_path)
    assert hub.token == "asofdata-lab/hugging-face"


def test_without_a_token_it_says_how_to_save_one(tmp_path, monkeypatch):
    monkeypatch.setattr(keyring, "get_password", lambda service, name: None)
    with pytest.raises(CollectedError, match="keyring set asofdata-lab hugging-face"):
        connect(tmp_path)
