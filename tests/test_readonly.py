"""Proof that the server can never send a write request to Tally."""

import re
import urllib.request
from pathlib import Path

import anyio
import pytest
from tallypy.xmlreq import import_request, is_import_request, ledger_message, version_request

from tally_compliance_mcp.server import create_server
from tally_compliance_mcp.tally import ReadOnlyTallyClient, ReadOnlyViolation
from tally_compliance_mcp.testing import sample_config

SRC = Path(__file__).resolve().parents[1] / "src" / "tally_compliance_mcp"

WRITE_PAYLOADS = [
    import_request("All Masters", [ledger_message("X", "Sundry Debtors")], "Patmon"),
    import_request("Vouchers", ["<VOUCHER/>"], None),
    "<ENVELOPE><HEADER><TALLYREQUEST>Export</TALLYREQUEST></HEADER><BODY><TALLYMESSAGE><LEDGER/></TALLYMESSAGE></BODY></ENVELOPE>",
    "<ENVELOPE><BODY><importdata/></BODY></ENVELOPE>",
    "<ENVELOPE><HEADER><TALLYREQUEST>  Import Data </TALLYREQUEST></HEADER></ENVELOPE>",
]


@pytest.mark.parametrize("xml", WRITE_PAYLOADS)
def test_client_refuses_every_write_shape_before_any_network_call(xml, monkeypatch):
    calls = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError))
    client = ReadOnlyTallyClient(port=1, retries=0)
    with pytest.raises(ReadOnlyViolation):
        client.post(xml)
    assert calls == []  # refused before reaching the network


def test_write_methods_disabled():
    client = ReadOnlyTallyClient(port=1, retries=0)
    with pytest.raises(ReadOnlyViolation):
        client.create_ledger("X", "Sundry Debtors")
    with pytest.raises(ReadOnlyViolation):
        client.post_voucher(None)


def test_read_requests_pass_the_guard():
    assert not is_import_request(version_request())


def test_running_every_tool_sends_only_reads(dirty_server, tmp_path, monkeypatch):
    """Call all 14 tools through MCP and capture every HTTP body that leaves the process."""
    sent = []
    real = urllib.request.urlopen

    def spy(req, *a, **k):
        sent.append(req.data.decode("utf-8"))
        return real(req, *a, **k)

    monkeypatch.setattr(urllib.request, "urlopen", spy)
    from .test_server import call, two_b_file

    server = create_server(overrides=sample_config(str(tmp_path), dirty_server.port), use_env=False)
    g2b = two_b_file(tmp_path)

    async def go():
        names = ["tally_status", "check_party_gstins", "check_gst_tax_type", "check_old_gst_rates", "check_hsn",
                 "check_tds_missed", "check_cash_payments", "check_msme_43bh", "check_duplicates",
                 "check_negative_balances", "health_report"]
        for n in names:
            await call(server, n, {} if n == "tally_status" else {"period": "2025-10"})
        await call(server, "reconcile_2b", {"gstr2b_path": str(g2b), "period": "2025-10"})
        await call(server, "build_gstr1", {"period": "2025-10"})
        await call(server, "upcoming_due_dates", {"days": 10})

    anyio.run(go)
    assert len(sent) > 10
    assert not any(is_import_request(b) for b in sent)
    assert not any(is_import_request(b) for b in dirty_server.requests)
    assert all("<TALLYREQUEST>Export</TALLYREQUEST>" in b for b in sent)


def test_source_never_builds_write_requests():
    """No module in the package builds Import envelopes or calls tallypy's write methods."""
    pattern = re.compile(r"(?<!is_)import_request\(|ledger_message|voucher_message|\.create_ledger\(|\.post_voucher\(")
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name == "tally.py":
            text = re.sub(r"def (create_ledger|post_voucher)", "", text)  # the disabled overrides
        if pattern.search(text):
            offenders.append(path.name)
    assert offenders == []


def test_books_always_use_read_only_client(cfg):
    from tally_compliance_mcp.tally import Books

    assert isinstance(Books(cfg).client, ReadOnlyTallyClient)
