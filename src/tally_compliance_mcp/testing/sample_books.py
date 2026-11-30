"""Sample TallyPrime books for tests and demos (fictional company and parties).

``dirty_books()`` deliberately contains ONE example of every problem the checks look for;
``clean_books()`` contains none. Amounts follow Tally's XML sign convention when rendered
by the mock server (debit = negative); here they are plain positives with Dr/Cr flags.

Problems planted in dirty_books (period Oct-2025, FY 2025-26):

====================  ==========================================================
check                 planted example
====================  ==========================================================
party_gstins          Bad GSTIN Co (wrong check digit); Gupta Traders (GSTIN state 27,
                      ledger state Karnataka); Overpaid Vendor (invalid PAN); No PAN
                      Vendor (no PAN, no GSTIN); Walk-in/Ramesh (no GSTIN - LOW)
gst_tax_type          SI-003 IGST on an intra-state sale; SI-004 CGST+SGST to Delhi
old_gst_rates         SI-002 at 12% on 05-Oct-2025
hsn                   "Unnamed Item" without HSN (sold on SI-005); "Steel Utensil" 4-digit
                      HSN while AATO > 5 crore
tds_missed            Ramesh Transport 194C Rs 1,08,000, no TDS; CA Mehta & Co 194J Rs
                      60,000, TDS 3,000 instead of 6,000; "Consultancy Charges" unmapped
cash_payments         Ramesh Transport paid Rs 6,000 + 7,000 in cash on 03-Oct (40A(3));
                      Walk-in Customer paid Rs 2,36,000 in cash on 10-Oct (269ST)
msme_43bh             Kumar Suppliers (MSME, no agreement) bills of 01/02-Oct unpaid at 31-Oct
duplicates            KS/101 entered twice (PV-001, PV-002); RC-003/RC-004 same amount,
                      date and party
negative_balances     Cash negative on 03-Oct; Advance Customer (debtor) credit balance;
                      Overpaid Vendor (creditor) debit balance
====================  ==========================================================
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

COMPANY = "Patmon Industries Pvt Ltd"
COMPANY_GSTIN = "27AAACR5055K1Z7"

BASE_GROUPS: List[Tuple[str, str]] = [
    ("Capital Account", ""), ("Current Assets", ""), ("Current Liabilities", ""),
    ("Sundry Debtors", "Current Assets"), ("Sundry Creditors", "Current Liabilities"),
    ("Bank Accounts", "Current Assets"), ("Cash-in-Hand", "Current Assets"),
    ("Duties & Taxes", "Current Liabilities"), ("Sales Accounts", ""), ("Purchase Accounts", ""),
    ("Direct Expenses", ""), ("Indirect Expenses", ""),
]

TAX_LEDGERS = [
    {"name": n, "parent": "Duties & Taxes"} for n in
    ("Output CGST", "Output SGST", "Output IGST", "Input CGST", "Input SGST", "Input IGST",
     "TDS Payable - 194C", "TDS Payable - 194J")
]


def _sale(date: str, no: str, party: str, taxable: int, taxes: Dict[str, int], lines: List[Tuple[str, int, int]],
          pos: str) -> Dict[str, Any]:
    entries = [(party, True, taxable + sum(taxes.values())), ("Sales", False, taxable)]
    entries += [(f"Output {k}", False, v) for k, v in taxes.items()]
    return {"date": date, "type": "Sales", "number": no, "party": party, "pos": pos, "entries": entries,
            "lines": lines}


def _purchase(date: str, no: str, party: str, ref: str, ref_date: str, taxable: int,
              taxes: Dict[str, int], lines: List[Tuple[str, int, int]]) -> Dict[str, Any]:
    entries = [("Purchase", True, taxable)] + [(f"Input {k}", True, v) for k, v in taxes.items()]
    entries.append((party, False, taxable + sum(taxes.values())))
    return {"date": date, "type": "Purchase", "number": no, "party": party, "ref": ref, "ref_date": ref_date,
            "pos": "Maharashtra", "entries": entries, "lines": lines}


def _v(date: str, vtype: str, no: str, party: str, entries: List[Tuple[str, bool, int]], **kw: Any) -> Dict[str, Any]:
    return {"date": date, "type": vtype, "number": no, "party": party, "entries": entries, **kw}


def dirty_books() -> Dict[str, Any]:
    ledgers = [
        {"name": "Cash", "parent": "Cash-in-Hand", "opening": -10000},
        {"name": "HDFC Bank", "parent": "Bank Accounts", "opening": -500000},
        {"name": "Capital", "parent": "Capital Account", "opening": 510000},
        {"name": "Sales", "parent": "Sales Accounts"}, {"name": "Purchase", "parent": "Purchase Accounts"},
        {"name": "Freight Charges", "parent": "Indirect Expenses"},
        {"name": "Professional Fees", "parent": "Indirect Expenses"},
        {"name": "Rent", "parent": "Indirect Expenses"},
        {"name": "Consultancy Charges", "parent": "Indirect Expenses"},
        *TAX_LEDGERS,
        # debtors
        {"name": "Sharma Electronics", "parent": "Sundry Debtors", "gstin": "27AAPFU0939F1ZV",
         "state": "Maharashtra", "pan": "AAPFU0939F", "gst_format": "prime3"},
        {"name": "Gupta Traders", "parent": "Sundry Debtors", "gstin": "27ABCPG1234Q1ZM", "state": "Karnataka",
         "pan": "ABCPG1234Q"},
        {"name": "Bad GSTIN Co", "parent": "Sundry Debtors", "gstin": "27AAPFU0939F1ZX", "state": "Maharashtra"},
        {"name": "Delhi Distributors", "parent": "Sundry Debtors", "gstin": "07AABCE1234F1Z7", "state": "Delhi",
         "pan": "AABCE1234F"},
        {"name": "Local Retail", "parent": "Sundry Debtors", "gstin": "27AABCS1234C1ZX", "state": "Maharashtra",
         "pan": "AABCS1234C"},
        {"name": "Advance Customer", "parent": "Sundry Debtors", "gstin": "27AAACA5555B1Z2", "state": "Maharashtra",
         "pan": "AAACA5555B"},
        {"name": "Walk-in Customer", "parent": "Sundry Debtors", "state": "Maharashtra"},
        # creditors
        {"name": "Kumar Suppliers", "parent": "Sundry Creditors", "gstin": "27AAFCK1234M1ZG", "state": "Maharashtra",
         "pan": "AAFCK1234M"},
        {"name": "Overpaid Vendor", "parent": "Sundry Creditors", "gstin": "27AAACO1234B1Z4", "state": "Maharashtra",
         "pan": "ABCD1234"},
        {"name": "CA Mehta & Co", "parent": "Sundry Creditors", "gstin": "27AAAFR1234Q1Z0", "state": "Maharashtra",
         "pan": "AAAFR1234Q"},
        {"name": "Ramesh Transport", "parent": "Sundry Creditors", "state": "Maharashtra", "pan": "ABCPE1234F"},
        {"name": "Landlord Singh", "parent": "Sundry Creditors", "gstin": "27ABCPS1234K1ZM", "state": "Maharashtra",
         "pan": "ABCPS1234K"},
        {"name": "Vikas Consultants", "parent": "Sundry Creditors", "gstin": "27AAKFV1234C1ZF", "state": "Maharashtra",
         "pan": "AAKFV1234C"},
        {"name": "No PAN Vendor", "parent": "Sundry Creditors", "state": "Maharashtra"},
    ]
    stock = [
        {"name": "LED TV 43in", "parent": "Electronics", "hsn": "85287217", "hsn_format": "prime3"},
        {"name": "Steel Utensil", "parent": "Kitchenware", "hsn": "7323"},
        {"name": "Unnamed Item", "parent": "Misc", "hsn": ""},
    ]
    vouchers = [
        _sale("20251001", "SI-001", "Sharma Electronics", 50000, {"CGST": 4500, "SGST": 4500},
              [("LED TV 43in", 1, 50000)], "Maharashtra"),
        _sale("20251005", "SI-002", "Local Retail", 10000, {"CGST": 600, "SGST": 600},
              [("Steel Utensil", 20, 10000)], "Maharashtra"),
        _sale("20251006", "SI-003", "Local Retail", 20000, {"IGST": 3600}, [("LED TV 43in", 1, 20000)], "Maharashtra"),
        _sale("20251007", "SI-004", "Delhi Distributors", 30000, {"CGST": 2700, "SGST": 2700},
              [("LED TV 43in", 1, 30000)], "Delhi"),
        _sale("20251008", "SI-005", "Gupta Traders", 5000, {"CGST": 450, "SGST": 450}, [("Unnamed Item", 1, 5000)],
              "Maharashtra"),
        _sale("20251009", "SI-006", "Advance Customer", 10000, {"CGST": 900, "SGST": 900},
              [("LED TV 43in", 1, 10000)], "Maharashtra"),
        _v("20251009", "Receipt", "RC-001", "Advance Customer", [("HDFC Bank", True, 20000), ("Advance Customer", False, 20000)]),
        _sale("20251010", "SI-007", "Walk-in Customer", 200000, {"CGST": 18000, "SGST": 18000},
              [("LED TV 43in", 4, 200000)], "Maharashtra"),
        _v("20251010", "Receipt", "RC-002", "Walk-in Customer", [("Cash", True, 236000), ("Walk-in Customer", False, 236000)]),
        _v("20251018", "Receipt", "RC-003", "Sharma Electronics", [("HDFC Bank", True, 5000), ("Sharma Electronics", False, 5000)]),
        _v("20251018", "Receipt", "RC-004", "Sharma Electronics", [("HDFC Bank", True, 5000), ("Sharma Electronics", False, 5000)]),
        _purchase("20251001", "PV-001", "Kumar Suppliers", "KS/101", "20250930", 40000, {"CGST": 3600, "SGST": 3600},
                  [("Steel Utensil", 80, 40000)]),
        _purchase("20251002", "PV-002", "Kumar Suppliers", "KS/101", "20250930", 40000, {"CGST": 3600, "SGST": 3600},
                  [("Steel Utensil", 80, 40000)]),
        _purchase("20251020", "PV-003", "Kumar Suppliers", "KS/115", "20251019", 10000, {"CGST": 900, "SGST": 900},
                  [("Steel Utensil", 20, 10000)]),
        # Ramesh Transport: freight booked by journal, paid in cash twice on 03-Oct and by bank
        _v("20251003", "Journal", "JV-001", "Ramesh Transport", [("Freight Charges", True, 108000), ("Ramesh Transport", False, 108000)]),
        _v("20251003", "Payment", "PY-001", "Ramesh Transport", [("Ramesh Transport", True, 6000), ("Cash", False, 6000)]),
        _v("20251003", "Payment", "PY-002", "Ramesh Transport", [("Ramesh Transport", True, 7000), ("Cash", False, 7000)]),
        _v("20251015", "Payment", "PY-003", "Ramesh Transport", [("Ramesh Transport", True, 95000), ("HDFC Bank", False, 95000)]),
        # CA Mehta: TDS deducted at 5% instead of 10%
        _v("20251015", "Journal", "JV-002", "CA Mehta & Co", [("Professional Fees", True, 60000),
                                                              ("CA Mehta & Co", False, 57000), ("TDS Payable - 194J", False, 3000)]),
        _v("20251001", "Journal", "JV-003", "Landlord Singh", [("Rent", True, 30000), ("Landlord Singh", False, 30000)]),
        _v("20251001", "Payment", "PY-004", "Landlord Singh", [("Landlord Singh", True, 30000), ("HDFC Bank", False, 30000)]),
        _v("20251012", "Journal", "JV-004", "Vikas Consultants", [("Consultancy Charges", True, 40000), ("Vikas Consultants", False, 40000)]),
        _v("20251014", "Payment", "PY-005", "Overpaid Vendor", [("Overpaid Vendor", True, 5000), ("HDFC Bank", False, 5000)]),
        _v("20251016", "Journal", "JV-005", "No PAN Vendor", [("Freight Charges", True, 5000), ("No PAN Vendor", False, 5000)]),
    ]
    bills = [
        {"name": "KS/101", "party": "Kumar Suppliers", "date": "20250930", "due": "", "balance": 47200},
        {"name": "KS/101-dup", "party": "Kumar Suppliers", "date": "20251002", "due": "", "balance": 47200},
        {"name": "KS/115", "party": "Kumar Suppliers", "date": "20251019", "due": "", "balance": 11800},
    ]
    return _company(ledgers, stock, vouchers, bills)


def clean_books() -> Dict[str, Any]:
    ledgers = [
        {"name": "Cash", "parent": "Cash-in-Hand", "opening": -10000},
        {"name": "HDFC Bank", "parent": "Bank Accounts", "opening": -500000},
        {"name": "Capital", "parent": "Capital Account", "opening": 510000},
        {"name": "Sales", "parent": "Sales Accounts"},
        {"name": "Professional Fees", "parent": "Indirect Expenses"},
        {"name": "Rent", "parent": "Indirect Expenses"},
        *TAX_LEDGERS,
        {"name": "Sharma Electronics", "parent": "Sundry Debtors", "gstin": "27AAPFU0939F1ZV",
         "state": "Maharashtra", "pan": "AAPFU0939F"},
        {"name": "Delhi Distributors", "parent": "Sundry Debtors", "gstin": "07AABCE1234F1Z7", "state": "Delhi",
         "pan": "AABCE1234F"},
        {"name": "Landlord Singh", "parent": "Sundry Creditors", "gstin": "27ABCPS1234K1ZM", "state": "Maharashtra",
         "pan": "ABCPS1234K"},
        {"name": "CA Mehta & Co", "parent": "Sundry Creditors", "gstin": "27AAAFR1234Q1Z0", "state": "Maharashtra",
         "pan": "AAAFR1234Q"},
    ]
    stock = [{"name": "LED TV 43in", "parent": "Electronics", "hsn": "85287217"}]
    vouchers = [
        _sale("20251001", "SI-101", "Sharma Electronics", 50000, {"CGST": 4500, "SGST": 4500},
              [("LED TV 43in", 1, 50000)], "Maharashtra"),
        _sale("20251007", "SI-102", "Delhi Distributors", 30000, {"IGST": 5400}, [("LED TV 43in", 1, 30000)], "Delhi"),
        _v("20251010", "Receipt", "RC-101", "Sharma Electronics", [("Cash", True, 5000), ("Sharma Electronics", False, 5000)]),
        _v("20251001", "Journal", "JV-101", "Landlord Singh", [("Rent", True, 30000), ("Landlord Singh", False, 30000)]),
        _v("20251002", "Payment", "PY-101", "Landlord Singh", [("Landlord Singh", True, 30000), ("HDFC Bank", False, 30000)]),
        _v("20251015", "Journal", "JV-102", "CA Mehta & Co", [("Professional Fees", True, 40000), ("CA Mehta & Co", False, 40000)]),
    ]
    return _company(ledgers, stock, vouchers, [])


def _company(ledgers: List[Dict[str, Any]], stock: List[Dict[str, Any]], vouchers: List[Dict[str, Any]],
             bills: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "companies": [{"name": COMPANY, "starting_from": "20250401", "books_from": "20250401",
                       "state": "Maharashtra", "gstin": COMPANY_GSTIN}],
        "groups": [{"name": n, "parent": p} for n, p in BASE_GROUPS],
        "ledgers": ledgers, "stock_items": stock, "vouchers": vouchers, "bills": bills,
    }


def sample_config(output_folder: str = "", port: int = 9000) -> Dict[str, Any]:
    """Config overrides matching the sample books (ledger mapping, MSME list, company GSTIN)."""
    return {
        "tally": {"host": "127.0.0.1", "port": port, "company": COMPANY, "retries": 0},
        "company": {"gstin": COMPANY_GSTIN, "fy": "2025-26", "aato_crore": 12},
        "output_folder": output_folder,
        "tds": {"ledger_sections": {"Freight Charges": "194C", "Professional Fees": "194J_PROF",
                                    "Rent": "194I_LB", "Purchase": "194Q"},
                "tds_ledger_sections": {"TDS Payable - 194C": "194C", "TDS Payable - 194J": "194J_PROF"}},
        "msme_43bh": {"parties": [{"name": "Kumar Suppliers", "agreement": False}]},
    }
