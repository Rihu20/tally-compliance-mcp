"""Every check finds its planted problem in the dirty books, and nothing in the clean books."""

from datetime import date

import pytest

from tally_compliance_mcp.checks import ALL_CHECKS
from tally_compliance_mcp.config import deep_merge

from .conftest import OCT


def run(name, books, cfg, period=OCT):
    return ALL_CHECKS[name](books, cfg, *period).to_dict()


def rules(r):
    return [f["rule"] for f in r["findings"]]


def by(r, key, value):
    return [f for f in r["findings"] if f.get(key) == value]


# --------------------------------------------------------------- finding shape
def test_finding_shape(books, cfg):
    f = run("check_gst_tax_type", books, cfg)["findings"][0]
    assert set(f) >= {"severity", "date", "voucher_type", "voucher_number", "party", "amount", "rule", "source",
                      "suggested_fix", "details"}
    assert f["severity"] in ("HIGH", "MEDIUM", "LOW") and f["source"] and f["suggested_fix"]


# ---------------------------------------------------------------- 2. parties
def test_party_gstins(books, cfg):
    r = run("check_party_gstins", books, cfg)
    assert any("Check digit" in f["rule"] and f["severity"] == "HIGH" for f in by(r, "party", "Bad GSTIN Co"))
    gupta = by(r, "party", "Gupta Traders")
    assert gupta and "differs from ledger state 'Karnataka'" in gupta[0]["rule"] and gupta[0]["severity"] == "HIGH"
    over = by(r, "party", "Overpaid Vendor")
    assert len(over) == 1 and "Invalid PAN" in over[0]["rule"]
    assert any("No PAN and no GSTIN" in f["rule"] for f in by(r, "party", "No PAN Vendor"))
    assert all(f["severity"] == "LOW" for f in by(r, "party", "Walk-in Customer"))
    assert not by(r, "party", "Sharma Electronics")  # Prime 3.0 GST format read correctly


def test_missing_gstin_severity_configurable(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, gst={"missing_gstin_severity": "MEDIUM"})
    r = run("check_party_gstins", Books(c), c)
    assert by(r, "party", "Walk-in Customer")[0]["severity"] == "MEDIUM"


# ------------------------------------------------------------- 3. tax type
def test_gst_tax_type(books, cfg):
    r = run("check_gst_tax_type", books, cfg)
    nums = {f["voucher_number"]: f for f in r["findings"]}
    assert set(nums) == {"SI-003", "SI-004"}
    assert "IGST charged" in nums["SI-003"]["rule"] and "CGST+SGST charged" in nums["SI-004"]["rule"]
    assert nums["SI-004"]["party"] == "Delhi Distributors" and nums["SI-004"]["amount"] == 30000.0


def test_tax_type_needs_company_state(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, company={"gstin": ""})
    r = run("check_gst_tax_type", Books(c), c)  # falls back to the GSTIN Tally reports for the company
    assert len(r["findings"]) == 2


# ------------------------------------------------------------ 4. old rates
def test_old_gst_rates(books, cfg):
    r = run("check_old_gst_rates", books, cfg)
    assert [f["voucher_number"] for f in r["findings"]] == ["SI-002"]
    assert r["findings"][0]["details"]["rate"] == 12.0 and "GST 2.0" in r["findings"][0]["rule"]


def test_old_rates_ignored_before_gst2(books, cfg):
    r = run("check_old_gst_rates", books, cfg, (date(2025, 9, 1), date(2025, 9, 21)))
    assert r["findings"] == []


# ------------------------------------------------------------------- 5. HSN
def test_hsn(books, cfg):
    r = run("check_hsn", books, cfg)
    assert any(f["details"].get("stock_item") == "Unnamed Item" and f["severity"] == "HIGH" for f in r["findings"])
    assert any(f["voucher_number"] == "SI-005" for f in r["findings"])
    short = [f for f in r["findings"] if f["details"].get("hsn") == "7323"]
    assert short and short[0]["severity"] == "MEDIUM" and "6 required" in short[0]["rule"]
    assert not any(f["details"].get("stock_item") == "LED TV 43in" for f in r["findings"])  # Prime 3.0 HSN block


def test_hsn_small_taxpayer_needs_4_digits(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, company={"aato_crore": 3})
    r = run("check_hsn", Books(c), c)
    assert not any(f["details"].get("hsn") == "7323" for f in r["findings"])


# ------------------------------------------------------------------- 6. TDS
def test_tds_missed(books, cfg):
    r = run("check_tds_missed", books, cfg)
    ramesh = by(r, "party", "Ramesh Transport")[0]
    assert ramesh["severity"] == "HIGH" and ramesh["amount"] == 1080.0 and ramesh["voucher_number"] == "JV-001"
    assert ramesh["details"]["payments_fy_to_date"] == 108000.0
    mehta = by(r, "party", "CA Mehta & Co")[0]
    assert mehta["severity"] == "MEDIUM" and mehta["amount"] == 3000.0 and mehta["details"]["tds_deducted"] == 3000.0
    assert not by(r, "party", "Landlord Singh") and not by(r, "party", "No PAN Vendor")  # below thresholds
    assert r["unmapped_ledgers"] == [{"ledger": "Consultancy Charges", "amount": 40000.0, "vouchers": 1,
                                      "parties": ["Vikas Consultants"]}]
    assert any("194Q" in n for n in r["notes"])


