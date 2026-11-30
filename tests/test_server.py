"""MCP-level tests: tools, prompts and error messages through an in-memory MCP client."""

import json
from datetime import date

import anyio
import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from tally_compliance_mcp.server import create_server
from tally_compliance_mcp.testing import COMPANY, ComplianceMockServer, dirty_books, sample_config

TOOLS = {"tally_status", "check_party_gstins", "check_gst_tax_type", "check_old_gst_rates", "check_hsn",
         "check_tds_missed", "check_cash_payments", "check_msme_43bh", "check_duplicates", "check_negative_balances",
         "reconcile_2b", "build_gstr1", "upcoming_due_dates", "health_report"}


async def call(server, name, args):
    async with create_connected_server_and_client_session(server._mcp_server) as client:
        r = await client.call_tool(name, args)
        assert not r.isError, r.content
        return json.loads(r.content[0].text)


def call_sync(server, name, args=None):
    return anyio.run(call, server, name, args or {})


def two_b_file(tmp_path):
    """A GSTR-2B for Oct-2025 matching the dirty books' purchases."""
    def inv(inum, dt, txval, tax):
        return {"inum": inum, "dt": dt, "val": txval + 2 * tax, "itcavl": "Y",
                "items": [{"txval": txval, "igst": 0, "cgst": tax, "sgst": tax, "cess": 0}]}
    data = {"data": {"gstin": "27AAACR5055K1Z7", "rtnprd": "102025", "docdata": {"b2b": [
        {"ctin": "27AAFCK1234M1ZG", "trdnm": "Kumar Suppliers",
         "inv": [inv("KS/101", "30-09-2025", 40000, 3600), inv("KS/115", "19-10-2025", 9000, 810)]},
        {"ctin": "27AAKFV1234C1ZF", "trdnm": "Vikas Consultants", "inv": [inv("VC-9", "12-10-2025", 1000, 90)]},
    ]}}}
    p = tmp_path / "gstr2b_102025.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


@pytest.fixture
def server(dirty_server, tmp_path):
    return create_server(overrides=sample_config(str(tmp_path / "out"), dirty_server.port), use_env=False)


def test_tools_and_prompts_registered(server):
    async def go():
        async with create_connected_server_and_client_session(server._mcp_server) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            prompts = {p.name for p in (await client.list_prompts()).prompts}
            text = (await client.get_prompt("monthly_gst_review", {"period": "2025-10"})).messages[0].content.text
            return tools, prompts, text
    tools, prompts, text = anyio.run(go)
    assert tools == TOOLS
    assert prompts == {"monthly_gst_review", "tds_review", "pre_audit_checklist"}
    assert "check_gst_tax_type" in text and "2025-10" in text


def test_mcpb_manifest_matches_server():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "mcpb"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assert {t["name"] for t in manifest["tools"]} == TOOLS
    assert manifest["server"]["entry_point"] == "server/main.py"
    assert manifest["author"]["name"] == "Himanshu Dhyani" and "Rihu20" in manifest["repository"]["url"]
    env = manifest["server"]["mcp_config"]["env"]
    assert {"TALLY_HOST", "TALLY_PORT", "TALLY_COMPANY", "COMPANY_GSTIN", "TALLY_COMPLIANCE_CONFIG"} <= set(env)
    main = (root / "server" / "main.py").read_text(encoding="utf-8")
    assert "site.addsitedir" in main  # pywin32 needs its .pth file processed


def test_tally_status(server):
    r = call_sync(server, "tally_status")
    assert r["reachable"] and r["open_companies"] == [COMPANY] and r["selected_company"] == COMPANY
    assert r["tally_version"] == "TallyPrime Mock 5.0" and r["books_period"]["books_from"] == "2025-04-01"
    assert r["read_only"] is True


def test_check_tool_via_mcp(server):
    r = call_sync(server, "check_gst_tax_type", {"period": "October 2025"})
    assert r["ok"] and r["counts"]["HIGH"] == 2 and r["period"] == {"from": "2025-10-01", "to": "2025-10-31"}


@pytest.mark.parametrize("args", [{"period": "2025-10"}, {"period": "102025"}, {"period": "Oct-2025"},
                                  {"from_date": "2025-10-01", "to_date": "2025-10-31"}])
def test_period_formats(server, args):
    assert call_sync(server, "check_old_gst_rates", args)["counts"]["HIGH"] == 1


def test_bad_period_is_a_clear_error(server):
    r = call_sync(server, "check_hsn", {"period": "sometime"})
    assert r["ok"] is False and r["error"] == "bad_input" and "not understood" in r["message"]


def test_health_report_tool(server, tmp_path):
    r = call_sync(server, "health_report", {"period": "2025-10"})
    assert r["ok"] and r["company"] == COMPANY and 0 <= r["score"] <= 100 and r["grade"] == "D"
    assert r["counts"]["HIGH"] >= 12
    assert {c["check"] for c in r["checks"]} == TOOLS - {"tally_status", "reconcile_2b", "build_gstr1",
                                                         "upcoming_due_dates", "health_report"}
    assert r["excel_report"].endswith(".xlsx")


