"""Shared test set-up: no network, and a stand-in for the Vahan site built on saved data."""

import re
import socket
from pathlib import Path

import pytest

from openbb_vahan import client

ROOT = Path(__file__).resolve().parent.parent
EXPORT = ROOT / "probe_export.xlsx"  # the real Vahan export saved on 13 Dec 2026
EXPORT_ROWS = 2118

LOCAL = {"127.0.0.1", "::1", "localhost"}  # Windows needs these to start an event loop


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Fail any test that tries to reach the network, even if the code catches the error."""
    attempts = []

    def guard(real, host_of):
        def wrapped(*args, **kwargs):
            host = host_of(args)
            if host not in LOCAL:
                attempts.append(host)
                pytest.fail(f"test tried to use the network: {host}")
            return real(*args, **kwargs)

        return wrapped

    def address_host(args):
        return args[1][0] if isinstance(args[1], tuple) else args[1]

    monkeypatch.setattr(socket, "getaddrinfo", guard(socket.getaddrinfo, lambda a: a[0]))
    monkeypatch.setattr(socket.socket, "connect", guard(socket.socket.connect, address_host))
    monkeypatch.setattr(socket.socket, "connect_ex", guard(socket.socket.connect_ex, address_host))
    yield attempts
    if attempts:
        pytest.fail(f"test tried to use the network: {attempts}")


@pytest.fixture(autouse=True)
def empty_cache():
    client._cache.clear()
    yield
    client._cache.clear()


# Hand-written: it has only the parts of the real page that client.py reads.
PAGE = f"""
<form id="{client.FORM}" action="/vahan4dashboard/vahan/view/reportview.xhtml">
  <input type="hidden" name="javax.faces.ViewState" value="state-0">
  <select id="j_idt30_input" name="j_idt30_input"><option value="A">Actual Value</option></select>
  <select id="j_idt36_input" name="j_idt36_input">
    <option value="-1">All States</option><option value="MH">Maharashtra</option>
  </select>
  <button id="j_idt65" onclick="ab('combTablePnl groupingTable')">Refresh</button>
</form>
"""


class Reply:
    def __init__(self, text="", content=b""):
        self.text, self.content = text, content

    def raise_for_status(self):
        pass


class FakeSite:
    """Answers like the dashboard. Tests change its parts to act out a broken page."""

    def __init__(self):
        self.headers = {}
        self.page = PAGE
        self.panel = f"<script>rowCount:{EXPORT_ROWS}</script>"
        self.export = EXPORT.read_bytes()
        self.posts = []

    def get(self, url, **kwargs):
        return Reply(self.page)

    def post(self, url, data, **kwargs):
        self.posts.append(data)
        if "groupingTable:xls" in data:
            return Reply(content=self.export)
        xml = (
            '<update id="j_id1:javax.faces.ViewState:0">'
            f"<![CDATA[state-{len(self.posts)}]]></update>"
        )
        if data["javax.faces.source"] == "j_idt65" and self.panel is not None:
            xml += f'<update id="combTablePnl"><![CDATA[{self.panel}]]></update>'
        return Reply(xml)

    def replace_in_page(self, old, new):
        self.page, n = re.subn(re.escape(old), new, self.page)
        assert n, f"{old!r} is not in the page"


@pytest.fixture
def site(monkeypatch):
    fake = FakeSite()
    monkeypatch.setattr(client.requests, "Session", lambda: fake)
    return fake
