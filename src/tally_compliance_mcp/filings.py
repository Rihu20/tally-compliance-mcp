"""Status, GSTR-2B reconciliation, GSTR-1 build and due dates (tools 1, 11, 12, 13)."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional

from .checks import is_purchase, is_sales, taxable_value, taxes, voucher_party
from .config import company_state, output_folder
from .findings import CheckResult, _jsonable, finding, period_dict
from .tally import ZERO, Books, Voucher


def _slug(text: str) -> str:
    return "".join(ch if ch.isalnum() else "_" for ch in text).strip("_")[:40] or "company"


# ------------------------------------------------------------- 1. status
def tally_status(books: Books, cfg: Dict[str, Any]) -> Dict[str, Any]:
    comps = books.companies()
    version = books.client.tally_version()
    selected = None
    if comps:
        selected = books.company
    info = next((c for c in comps if c["name"] == selected), None)
    return _jsonable({
        "ok": True, "reachable": True, "tally_url": books.client.url, "tally_version": version,
        "open_companies": [c["name"] for c in comps], "selected_company": selected,
        "books_period": {"books_from": info["books_from"], "starting_from": info["starting_from"]} if info else None,
        "company_state": info["state"] if info else None, "company_gstin_in_tally": info["gstin"] if info else None,
        "config": {"fy": cfg["company"].get("fy"), "aato_crore": cfg["company"].get("aato_crore"),
                   "company_gstin": cfg["company"].get("gstin")},
        "read_only": True,
        "notes": [] if comps else ["No company is open in TallyPrime - open one to run checks."],
    })


# ------------------------------------------------------- 11. reconcile 2B
def books_docs(books: Books, start: date, end: date) -> List[Any]:
    """Tally purchase vouchers -> gst_recon Doc list (supplier invoice no = REFERENCE)."""
    from gst_recon import Doc

    ledgers = books.ledgers()
    docs = []
    for v in books.vouchers(start, end):
        if not is_purchase(v):
            continue
        party = voucher_party(v, books)
        led = ledgers.get(party)
        tx = taxes(v, books)
        docs.append(Doc("BOOKS", (led.gstin if led else "") or v.party_gstin, v.reference or v.number,
                        v.reference_date or v.date, "D" if "debit" in v.vtype.lower() else "INV", party,
                        taxable_value(v, books), tx["igst"], tx["cgst"], tx["sgst"], tx["cess"],
                        row=None, extra={"voucher": v.number, "voucher_date": v.date}))
    return docs


def reconcile_2b(books: Books, cfg: Dict[str, Any], start: date, end: date, gstr2b_path: str) -> Dict[str, Any]:
    from gst_recon import load_gstr2b, reconcile, write_excel_report

    path = Path(gstr2b_path)
    if not path.exists():
        return {"ok": False, "error": "file_not_found", "message": f"GSTR-2B file not found: {path}"}
    g2b, meta = load_gstr2b(path)
    result = reconcile(books_docs(books, start, end), g2b)
    result.gstin, result.period = meta["gstin"], meta["period"]
    out = output_folder(cfg) / f"recon_2b_{_slug(books.company)}_{start:%Y%m}_{end:%Y%m}.xlsx"
    write_excel_report(result, out)
    res = CheckResult("reconcile_2b", "GSTR-2B vs Tally purchases", period_dict(start, end))
    src = "CGST Act Sec 16(2)(aa) and Rule 36(4) - ITC only for invoices in GSTR-2B"
    for d in result.only_in_books:
        res.findings.append(finding("HIGH", f"Invoice {d.invoice_no} is in Tally but not in GSTR-2B (ITC at risk)", src,
                                    "Ask the supplier to report it in GSTR-1/IFF; do not claim ITC until it appears.",
                                    amount=d.total_tax, party=d.supplier_name, invoice_no=d.invoice_no,
                                    tally_voucher=d.extra.get("voucher"), invoice_date=d.invoice_date))
    for p in result.mismatched:
        res.findings.append(finding("MEDIUM", "; ".join(p.reasons) or "Mismatch", src,
                                    "Correct the purchase voucher or ask the supplier to amend.",
                                    amount=p.books.total_tax, party=p.books.supplier_name,
                                    invoice_no=p.books.invoice_no, tally_voucher=p.books.extra.get("voucher")))
    for d in result.only_in_2b:
        res.findings.append(finding("LOW", f"Invoice {d.invoice_no} is in GSTR-2B but not in Tally", src,
                                    "Book the purchase (or confirm it is not yours).", amount=d.total_tax,
                                    party=d.supplier_name, invoice_no=d.invoice_no))
    itc = result.itc_summary()
    res.extra.update({
        "summary": {"matched": len(result.matched), "mismatched": len(result.mismatched),
                    "only_in_2b": len(result.only_in_2b), "only_in_books": len(result.only_in_books),
                    "itc_as_per_2b": itc["as_per_2b"]["total"], "itc_as_per_books": itc["as_per_books"]["total"],
                    "itc_claimable_matched": itc["claimable"]["total"]},
        "excel_report": str(out), "warnings": result.itc_warnings(),
    })
    return res.to_dict(max_findings=cfg["reply"]["max_findings"])


# ---------------------------------------------------------- 12. GSTR-1
HEADERS = ["Document Type", "Invoice No", "Invoice Date", "GSTIN", "Customer Name", "Place of Supply", "HSN",
           "Quantity", "Taxable Value", "Rate", "IGST", "CGST", "SGST", "Cess", "Invoice Value"]


def _sales_rows(books: Books, cfg: Dict[str, Any], v: Voucher) -> List[Dict[str, Any]]:
    """One register row per inventory line (tax split pro rata), or one row if there are no lines."""
    from .checks import derived_rate

    ledgers = books.ledgers()
    party = voucher_party(v, books)
    led = ledgers.get(party)
    tx = taxes(v, books)
    taxable = taxable_value(v, books)
    rate = derived_rate(v, books)
    std = [Decimal(str(r)) for r in cfg["gst"]["standard_rates"]]
    rate = min(std, key=lambda r: abs(r - rate)) if rate is not None else Decimal("0")
    items = books.stock_items()
    parts = [(ln.amount, items[ln.item].hsn if ln.item in items else "", ln.quantity) for ln in v.lines] or \
        [(taxable, "", ZERO)]
    total = sum((p[0] for p in parts), ZERO) or Decimal("1")
    rows, used = [], {k: ZERO for k in ("igst", "cgst", "sgst", "cess")}
    for i, (amt, hsn, qty) in enumerate(parts):
        last = i == len(parts) - 1
        share = {k: (tx[k] - used[k]) if last else (tx[k] * amt / total).quantize(Decimal("0.01"))
                 for k in used}
        for k in used:
            used[k] += share[k]
        rows.append({
            "Document Type": "Credit Note" if "credit" in v.vtype.lower() else "Invoice",
            "Invoice No": v.number, "Invoice Date": v.date.strftime("%d-%m-%Y") if v.date else "",
            "GSTIN": (led.gstin if led else "") or v.party_gstin, "Customer Name": party,
            "Place of Supply": v.place_of_supply or (led.state if led else ""), "HSN": hsn, "Quantity": qty,
            "Taxable Value": amt, "Rate": rate, "IGST": share["igst"], "CGST": share["cgst"], "SGST": share["sgst"],
            "Cess": share["cess"],
            "Invoice Value": sum((e.amount for e in v.entries if e.is_debit), ZERO),
        })
    return rows


def build_gstr1(books: Books, cfg: Dict[str, Any], start: date, end: date) -> Dict[str, Any]:
    from gstr1_builder import build_gstr1 as build, load_mapping, parse_rows, write_error_report

    gstin = str(cfg["company"].get("gstin") or "").strip().upper()
    if not gstin:
        return {"ok": False, "error": "company_gstin_missing", "message": "Set company.gstin in config.yaml"}
    if (start.year, start.month) != (end.year, end.month):
        return {"ok": False, "error": "period_not_a_month",
                "message": "GSTR-1 is built for one month at a time (e.g. period '2025-10')."}
    rows: List[Dict[str, Any]] = []
    for v in books.vouchers(start, end):
        if is_sales(v):
            rows.extend(_sales_rows(books, cfg, v))
    parsed, file_issues = parse_rows(HEADERS, rows, load_mapping())
    period = f"{start:%m%Y}"
    result = build(parsed, gstin, period, float(cfg["company"].get("aato_crore") or 0) > 5, file_issues)
    folder = output_folder(cfg)
    stem = f"GSTR1_{gstin}_{period}"
    report = write_error_report(result, folder / f"{stem}_report.xlsx")
    json_path = folder / f"{stem}.json"
    json_path.write_text(json.dumps(result.data, indent=2), encoding="utf-8")
    res = CheckResult("build_gstr1", f"GSTR-1 for {period}", period_dict(start, end))
    for issue in result.issues:
        res.findings.append(finding("HIGH" if issue.severity == "ERROR" else "LOW", issue.message,
                                    "GSTR-1 validations (gstr1-builder)", "Fix the voucher in Tally and rebuild.",
                                    invoice_no=issue.invoice_no, field=issue.field))
    res.extra.update({
        "gstr1_json": str(json_path), "error_report": str(report), "documents": len(result.documents),
        "sections": {k: {"documents": v["documents"], "taxable_value": v["taxable_value"], "tax": v["tax"]}
                     for k, v in result.summary.items()},
        "documents_with_errors_left_out": sum(1 for d in result.documents if d.has_errors),
    })
    res.notes.append("Documents with errors are left out of the JSON. Open the JSON in the GST Offline Tool "
                     "before uploading.")
    return res.to_dict(max_findings=cfg["reply"]["max_findings"])


# -------------------------------------------------------- 13. due dates
def upcoming_due_dates(cfg: Dict[str, Any], days: int = 30, categories: Optional[List[str]] = None,
                       today: Optional[date] = None) -> Dict[str, Any]:
    from india_fy import upcoming

    events = upcoming(days, today=today, categories=categories or None,
                      state_code=company_state(cfg) or None)
    return _jsonable({
        "ok": True, "from": (today or date.today()).isoformat(), "days": days,
        "due_dates": [{"date": e.due_date, "statutory_date": e.original_due_date, "name": e.name,
                       "category": e.category, "period": e.period, "source": e.source, "notes": e.notes}
                      for e in events],
        "note": "Statutory dates may be extended by notification; weekend/holiday dates are shifted to the next "
                "working day (statutory date shown).",
    })