def test_reconcile_2b_tool(server, tmp_path):
    r = call_sync(server, "reconcile_2b", {"gstr2b_path": str(two_b_file(tmp_path)), "period": "2025-10"})
    s = r["summary"]
    assert (s["matched"], s["mismatched"], s["only_in_2b"], s["only_in_books"]) == (1, 1, 1, 1)
    assert any(f["severity"] == "HIGH" and "KS/101" in f["rule"] for f in r["findings"])  # the duplicate entry
    assert r["excel_report"].endswith(".xlsx")
    missing = call_sync(server, "reconcile_2b", {"gstr2b_path": str(tmp_path / "nope.json"), "period": "2025-10"})
    assert missing["ok"] is False and missing["error"] == "file_not_found"


def test_build_gstr1_tool(server):
    r = call_sync(server, "build_gstr1", {"period": "2025-10"})
    assert r["gstr1_json"].endswith("GSTR1_27AAACR5055K1Z7_102025.json")
    msgs = " ".join(f["rule"] for f in r["findings"])
    assert "HSN" in msgs  # Unnamed Item has no HSN; Steel Utensil 4-digit
    assert "IGST" in msgs  # SI-003 IGST on intra-state
    assert r["documents"] == 7
    assert call_sync(server, "build_gstr1", {"period": "2025-26"})["error"] == "period_not_a_month"


def test_upcoming_due_dates_tool(server):
    r = call_sync(server, "upcoming_due_dates", {"days": 400, "categories": ["GST"]})
    assert r["ok"] and r["due_dates"] and all(d["category"] == "GST" for d in r["due_dates"])
    assert any("GSTR-3B" in d["name"] for d in r["due_dates"])


def test_block_numpy(monkeypatch):
    import sys

    from tally_compliance_mcp.server import _block_numpy

    monkeypatch.delitem(sys.modules, "numpy", raising=False)
    monkeypatch.delenv("TALLY_COMPLIANCE_ALLOW_NUMPY", raising=False)
    assert _block_numpy() is True and sys.modules["numpy"] is None
    with pytest.raises(ImportError):
        import numpy  # noqa: F401
    monkeypatch.delitem(sys.modules, "numpy")
    monkeypatch.setenv("TALLY_COMPLIANCE_ALLOW_NUMPY", "1")
    assert _block_numpy() is False and "numpy" not in sys.modules


def test_openpyxl_works_without_numpy(tmp_path):
    """The server process blocks numpy; openpyxl must still write workbooks then."""
    import subprocess
    import sys

    code = ("import sys; sys.modules['numpy'] = None; from openpyxl import Workbook; wb = Workbook(); "
            "wb.active.append([1, 2.5, 'x']); wb.save(sys.argv[1]); print('ok')")
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path / "t.xlsx")], capture_output=True, text=True,
                         timeout=600)
    assert out.stdout.strip() == "ok", out.stderr


def test_prewarm_is_synchronous_and_starts_no_threads():
    import sys
    import threading

    from tally_compliance_mcp.server import HEAVY_MODULES, _prewarm

    before = threading.active_count()
    _prewarm()
    assert threading.active_count() == before  # no background import thread (deadlocked on Windows)
    assert all(m in sys.modules for m in HEAVY_MODULES)


# ------------------------------------------------------------ error messages
def test_tally_not_running():
    server = create_server(overrides={"tally": {"port": 1, "retries": 0, "timeout_seconds": 1}}, use_env=False)
    r = call_sync(server, "tally_status")
    assert r["ok"] is False and r["error"] == "tally_not_reachable"
    assert "F1 (Help) > Settings > Connectivity" in " ".join(r["how_to_fix"])


def test_no_company_open(tmp_path):
    data = dirty_books()
    data["companies"] = []
    with ComplianceMockServer(data) as srv:
        server = create_server(overrides={"tally": {"port": srv.port, "retries": 0}}, use_env=False)
        r = call_sync(server, "check_hsn", {"period": "2025-10"})
        assert r["error"] == "no_company_open" and "No company is open" in r["message"]
        status = call_sync(server, "tally_status")
        assert status["open_companies"] == [] and status["notes"]


def test_wrong_company_name(dirty_server, tmp_path):
    server = create_server(overrides={**sample_config(str(tmp_path), dirty_server.port),
                                      "tally": {"port": dirty_server.port, "company": "Ghost Ltd", "retries": 0}},
                           use_env=False)
    r = call_sync(server, "check_hsn", {"period": "2025-10"})
    assert r["error"] == "no_company_open" and "Ghost Ltd" in r["message"] and COMPANY in r["message"]


def test_xml_port_answers_something_else(server, dirty_server):
    dirty_server.raw_response = "<html>Not Tally</html"
    r = call_sync(server, "tally_status")
    assert r["error"] == "not_tally_xml"


def test_educational_mode_message(server, dirty_server):
    dirty_server.raw_response = ("<ENVELOPE><BODY><DATA><LINEERROR>Date is not allowed in Educational Mode"
                                 "</LINEERROR></DATA></BODY></ENVELOPE>")
    r = call_sync(server, "tally_status")
    assert r["error"] == "educational_mode" and "1, 2, 31" in r["message"]
