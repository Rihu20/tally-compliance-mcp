from datetime import date

import pytest
import yaml

from tally_compliance_mcp.config import company_state, deep_merge, load_config
from tally_compliance_mcp.findings import finding, resolve_period
from tally_compliance_mcp.report import health_report, score_of

from .conftest import OCT


def test_health_report_excel(books, cfg):
    from openpyxl import load_workbook

    r = health_report(books, cfg, *OCT)
    wb = load_workbook(r["excel_report"])
    assert wb.sheetnames[0] == "Summary" and len(wb.sheetnames) == 10
    assert {"party_gstins", "tds_missed", "negative_balances"} <= set(wb.sheetnames)
    assert wb["Summary"]["B3"].value == r["score"]
    tds = [row for row in wb["tds_missed"].iter_rows(values_only=True)]
    assert any(row[0] == "UNMAPPED" for row in tds)
    assert r["tally_requests"] < 20  # masters once + one request per month


def test_health_report_reply_is_compact(books, cfg):
    import json

    r = health_report(books, cfg, *OCT)
    assert "details" not in r and r["high_findings"] and r["high_findings_not_shown"] == 0
    assert all(set(f) == {"check", "date", "voucher_number", "party", "amount", "rule", "suggested_fix"}
               for f in r["high_findings"])
    assert len(json.dumps(r)) < 12000  # keep stdio messages small
    full = health_report(books, cfg, *OCT, include_details=True)
    assert set(full["details"]) == {c["check"] for c in r["checks"]}


def test_health_report_clean_scores_100(clean):
    books, cfg = clean
    r = health_report(books, cfg, *OCT)
    assert r["score"] == 100 and r["grade"] == "A" and r["counts"] == {"HIGH": 0, "MEDIUM": 0, "LOW": 0}


def test_health_report_subset_and_unknown(books, cfg):
    assert len(health_report(books, cfg, *OCT, checks=["check_hsn"])["checks"]) == 1
    with pytest.raises(ValueError):
        health_report(books, cfg, *OCT, checks=["check_magic"])


def test_score(cfg):
    assert score_of({"HIGH": 1, "MEDIUM": 1, "LOW": 1}, cfg)["score"] == 85
    assert score_of({"HIGH": 20, "MEDIUM": 0, "LOW": 0}, cfg) == {"score": 0, "grade": "D", "penalty": 200,
                                                                    "weights": cfg["scoring"]["weights"]}


@pytest.mark.parametrize("text,expected", [
    ("2025-10", (date(2025, 10, 1), date(2025, 10, 31))),
    ("102025", (date(2025, 10, 1), date(2025, 10, 31))),
    ("10-2025", (date(2025, 10, 1), date(2025, 10, 31))),
    ("October 2025", (date(2025, 10, 1), date(2025, 10, 31))),
    ("feb 2024", (date(2024, 2, 1), date(2024, 2, 29))),
    ("2025-26", (date(2025, 4, 1), date(2026, 3, 31))),
    ("FY 2025-26", (date(2025, 4, 1), date(2026, 3, 31))),
])
def test_resolve_period(text, expected):
    assert resolve_period(text) == expected


def test_resolve_period_errors_and_default():
    assert resolve_period(None, default_fy="2024-25") == (date(2024, 4, 1), date(2025, 3, 31))
    assert resolve_period(from_date="01-10-2025", to_date="2025-10-15") == (date(2025, 10, 1), date(2025, 10, 15))
    for kwargs in ({"period": "2025-13"}, {"period": "soon"}, {"from_date": "2025-10-01"},
                   {"from_date": "2025-10-05", "to_date": "2025-10-01"}, {}):
        with pytest.raises(ValueError):
            resolve_period(**kwargs)


def test_finding_rejects_bad_severity():
    with pytest.raises(ValueError):
        finding("CRITICAL", "r", "s", "f")


# -------------------------------------------------------------------- config
def test_every_legal_number_has_source_and_last_verified():
    cfg = load_config(use_env=False)
    for key in ("cash_40A3", "cash_269ST", "msme_43bh", "educational_mode"):
        assert cfg[key]["source"] and cfg[key]["last_verified"], key
    assert cfg["gst"]["gst_2_0"]["source"] and cfg["gst"]["gst_2_0"]["last_verified"]
    assert cfg["hsn"]["source"] and cfg["tds"]["buyer_turnover_source"]
    assert cfg["tally"]["host"] == "127.0.0.1" and cfg["tally"]["port"] == 9000


def test_user_config_and_env_override(tmp_path, monkeypatch):
    user = tmp_path / "config.yaml"
    user.write_text(yaml.safe_dump({"tally": {"port": 9100}, "cash_269ST": {"limit": 150000},
                                    "tds": {"ledger_sections": {"Rent": "194I_LB"}}}), encoding="utf-8")
    monkeypatch.setenv("TALLY_COMPLIANCE_CONFIG", str(user))
    monkeypatch.setenv("TALLY_COMPANY", "Patmon Industries Pvt Ltd")
    monkeypatch.setenv("COMPANY_GSTIN", "27AAACR5055K1Z7")
    monkeypatch.setenv("TALLY_COMPLIANCE_OUTPUT", str(tmp_path / "o"))
    cfg = load_config()
    assert cfg["tally"]["port"] == 9100 and cfg["tally"]["host"] == "127.0.0.1"  # merged, not replaced
    assert cfg["cash_269ST"]["limit"] == 150000 and cfg["cash_269ST"]["source"]
    assert cfg["tds"]["ledger_sections"] == {"Rent": "194I_LB"}
    assert cfg["tally"]["company"] == "Patmon Industries Pvt Ltd" and company_state(cfg) == "27"
    assert cfg["output_folder"].endswith("o")
    monkeypatch.setenv("TALLY_COMPLIANCE_CONFIG", str(tmp_path / "missing.yaml"))
    with pytest.raises(FileNotFoundError):
        load_config()


def test_deep_merge():
    assert deep_merge({"a": {"b": 1, "c": 2}, "l": [1]}, {"a": {"b": 3}, "l": [2]}) == {"a": {"b": 3, "c": 2}, "l": [2]}