def test_tds_194q_when_turnover_above_10cr(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, tds={"buyer_turnover_above_10cr": True})
    r = run("check_tds_missed", Books(c), c)
    assert not any("194Q" in n for n in r["notes"])  # purchases (Rs 90,000) are below Rs 50 lakh: no finding
    assert not by(r, "party", "Kumar Suppliers")


def test_tds_no_mapping_note(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path)
    c["tds"]["ledger_sections"] = {}
    r = run("check_tds_missed", Books(c), c)
    assert r["findings"] == [] and any("No expense ledgers are mapped" in n for n in r["notes"])
    assert {u["ledger"] for u in r["unmapped_ledgers"]} >= {"Freight Charges", "Professional Fees", "Rent"}


# ------------------------------------------------------------------- 7. cash
def test_cash_payments(books, cfg):
    r = run("check_cash_payments", books, cfg)
    p = by(r, "party", "Ramesh Transport")[0]
    assert "40A(3)" in p["source"] and p["amount"] == 13000.0 and p["details"]["vouchers"] == ["PY-001", "PY-002"]
    q = by(r, "party", "Walk-in Customer")[0]
    assert "269ST" in q["source"] and q["amount"] == 236000.0


def test_cash_transporter_limit(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, cash_40A3={"transporter_parties": ["Ramesh Transport"]})
    r = run("check_cash_payments", Books(c), c)
    assert not by(r, "party", "Ramesh Transport")  # 13,000 <= 35,000


# ------------------------------------------------------------------- 8. MSME
def test_msme_43bh(books, cfg):
    r = run("check_msme_43bh", books, cfg)
    assert [f["details"]["bill"] for f in r["findings"]] == ["KS/101", "KS/101-dup"]
    assert r["findings"][0]["details"]["limit_days"] == 15 and r["findings"][0]["severity"] == "HIGH"


def test_msme_with_agreement_45_days(dirty_server, tmp_path):
    from tally_compliance_mcp.tally import Books

    from .conftest import make_cfg

    c = make_cfg(dirty_server, tmp_path, msme_43bh={"parties": [{"name": "Kumar Suppliers", "agreement": True,
                                                                  "agreed_days": 60}]})
    r = run("check_msme_43bh", Books(c), c)
    assert r["findings"] == []  # agreed days capped at 45; oldest bill is 31 days
    later = run("check_msme_43bh", Books(c), c, (date(2025, 11, 1), date(2025, 11, 30)))
    assert {f["details"]["limit_days"] for f in later["findings"]} == {45}


# -------------------------------------------------------------- 9. duplicates
def test_duplicates(books, cfg):
    r = run("check_duplicates", books, cfg)
    high = [f for f in r["findings"] if f["severity"] == "HIGH"]
    assert [f["voucher_number"] for f in high] == ["PV-002"] and "KS/101" in high[0]["rule"]
    med = [f for f in r["findings"] if f["severity"] == "MEDIUM"]
    assert len(med) == 1 and "RC-003" in med[0]["rule"] and "RC-004" in med[0]["rule"]


# ------------------------------------------------------ 10. negative balances
def test_negative_balances(books, cfg):
    r = run("check_negative_balances", books, cfg)
    cash = [f for f in r["findings"] if f["details"].get("ledger") == "Cash"][0]
    assert cash["severity"] == "HIGH" and cash["date"] == "2025-10-03" and cash["amount"] == -3000.0
    assert by(r, "party", "Advance Customer")[0]["amount"] == 8200.0
    assert by(r, "party", "Overpaid Vendor")[0]["amount"] == 5000.0


# ------------------------------------------------------------- clean books
@pytest.mark.parametrize("name", list(ALL_CHECKS))
def test_clean_books_have_no_findings(name, clean):
    books, cfg = clean
    r = run(name, books, cfg)
    assert r["findings"] == [], r["findings"]
    assert not r.get("unmapped_ledgers")


def test_reply_cap_keeps_counts(books, cfg):
    full = ALL_CHECKS["check_party_gstins"](books, cfg, *OCT)
    capped = full.to_dict(max_findings=2)
    assert len(capped["findings"]) == 2 and capped["findings_not_shown"] == len(full.findings) - 2
    assert sum(capped["counts"].values()) == len(full.findings)
    assert capped["findings"][0]["severity"] == "HIGH"  # most severe kept
    assert any("not listed" in n for n in capped["notes"])
    assert full.to_dict()["findings_not_shown"] == 0
    assert cfg["reply"]["max_findings"] == 40


# ------------------------------------------------------------------ paging
def test_vouchers_paged_by_month_and_cached(books, cfg, dirty_server):
    for name in ALL_CHECKS:
        run(name, books, cfg)
    # FY start (Apr) to Oct = 7 monthly requests, shared by all checks
    assert dirty_server.voucher_requests == 7
    bodies = [b for b in dirty_server.requests if "<TYPE>Voucher</TYPE>" in b]
    assert len(bodies) == 7
    assert all("<SVFROMDATE>" in b and "<SVTODATE>" in b for b in bodies)
    assert any("<SVFROMDATE>20251001</SVFROMDATE><SVTODATE>20251031</SVTODATE>" in b for b in bodies)
