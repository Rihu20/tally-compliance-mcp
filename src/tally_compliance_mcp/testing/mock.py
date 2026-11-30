"""Mock TallyPrime for tests and demos: tallypy's MockTallyServer extended with full books.

It renders vouchers with ledger AND inventory entries, supplier references and place of
supply, stock items with HSN (legacy or Prime 3.0 format), ledgers with PAN, and bills.
Vouchers are filtered by SVFROMDATE/SVTODATE so month-by-month paging can be tested.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional
from xml.sax.saxutils import escape, quoteattr

from tallypy.mock import MockTallyServer

from .sample_books import dirty_books


def _d(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


class ComplianceMockServer(MockTallyServer):
    """``ComplianceMockServer(dirty_books())``; ``.requests`` records every XML body received."""

    def __init__(self, data: Optional[Dict[str, Any]] = None, port: int = 0, **kw: Any) -> None:
        super().__init__(port=port, data=data or dirty_books(), **kw)
        self.voucher_requests = 0

    def _balance(self, ledger: Dict[str, Any], to: Optional[date]) -> Decimal:
        bal = Decimal(str(ledger.get("opening", 0)))
        for v in self.data["vouchers"]:
            if to and _d(v["date"]) > to:
                continue
            for name, is_debit, amt in v["entries"]:
                if name == ledger["name"]:
                    bal += -Decimal(str(amt)) if is_debit else Decimal(str(amt))
        return bal

    def _export(self, root: ET.Element) -> str:  # noqa: C901 - one branch per collection type
        otype = (root.findtext(".//COLLECTION/TYPE") or "").strip().lower()
        f, t = root.findtext(".//SVFROMDATE"), root.findtext(".//SVTODATE")
        frm, to = (_d(f) if f else None), (_d(t) if t else None)
        out = []
        if otype == "company":
            wants_version = "TALLYVERSION" in (root.findtext(".//COLLECTION/COMPUTE") or "")
            for c in self.data["companies"]:
                ver = f"<TALLYVERSION>{escape(self.version)}</TALLYVERSION>" if wants_version else ""
                out.append(f"<COMPANY NAME={quoteattr(c['name'])}><STARTINGFROM>{c['starting_from']}</STARTINGFROM>"
                           f"<BOOKSFROM>{c['books_from']}</BOOKSFROM><STATENAME>{escape(c.get('state', ''))}</STATENAME>"
                           f"<GSTIN>{escape(c.get('gstin', ''))}</GSTIN>{ver}</COMPANY>")
        elif otype == "group":
            for g in self.data["groups"]:
                out.append(f"<GROUP NAME={quoteattr(g['name'])}><PARENT>{escape(g['parent'])}</PARENT></GROUP>")
        elif otype == "ledger":
            for lg in self.data["ledgers"]:
                out.append(f"<LEDGER NAME={quoteattr(lg['name'])}><PARENT>{escape(lg['parent'])}</PARENT>"
                           f"<OPENINGBALANCE>{Decimal(str(lg.get('opening', 0))):.2f}</OPENINGBALANCE>"
                           f"<CLOSINGBALANCE>{self._balance(lg, to):.2f}</CLOSINGBALANCE>"
                           f"<INCOMETAXNUMBER>{escape(lg.get('pan', ''))}</INCOMETAXNUMBER>{self._gst_xml(lg)}</LEDGER>")
        elif otype == "stockitem":
            for s in self.data["stock_items"]:
                hsn = escape(s.get("hsn", ""))
                if s.get("hsn_format") == "prime3":
                    hx = (f"<HSNDETAILS.LIST><APPLICABLEFROM>20170701</APPLICABLEFROM><HSNCODE>9999</HSNCODE></HSNDETAILS.LIST>"
                          f"<HSNDETAILS.LIST><APPLICABLEFROM>20220401</APPLICABLEFROM><HSNCODE>{hsn}</HSNCODE></HSNDETAILS.LIST>")
                else:
                    hx = f"<HSNCODE>{hsn}</HSNCODE>"
                out.append(f"<STOCKITEM NAME={quoteattr(s['name'])}><PARENT>{escape(s['parent'])}</PARENT>{hx}</STOCKITEM>")
        elif otype == "voucher":
            self.voucher_requests += 1
            for v in self.data["vouchers"]:
                d = _d(v["date"])
                if (frm and d < frm) or (to and d > to):
                    continue
                les = "".join(
                    f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{escape(n)}</LEDGERNAME>"
                    f"<ISDEEMEDPOSITIVE>{'Yes' if dr else 'No'}</ISDEEMEDPOSITIVE>"
                    f"<AMOUNT>{'-' if dr else ''}{Decimal(str(a)):.2f}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                    for n, dr, a in v["entries"])
                sign = "-" if v["type"] in ("Purchase", "Debit Note") else ""
                ies = "".join(
                    f"<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>{escape(i)}</STOCKITEMNAME>"
                    f"<ACTUALQTY>{q} Nos</ACTUALQTY><AMOUNT>{sign}{Decimal(str(a)):.2f}</AMOUNT></ALLINVENTORYENTRIES.LIST>"
                    for i, q, a in v.get("lines", []))
                ref = (f"<REFERENCE>{escape(v['ref'])}</REFERENCE><REFERENCEDATE>{v.get('ref_date', '')}</REFERENCEDATE>"
                       if v.get("ref") else "")
                out.append(f"<VOUCHER VCHTYPE={quoteattr(v['type'])}><DATE>{v['date']}</DATE>"
                           f"<VOUCHERTYPENAME>{escape(v['type'])}</VOUCHERTYPENAME>"
                           f"<VOUCHERNUMBER>{escape(v['number'])}</VOUCHERNUMBER>"
                           f"<PARTYLEDGERNAME>{escape(v.get('party', ''))}</PARTYLEDGERNAME>{ref}"
                           f"<PLACEOFSUPPLY>{escape(v.get('pos', ''))}</PLACEOFSUPPLY>{les}{ies}</VOUCHER>")
        elif otype == "bill":
            for b in self.data["bills"]:
                if to and _d(b["date"]) > to:
                    continue
                out.append(f"<BILL NAME={quoteattr(b['name'])}><PARENT>{escape(b['party'])}</PARENT>"
                           f"<BILLDATE>{b['date']}</BILLDATE><BILLDUEDATE>{b.get('due', '')}</BILLDUEDATE>"
                           f"<CLOSINGBALANCE>{Decimal(str(b['balance'])):.2f}</CLOSINGBALANCE></BILL>")
        else:
            return self._error(f"Could not find Collection type '{otype}'")
        return ("<ENVELOPE><HEADER><VERSION>1</VERSION><STATUS>1</STATUS></HEADER><BODY><DESC></DESC><DATA>"
                "<COLLECTION>" + "".join(out) + "</COLLECTION></DATA></BODY></ENVELOPE>")
