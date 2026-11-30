"""The compliance checks. Each takes (books, cfg, start, end) and returns a :class:`CheckResult`.

Legal numbers (limits, rates, thresholds) come from config.yaml or the engine packages'
data files - never from this module. Rule texts and sources quoted in findings are
listed in VERIFY.md.
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

os.environ.setdefault("HSN_SAC_QUIET", "1")  # hsn-sac-india's starter-dataset notice goes to stderr; keep MCP logs clean

from .config import company_state
from .findings import CheckResult, finding, fy_start, period_dict
from .tally import ZERO, Books, Voucher

D = Decimal


# ------------------------------------------------------------------ helpers
def is_sales(v: Voucher) -> bool:
    t = v.vtype.lower()
    return "sales" in t or "credit note" in t


def is_purchase(v: Voucher) -> bool:
    t = v.vtype.lower()
    return "purchase" in t or "debit note" in t


def taxes(v: Voucher, books: Books) -> Dict[str, Decimal]:
    out: Dict[str, Decimal] = defaultdict(lambda: ZERO)
    for e in v.entries:
        kind = books.tax_kind(e.ledger)
        if kind in ("igst", "cgst", "sgst", "cess"):
            out[kind] += e.amount
    return out


def taxable_value(v: Voucher, books: Books) -> Decimal:
    lg = books.cfg["ledgers"]
    if is_sales(v):
        amt = sum((e.amount for e in v.entries if not e.is_debit and books.in_groups(e.ledger, lg["sales_groups"])), ZERO)
    else:
        amt = sum((e.amount for e in v.entries if e.is_debit and books.in_groups(e.ledger, lg["purchase_groups"])), ZERO)
    return amt or sum((ln.amount for ln in v.lines), ZERO)


def voucher_party(v: Voucher, books: Books, credited: Optional[bool] = None) -> str:
    """Party ledger of a voucher: PARTYLEDGERNAME if it is a party, else the first party entry
    (optionally only credited / debited entries)."""
    parties = books.party_ledgers()
    if v.party in parties and credited is None:
        return v.party
    for e in v.entries:
        if e.ledger in parties and (credited is None or e.is_debit != credited):
            return e.ledger
    return v.party if v.party in parties else ""


def state_code_of(text: str) -> str:
    if not text:
        return ""
    from gst_calc_india import resolve_state
    from gst_calc_india.calculator import GSTError

    try:
        return resolve_state(text)
    except GSTError:
        return ""


# -------------------------------------------------------- 2. party GSTINs
def check_party_gstins(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    from indian_tax_ids import validate_gstin, validate_pan

    res = CheckResult("check_party_gstins", "Party GSTIN / PAN", period_dict(start, end))
    creditors = cfg["ledgers"]["creditor_groups"]
    src_gstin = "CGST Act 2017 Sec 25 & Rule 10 (GSTIN structure); Rule 46 (recipient GSTIN on tax invoice)"
    src_pan = "Income-tax Act 1961 Sec 139A (PAN) and Sec 206AA (higher TDS without PAN)"
    for name, led in sorted(books.party_ledgers().items()):
        is_creditor = books.in_groups(name, creditors)
        if led.gstin:
            r = validate_gstin(led.gstin)
            if not r.is_valid:
                res.findings.append(finding("HIGH", f"Invalid GSTIN {led.gstin}: {'; '.join(r.errors)}", src_gstin,
                                            "Correct the GSTIN in the party ledger (check the GST portal 'Search Taxpayer').",
                                            party=name, gstin=led.gstin))
            else:
                code = state_code_of(led.state)
                if code and code != led.gstin[:2]:
                    res.findings.append(finding(
                        "HIGH", f"GSTIN state {led.gstin[:2]} ({r.details.get('state_name')}) differs from ledger state "
                                f"'{led.state}' ({code})", src_gstin,
                        "Fix the State in the party ledger (or the GSTIN); it drives place of supply and IGST vs CGST/SGST.",
                        party=name, gstin=led.gstin, ledger_state=led.state))
                if (led.pan and validate_pan(led.pan).is_valid and r.details.get("pan")
                        and led.pan != r.details["pan"]):
                    res.findings.append(finding("MEDIUM", f"PAN {led.pan} differs from PAN inside GSTIN ({r.details['pan']})",
                                                src_pan, "Correct the PAN in the ledger.", party=name))
        else:
            sev = cfg["gst"].get("missing_gstin_severity", "LOW")
            res.findings.append(finding(sev, "No GSTIN in party ledger", src_gstin,
                                        "If the party is GST-registered, add the GSTIN; if unregistered, confirm "
                                        "(B2C sales / RCM purchases).", party=name))
        if led.pan:
            p = validate_pan(led.pan)
            if not p.is_valid:
                res.findings.append(finding("MEDIUM", f"Invalid PAN {led.pan}: {'; '.join(p.errors)}", src_pan,
                                            "Correct the PAN (Income tax PAN field in the ledger).", party=name))
        elif is_creditor and not led.gstin:
            res.findings.append(finding("MEDIUM", "No PAN and no GSTIN for a supplier", src_pan,
                                        "Collect the PAN; without it TDS is at the higher Sec 206AA rate.", party=name))
    return res


# ------------------------------------------------------ 3. GST tax type
def check_gst_tax_type(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    res = CheckResult("check_gst_tax_type", "IGST vs CGST+SGST", period_dict(start, end))
    company = company_state(cfg)
    if not company:
        comps = books.companies()
        company = next((c["gstin"][:2] for c in comps if c["name"] == books.company and c.get("gstin")), "") or \
            next((state_code_of(c["state"]) for c in comps if c["name"] == books.company), "")
    if not company:
        res.notes.append("Company state unknown: set company.gstin or company.state_code in config.yaml")
        return res
    src = "IGST Act 2017 Sec 7 (inter-state) and Sec 8 (intra-state supply)"
    ledgers = books.ledgers()
    for v in books.vouchers(start, end):
        if not (is_sales(v) or is_purchase(v)):
            continue
        tx = taxes(v, books)
        if not (tx["igst"] or tx["cgst"] or tx["sgst"]):
            continue
        party = voucher_party(v, books)
        led = ledgers.get(party)
        party_state = (led.gstin[:2] if led and led.gstin else "") or state_code_of(led.state if led else "")
        pos_text = state_code_of(v.place_of_supply)
        if is_sales(v):
            supplier, pos = company, pos_text or party_state
        else:
            supplier, pos = party_state, pos_text or company
        if not (supplier and pos):
            res.notes.append(f"{v.number}: state/place of supply unknown, skipped")
            continue
        inter = supplier != pos
        amount = taxable_value(v, books)
        if tx["igst"] and (tx["cgst"] or tx["sgst"]):
            res.findings.append(finding("HIGH", "Both IGST and CGST/SGST charged on one voucher", src,
                                        "Use only IGST (inter-state) or only CGST+SGST (intra-state).", v, amount))
        elif tx["igst"] and not inter:
            res.findings.append(finding(
                "HIGH", f"IGST charged but supplier state {supplier} = place of supply {pos} (intra-state)", src,
                "Change the tax ledgers to CGST + SGST/UTGST (or correct the place of supply / party state).",
                v, amount, igst=tx["igst"], supplier_state=supplier, place_of_supply=pos))
        elif (tx["cgst"] or tx["sgst"]) and inter:
            res.findings.append(finding(
                "HIGH", f"CGST+SGST charged but supplier state {supplier} != place of supply {pos} (inter-state)", src,
                "Change the tax ledgers to IGST (or correct the place of supply / party state). Wrong head = tax "
                "paid under the wrong head; refund under Sec 77 CGST / Sec 19 IGST.",
                v, amount, cgst=tx["cgst"], sgst=tx["sgst"], supplier_state=supplier, place_of_supply=pos))
    return res


# ----------------------------------------------------- 4. old GST rates
def derived_rate(v: Voucher, books: Books) -> Optional[Decimal]:
    taxable = taxable_value(v, books)
    tx = taxes(v, books)
    tax = tx["igst"] + tx["cgst"] + tx["sgst"]
    if not taxable or not tax:
        return None
    return (tax / taxable * 100).quantize(D("0.01"))


def check_old_gst_rates(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    g2 = cfg["gst"]["gst_2_0"]
    res = CheckResult("check_old_gst_rates", f"12%/28% used on/after {g2['effective_from']}", period_dict(start, end))
    eff = date.fromisoformat(g2["effective_from"])
    removed = [D(str(r)) for r in g2["removed_rates"]]
    standard = [D(str(r)) for r in cfg["gst"]["standard_rates"]]
    tol = D(str(cfg["gst"]["rate_tolerance_percent"]))
    for v in books.vouchers(max(start, eff), end):
        if not (is_sales(v) or is_purchase(v)):
            continue
        rate = derived_rate(v, books)
        if rate is None:
            continue
        nearest = min(standard, key=lambda r: abs(r - rate))
        if abs(nearest - rate) > tol:
            res.findings.append(finding("LOW", f"Effective GST rate {rate}% is not a standard rate (mixed rates?)",
                                        g2["source"], "Check the item-wise rates on this voucher.", v, rate=rate))
        elif nearest in removed:
            res.findings.append(finding(
                "HIGH", f"{nearest.normalize()}% GST on a voucher dated on/after {eff:%d-%m-%Y} (GST 2.0)", g2["source"],
                "Check the item's current rate (most 12%/28% items moved to 5%/18%/40%) and update the stock item / "
                "ledger GST rate; issue a credit/debit note if over/under charged.", v, taxable_value(v, books),
                rate=nearest))
    return res


# ---------------------------------------------------------------- 5. HSN
def check_hsn(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    from hsn_sac_india import required_digits

    aato = float(cfg["company"].get("aato_crore") or 0)
    need = required_digits(aato)
    res = CheckResult("check_hsn", f"HSN codes (need {need}+ digits for AATO Rs {aato:g} crore)", period_dict(start, end))
    src = cfg["hsn"]["source"]
    items = books.stock_items()
    sold: Dict[str, List[Voucher]] = defaultdict(list)
    for v in books.vouchers(start, end):
        if is_sales(v):
            for ln in v.lines:
                sold[ln.item].append(v)
    for name, item in sorted(items.items()):
        hsn = item.hsn
        if not hsn:
            res.findings.append(finding("HIGH" if name in sold else "MEDIUM", "Stock item has no HSN code", src,
                                        "Set the HSN/SAC in the stock item's GST details.", party="",
                                        stock_item=name))
            for v in sold.get(name, []):
                line_amt = sum((ln.amount for ln in v.lines if ln.item == name), ZERO)
                res.findings.append(finding("HIGH", f"Sales line without HSN ({name})", src,
                                            "Fix the stock item HSN; GSTR-1 Table 12 / e-invoice need it.", v, line_amt,
                                            stock_item=name))
        elif not hsn.isdigit():
            res.findings.append(finding("MEDIUM", f"HSN '{hsn}' is not numeric", src, "Correct the HSN.", stock_item=name))
        elif len(hsn) < need:
            res.findings.append(finding("MEDIUM", f"HSN {hsn} has {len(hsn)} digits; {need} required for your turnover",
                                        src, f"Use the {need}-digit (or 8-digit) HSN for this item.", stock_item=name,
                                        hsn=hsn, sold_in_period=len(sold.get(name, []))))
    return res


# -------------------------------------------------------- 6. TDS missed
_SECTION_IN_NAME = re.compile(r"19[24][A-Z]{0,2}", re.IGNORECASE)


def check_tds_missed(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    """Party-wise FY-to-date expense per TDS section vs threshold, compared with TDS ledger credits."""
    from tds_calc_india import Payment, compute_register
    from tds_calc_india.rules import family_of, resolve_section_any, rules_for

    fy0 = fy_start(start)
    res = CheckResult("check_tds_missed", "TDS not deducted / short deducted", period_dict(start, end))
    res.notes.append(f"Thresholds are aggregated from {fy0:%d-%m-%Y} (FY start) to {end:%d-%m-%Y}.")
    tcfg = cfg["tds"]
    mapping: Dict[str, str] = tcfg.get("ledger_sections") or {}
    tds_map: Dict[str, str] = tcfg.get("tds_ledger_sections") or {}
    if not mapping:
        res.notes.append("No expense ledgers are mapped to TDS sections: add tds.ledger_sections in config.yaml.")
    rules, _ = rules_for(end)
    lg = cfg["ledgers"]
    ledgers = books.ledgers()

    def family(section: str) -> str:
        key, _ = resolve_section_any(section, rules)
        return family_of(key, rules["sections"][key])

    payments: List[Payment] = []
    voucher_of: Dict[str, Voucher] = {}
    deducted: Dict[Tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    unmapped: Dict[str, Dict[str, Any]] = {}
    skipped_194q = False
    for v in books.vouchers(fy0, end):
        party = voucher_party(v, books, credited=True) or voucher_party(v, books)
        for i, e in enumerate(v.entries):
            if e.is_debit and e.ledger in mapping:
                section = mapping[e.ledger]
                if family(section) == "194Q" and not tcfg.get("buyer_turnover_above_10cr"):
                    skipped_194q = True
                    continue
                led = ledgers.get(party)
                pan = (led.pan or (led.gstin[2:12] if led and led.gstin else "")) if led else ""
                ref = f"{v.number}#{i}"
                voucher_of[ref] = v
                payments.append(Payment(v.date, party or "(no party)", pan or None, section, e.amount, ref=ref))
            elif (e.is_debit and party and books.in_groups(e.ledger, lg["expense_groups"])
                  and not books.tax_kind(e.ledger) and e.ledger not in mapping):
                u = unmapped.setdefault(e.ledger, {"ledger": e.ledger, "amount": ZERO, "vouchers": 0, "parties": set()})
                u["amount"] += e.amount
                u["vouchers"] += 1
                u["parties"].add(party)
            elif not e.is_debit and books.tax_kind(e.ledger) == "tds":
                section = tds_map.get(e.ledger)
                if not section:
                    m = _SECTION_IN_NAME.search(e.ledger)
                    section = m.group(0).upper() if m else ""
                fam = family(section) if section else "UNKNOWN"
                deducted[(party, fam)] += e.amount
    if skipped_194q:
        res.notes.append("194Q mappings skipped: tds.buyer_turnover_above_10cr is false (" +
                         tcfg.get("buyer_turnover_source", "") + ")")

    result = compute_register(payments)
    required: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in result.rows:
        key = (row.payment.party, family(row.section_key))
        r = required.setdefault(key, {"required": ZERO, "paid": ZERO, "section": row.section_key, "rate": row.rate,
                                      "first_row": None, "notes": set()})
        r["required"] += row.tds
        r["paid"] += D(str(row.payment.amount))
        if row.tds and r["first_row"] is None:
            r["first_row"] = row
        r["notes"].update(row.warnings)
    tol = D(str(tcfg.get("tolerance_rupees", 1)))
    src_base = "Income-tax Act 1961 Sec {sec} (rates/thresholds from tds-calc-india tds_rules file); Sec 201(1A) interest"
    for (party, fam), r in sorted(required.items()):
        short = r["required"] - deducted.get((party, fam), ZERO)
        if short <= tol:
            continue
        row = r["first_row"]
        v = voucher_of.get(row.payment.ref) if row else None
        done = deducted.get((party, fam), ZERO)
        sev = "HIGH" if done == 0 else "MEDIUM"
        what = "No TDS deducted" if done == 0 else f"Short deduction: deducted {done}, required {r['required']}"
        res.findings.append(finding(
            sev, f"{what} under {fam} ({r['section']}) - FY-to-date payments {r['paid']} crossed the threshold",
            src_base.format(sec=fam),
            f"Deduct and deposit Rs {short} TDS (with Sec 201(1A) interest) and include it in the quarterly return.",
            v, short, party=party, section=r["section"], payments_fy_to_date=r["paid"], tds_required=r["required"],
            tds_deducted=done, rate_percent=r["rate"], working=row.explanation if row else [],
            notes=sorted(r["notes"])))
    res.extra["unmapped_ledgers"] = [
        {"ledger": u["ledger"], "amount": u["amount"], "vouchers": u["vouchers"], "parties": sorted(u["parties"])}
        for u in sorted(unmapped.values(), key=lambda u: -u["amount"])]
    if unmapped:
        res.notes.append(f"{len(unmapped)} expense ledger(s) with party payments are not mapped to a TDS section; "
                         "they were NOT checked. Map them in tds.ledger_sections (or map to nothing on purpose).")
    return res


# ------------------------------------------------------ 7. cash payments
def check_cash_payments(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    res = CheckResult("check_cash_payments", "Cash payments (40A(3)) and cash receipts (269ST)", period_dict(start, end))
    c40, c269 = cfg["cash_40A3"], cfg["cash_269ST"]
    lg = cfg["ledgers"]
    is_cash = lambda name: books.in_groups(name, lg["cash_groups"])  # noqa: E731
    is_bank_or_cash = lambda name: is_cash(name) or books.in_groups(name, lg["bank_groups"])  # noqa: E731
    paid: Dict[Tuple[str, date], Dict[str, Any]] = {}
    received: Dict[Tuple[str, date], Dict[str, Any]] = {}
    for v in books.vouchers(start, end):
        cash_cr = sum((e.amount for e in v.entries if not e.is_debit and is_cash(e.ledger)), ZERO)
        cash_dr = sum((e.amount for e in v.entries if e.is_debit and is_cash(e.ledger)), ZERO)
        if cash_cr:
            for e in v.entries:
                if e.is_debit and not is_bank_or_cash(e.ledger) and not books.tax_kind(e.ledger):
                    p = paid.setdefault((e.ledger, v.date), {"amount": ZERO, "vouchers": []})
                    p["amount"] += min(e.amount, cash_cr)
                    p["vouchers"].append(v)
        if cash_dr:
            for e in v.entries:
                if not e.is_debit and not is_bank_or_cash(e.ledger) and not books.tax_kind(e.ledger):
                    r = received.setdefault((e.ledger, v.date), {"amount": ZERO, "vouchers": []})
                    r["amount"] += min(e.amount, cash_dr)
                    r["vouchers"].append(v)
    transporters = {p.lower() for p in c40.get("transporter_parties") or []}
    for (payee, day), p in sorted(paid.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        limit = D(str(c40["transporter_limit"] if payee.lower() in transporters else c40["limit_per_person_per_day"]))
        if p["amount"] > limit:
            res.findings.append(finding(
                "HIGH", f"Cash paid to {payee} on {day:%d-%m-%Y} totals {p['amount']} (> Rs {limit} per day)", c40["source"],
                "Pay by bank/UPI; cash expense above the limit is disallowed (unless a Rule 6DD exception applies).",
                p["vouchers"][0], p["amount"], party=payee, vouchers=[x.number for x in p["vouchers"]], limit=limit))
    for (payer, day), r in sorted(received.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        limit = D(str(c269["limit"]))
        if r["amount"] >= limit:
            res.findings.append(finding(
                "HIGH", f"Cash received from {payer} on {day:%d-%m-%Y} totals {r['amount']} (Rs {limit} or more)",
                c269["source"], "Receive by bank; penalty under Sec 271DA equals the amount received.",
                r["vouchers"][0], r["amount"], party=payer, vouchers=[x.number for x in r["vouchers"]], limit=limit))
    return res


# ---------------------------------------------------------- 8. MSME 43B(h)
def check_msme_43bh(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    m = cfg["msme_43bh"]
    res = CheckResult("check_msme_43bh", "MSME payables beyond 15/45 days (Sec 43B(h))", period_dict(start, end))
    parties = {p["name"].lower(): p for p in m.get("parties") or []}
    if not parties:
        res.notes.append("No MSME parties listed in config.yaml (msme_43bh.parties).")
        return res
    for b in books.bills(end):
        p = parties.get(b.party.lower())
        if not p or b.amount <= 0 or not b.bill_date:
            continue
        if p.get("agreement"):
            limit = min(int(p.get("agreed_days") or m["max_days_with_agreement"]), int(m["max_days_with_agreement"]))
        else:
            limit = int(m["max_days_without_agreement"])
        age = (end - b.bill_date).days
        if age > limit:
            deadline = b.bill_date + timedelta(days=limit)
            res.findings.append(finding(
                "HIGH", f"MSME bill {b.name} outstanding {age} days (limit {limit} days; due by {deadline:%d-%m-%Y})",
                m["source"],
                "Pay before the financial year ends, else the expense is disallowed for this year (allowed when paid).",
                amount=b.amount, party=b.party, bill=b.name, bill_date=b.bill_date, days_outstanding=age,
                limit_days=limit, written_agreement=bool(p.get("agreement"))))
    return res


# ---------------------------------------------------------- 9. duplicates
def check_duplicates(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    from gst_recon import normalize_invoice_no

    res = CheckResult("check_duplicates", "Duplicate vouchers", period_dict(start, end))
    by_ref: Dict[Tuple[str, str, str], List[Voucher]] = defaultdict(list)
    by_amt: Dict[Tuple[str, str, date, Decimal], List[Voucher]] = defaultdict(list)
    for v in books.vouchers(start, end):
        party = voucher_party(v, books)
        if v.reference and party:
            by_ref[(v.vtype.lower(), party, normalize_invoice_no(v.reference))].append(v)
        total = sum((e.amount for e in v.entries if e.is_debit), ZERO)
        if party and total:
            by_amt[(v.vtype.lower(), party, v.date, total)].append(v)
    flagged = set()
    for (_, party, ref), vs in by_ref.items():
        if len(vs) > 1:
            for v in vs[1:]:
                flagged.add(id(v))
                res.findings.append(finding(
                    "HIGH", f"Supplier invoice {v.reference} from {party} entered {len(vs)} times "
                            f"({', '.join(x.number for x in vs)})", "Books accuracy; CGST Act Sec 16 (ITC only once per invoice)",
                    "Delete or cancel the duplicate voucher (and reverse any ITC/expense claimed twice).",
                    v, sum((e.amount for e in v.entries if e.is_debit), ZERO), party=party, reference=v.reference))
    for (_, party, day, amount), vs in by_amt.items():
        rest = [v for v in vs if id(v) not in flagged]
        if len(vs) > 1 and len(rest) > 1:
            res.findings.append(finding(
                "MEDIUM", f"{len(vs)} {vs[0].vtype} vouchers for {party} on {day:%d-%m-%Y} with the same amount {amount} "
                          f"({', '.join(x.number for x in vs)})", "Books accuracy",
                "Confirm both are genuine; delete the duplicate if not.", vs[1], amount, party=party))
    return res


# ------------------------------------------------- 10. negative balances
def check_negative_balances(books: Books, cfg: Dict[str, Any], start: date, end: date) -> CheckResult:
    """Cash going negative on any day in the period; debtors in credit / creditors in debit at period end."""
    res = CheckResult("check_negative_balances", "Negative cash and reversed party balances", period_dict(start, end))
    lg = cfg["ledgers"]
    ledgers = books.ledgers()
    fy0 = fy_start(start)
    # balance in "natural" terms: positive = Dr. Tally sign: negative = Dr.
    bal: Dict[str, Decimal] = {n: -i.opening for n, i in ledgers.items()}
    cash = [n for n in ledgers if books.in_groups(n, lg["cash_groups"])]
    worst: Dict[str, Dict[str, Any]] = {}
    current_day: Optional[date] = None
    pending: List[Voucher] = []

    def close_day(day: Optional[date]) -> None:
        if day is None or day < start:
            return
        for c in cash:
            if bal.get(c, ZERO) < 0:
                w = worst.setdefault(c, {"first": day, "lowest": bal[c], "lowest_on": day, "voucher": pending[-1] if pending else None})
                if bal[c] < w["lowest"]:
                    w["lowest"], w["lowest_on"] = bal[c], day

    for v in books.vouchers(fy0, end):
        if v.date != current_day:
            close_day(current_day)
            current_day, pending = v.date, []
        for e in v.entries:
            bal[e.ledger] = bal.get(e.ledger, ZERO) + (e.amount if e.is_debit else -e.amount)
        pending.append(v)
    close_day(current_day)
    src = "Books accuracy (a cash balance cannot be negative; usually unrecorded receipts or wrong dates)"
    for c, w in worst.items():
        res.findings.append(finding(
            "HIGH", f"{c} balance negative on {w['first']:%d-%m-%Y}; lowest {w['lowest']} on {w['lowest_on']:%d-%m-%Y}",
            src, "Record the missing cash receipt / bank withdrawal, or correct the voucher dates.", w["voucher"],
            w["lowest"], party="", ledger=c))
    for name, info in sorted(ledgers.items()):
        b = bal.get(name, ZERO)
        if books.in_groups(name, lg["debtor_groups"]) and b < 0:
            res.findings.append(finding("LOW", f"Debtor {name} has a credit balance of {-b} on {end:%d-%m-%Y}",
                                        "Books accuracy (advance received or excess receipt)",
                                        "Check for an advance (GST on advance for services) or a receipt posted to the "
                                        "wrong party.", amount=-b, party=name))
        if books.in_groups(name, lg["creditor_groups"]) and b > 0:
            res.findings.append(finding("LOW", f"Creditor {name} has a debit balance of {b} on {end:%d-%m-%Y}",
                                        "Books accuracy (advance paid or excess payment)",
                                        "Check for an advance / excess payment or a payment posted to the wrong party.",
                                        amount=b, party=name))
    return res


ALL_CHECKS = {
    "check_party_gstins": check_party_gstins,
    "check_gst_tax_type": check_gst_tax_type,
    "check_old_gst_rates": check_old_gst_rates,
    "check_hsn": check_hsn,
    "check_tds_missed": check_tds_missed,
    "check_cash_payments": check_cash_payments,
    "check_msme_43bh": check_msme_43bh,
    "check_duplicates": check_duplicates,
    "check_negative_balances": check_negative_balances,
}
