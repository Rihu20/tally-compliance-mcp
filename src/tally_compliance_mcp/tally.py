"""Read-only access to TallyPrime through tallypy.

Everything goes through :class:`ReadOnlyTallyClient.post`, which refuses any request
that would write to Tally (Import / TALLYMESSAGE / IMPORTDATA) using tallypy's own
``is_import_request`` guard. ``create_ledger`` and ``post_voucher`` are disabled.

Vouchers are fetched **one month at a time** (and cached per month) so large books are
never loaded in a single request.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from tallypy import TallyClient
from tallypy.errors import TallyConnectionError, TallyError, TallyResponseError
from tallypy.models import child_text, gst_details, object_name, parse_amount, parse_date, parse_quantity
from tallypy.xmlreq import collection_request, is_import_request, parse_response

ZERO = Decimal("0")

VOUCHER_FETCH = ["DATE", "VOUCHERTYPENAME", "VOUCHERNUMBER", "PARTYLEDGERNAME", "REFERENCE", "REFERENCEDATE",
                 "PLACEOFSUPPLY", "PARTYGSTIN", "NARRATION", "GUID", "ALLLEDGERENTRIES.LIST",
                 "ALLINVENTORYENTRIES.LIST"]
LEDGER_FETCH = ["NAME", "PARENT", "OPENINGBALANCE", "CLOSINGBALANCE", "PARTYGSTIN", "LEDSTATENAME",
                "LEDGSTREGDETAILS.LIST", "LEDMAILINGDETAILS.LIST", "INCOMETAXNUMBER", "GUID"]
STOCK_FETCH = ["NAME", "PARENT", "BASEUNITS", "HSNCODE", "GSTDETAILS.LIST", "HSNDETAILS.LIST", "GUID"]
COMPANY_FETCH = ["NAME", "STARTINGFROM", "BOOKSFROM", "STATENAME", "GSTIN", "GUID"]


class ReadOnlyViolation(RuntimeError):
    """Raised when anything tries to send a write request to Tally. Never caught by the tools."""


class EducationalModeError(TallyError):
    """Tally rejected a date because it runs in Educational mode."""


class ReadOnlyTallyClient(TallyClient):
    """A :class:`tallypy.TallyClient` that can only read."""

    def post(self, xml: str) -> str:  # type: ignore[override]
        if is_import_request(xml):
            raise ReadOnlyViolation("tally-compliance-mcp is read-only: refusing to send an Import/TALLYMESSAGE request")
        raw = super().post(xml)
        if "educational" in raw.lower() and ("<LINEERROR>" in raw.upper() or "<RESPONSE>" in raw.upper()):
            raise EducationalModeError(raw.strip()[:300])
        return raw

    def create_ledger(self, *args: Any, **kwargs: Any) -> Any:  # noqa: D401
        raise ReadOnlyViolation("tally-compliance-mcp is read-only: create_ledger is disabled")

    def post_voucher(self, *args: Any, **kwargs: Any) -> Any:
        raise ReadOnlyViolation("tally-compliance-mcp is read-only: post_voucher is disabled")


# ------------------------------------------------------------------ models
@dataclass
class Entry:
    ledger: str
    amount: Decimal  # always positive
    is_debit: bool


@dataclass
class InvLine:
    item: str
    amount: Decimal
    quantity: Decimal = ZERO


@dataclass
class Voucher:
    date: Optional[date]
    vtype: str
    number: str
    party: str = ""
    reference: str = ""
    reference_date: Optional[date] = None
    place_of_supply: str = ""
    party_gstin: str = ""
    narration: str = ""
    entries: List[Entry] = field(default_factory=list)
    lines: List[InvLine] = field(default_factory=list)

    def debit(self, ledger: str) -> Decimal:
        return sum((e.amount for e in self.entries if e.ledger == ledger and e.is_debit), ZERO)

    def credit(self, ledger: str) -> Decimal:
        return sum((e.amount for e in self.entries if e.ledger == ledger and not e.is_debit), ZERO)

    def ref(self) -> Dict[str, Any]:
        """Compact identification used in findings."""
        return {"date": self.date.isoformat() if self.date else None, "voucher_type": self.vtype,
                "voucher_number": self.number, "party": self.party}


@dataclass
class LedgerInfo:
    name: str
    parent: str
    groups: Tuple[str, ...]  # parent and all its ancestors
    gstin: str = ""
    state: str = ""
    pan: str = ""
    opening: Decimal = ZERO  # Tally sign: negative = Dr
    closing: Decimal = ZERO


@dataclass
class StockInfo:
    name: str
    parent: str
    hsn: str = ""


@dataclass
class Bill:
    name: str
    party: str
    bill_date: Optional[date]
    due_date: Optional[date]
    amount: Decimal  # Tally sign: positive = Cr (payable)


def _parse_voucher(e: ET.Element) -> Voucher:
    v = Voucher(parse_date(child_text(e, "DATE")), child_text(e, "VOUCHERTYPENAME") or e.get("VCHTYPE", ""),
                child_text(e, "VOUCHERNUMBER"), child_text(e, "PARTYLEDGERNAME"), child_text(e, "REFERENCE"),
                parse_date(child_text(e, "REFERENCEDATE")), child_text(e, "PLACEOFSUPPLY"),
                child_text(e, "PARTYGSTIN").upper(), child_text(e, "NARRATION"))
    for le in list(e.iter("ALLLEDGERENTRIES.LIST")) + list(e.iter("LEDGERENTRIES.LIST")):
        name = child_text(le, "LEDGERNAME")
        if not name:
            continue
        amt = parse_amount(child_text(le, "AMOUNT"))
        deemed = child_text(le, "ISDEEMEDPOSITIVE")
        is_debit = deemed.strip().lower() == "yes" if deemed else amt < 0
        v.entries.append(Entry(name, abs(amt), is_debit))
    for ie in e.iter("ALLINVENTORYENTRIES.LIST"):
        item = child_text(ie, "STOCKITEMNAME")
        if item:
            qty, _ = parse_quantity(child_text(ie, "ACTUALQTY") or child_text(ie, "BILLEDQTY"))
            v.lines.append(InvLine(item, abs(parse_amount(child_text(ie, "AMOUNT"))), qty))
    return v


def _hsn_of(e: ET.Element) -> str:
    """HSN of a stock item: latest HSNDETAILS.LIST / GSTDETAILS.LIST block, else a direct HSNCODE child."""
    blocks = [b for b in e if b.tag.upper() in ("HSNDETAILS.LIST", "GSTDETAILS.LIST") and child_text(b, "HSNCODE")]
    if blocks:
        latest = max(blocks, key=lambda b: child_text(b, "APPLICABLEFROM") or "")
        return child_text(latest, "HSNCODE").replace(" ", "")
    return child_text(e, "HSNCODE").replace(" ", "")


def month_ranges(start: date, end: date) -> Iterator[Tuple[date, date]]:
    """Yield (first, last) day pairs for each calendar month between start and end, clipped."""
    cur = date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        yield max(cur, start), min(nxt - timedelta(days=1), end)
        cur = nxt


class Books:
    """Cached, read-only view of one Tally company."""

    def __init__(self, cfg: Dict[str, Any], client: Optional[ReadOnlyTallyClient] = None) -> None:
        t = cfg["tally"]
        self.cfg = cfg
        self.client = client or ReadOnlyTallyClient(host=t["host"], port=int(t["port"]),
                                                    timeout=t.get("timeout_seconds", 30),
                                                    retries=t.get("retries", 2))
        self._company: Optional[str] = None
        self._months: Dict[Tuple[int, int], List[Voucher]] = {}
        self._ledgers: Optional[Dict[str, LedgerInfo]] = None
        self._stock: Optional[Dict[str, StockInfo]] = None
        self.requests_made = 0

    # -------------------------------------------------------------- basics
    def _collection(self, object_type: str, fetch: Sequence[str], company: Optional[str] = None,
                    from_date: Optional[date] = None, to_date: Optional[date] = None) -> ET.Element:
        self.requests_made += 1
        xml = collection_request(object_type, company=company, fetch=list(fetch), from_date=from_date, to_date=to_date)
        return parse_response(self.client.post(xml))

    def companies(self) -> List[Dict[str, Any]]:
        root = self._collection("Company", COMPANY_FETCH)
        out = []
        for e in root.iter("COMPANY"):
            out.append({"name": object_name(e), "starting_from": parse_date(child_text(e, "STARTINGFROM")),
                        "books_from": parse_date(child_text(e, "BOOKSFROM")),
                        "state": child_text(e, "STATENAME"), "gstin": child_text(e, "GSTIN")})
        return out

    @property
    def company(self) -> str:
        """Configured company, or the first open one. Raises NoCompanyOpen if none is open."""
        if self._company is None:
            names = [c["name"] for c in self.companies()]
            if not names:
                raise NoCompanyOpen("No company is open in TallyPrime")
            wanted = str(self.cfg["tally"].get("company") or "").strip()
            if wanted:
                match = next((n for n in names if n.lower() == wanted.lower()), None)
                if match is None:
                    raise NoCompanyOpen(f"Company {wanted!r} is not open in TallyPrime. Open: {', '.join(names)}")
                self._company = match
            else:
                self._company = names[0]
        return self._company

    # ------------------------------------------------------------ masters
    def groups(self) -> Dict[str, str]:
        root = self._collection("Group", ["NAME", "PARENT"], self.company)
        return {object_name(e): child_text(e, "PARENT") for e in root.iter("GROUP")}

    def ledgers(self) -> Dict[str, LedgerInfo]:
        if self._ledgers is None:
            parents = self.groups()

            def chain(group: str) -> Tuple[str, ...]:
                seen: List[str] = []
                while group and group not in seen:
                    seen.append(group)
                    group = parents.get(group, "")
                return tuple(seen)

            root = self._collection("Ledger", LEDGER_FETCH, self.company)
            out = {}
            for e in root.iter("LEDGER"):
                name = object_name(e)
                gstin, state = gst_details(e)
                out[name] = LedgerInfo(name, child_text(e, "PARENT"), chain(child_text(e, "PARENT")), gstin, state,
                                       child_text(e, "INCOMETAXNUMBER").upper().replace(" ", ""),
                                       parse_amount(child_text(e, "OPENINGBALANCE")),
                                       parse_amount(child_text(e, "CLOSINGBALANCE")))
            self._ledgers = out
        return self._ledgers

    def stock_items(self) -> Dict[str, StockInfo]:
        if self._stock is None:
            root = self._collection("StockItem", STOCK_FETCH, self.company)
            self._stock = {object_name(e): StockInfo(object_name(e), child_text(e, "PARENT"), _hsn_of(e))
                           for e in root.iter("STOCKITEM")}
        return self._stock

    def bills(self, to_date: Optional[date] = None) -> List[Bill]:
        root = self._collection("Bill", ["NAME", "PARENT", "BILLDATE", "BILLDUEDATE", "CLOSINGBALANCE"],
                                self.company, to_date=to_date)
        return [Bill(object_name(e), child_text(e, "PARENT"), parse_date(child_text(e, "BILLDATE")),
                     parse_date(child_text(e, "BILLDUEDATE")), parse_amount(child_text(e, "CLOSINGBALANCE")))
                for e in root.iter("BILL")]

    # ----------------------------------------------------------- vouchers
    def vouchers(self, start: date, end: date) -> Iterator[Voucher]:
        """Vouchers between two dates, fetched and cached one calendar month at a time."""
        for first, last in month_ranges(start, end):
            key = (first.year, first.month)
            if key not in self._months:
                m_start = date(first.year, first.month, 1)  # always fetch whole months so the cache is complete
                m_end = date(first.year + (first.month == 12), first.month % 12 + 1, 1) - timedelta(days=1)
                root =self._collection("Voucher", VOUCHER_FETCH, self.company, m_start, m_end)
                self._months[key] = sorted((_parse_voucher(e) for e in root.iter("VOUCHER")),
                                           key=lambda v: (v.date or date.min, v.number))
            for v in self._months[key]:
                if v.date and first <= v.date <= last:
                    yield v

    # ------------------------------------------------------ classification
    def in_groups(self, ledger: str, groups: Sequence[str]) -> bool:
        info = self.ledgers().get(ledger)
        wanted = {g.lower() for g in groups}
        return bool(info and any(g.lower() in wanted for g in info.groups))

    def tax_kind(self, ledger: str) -> Optional[str]:
        """``igst`` / ``cgst`` / ``sgst`` / ``cess`` / ``tds`` from ledger-name patterns, else None."""
        name = ledger.upper()
        for kind, patterns in self.cfg["ledgers"]["tax_name_patterns"].items():
            if any(p.upper() in name for p in patterns):
                return kind
        return None

    def party_ledgers(self) -> Dict[str, LedgerInfo]:
        lg = self.cfg["ledgers"]
        return {n: i for n, i in self.ledgers().items()
                if self.in_groups(n, lg["debtor_groups"]) or self.in_groups(n, lg["creditor_groups"])}


class NoCompanyOpen(TallyError):
    """No company is loaded in TallyPrime (or the configured one isn't)."""


def describe_error(exc: BaseException, cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Turn a Tally problem into a clear, structured message for the user."""
    host, port = cfg["tally"]["host"], cfg["tally"]["port"]
    if isinstance(exc, NoCompanyOpen):
        return {"ok": False, "error": "no_company_open", "message": str(exc),
                "how_to_fix": ["Open TallyPrime and load the company (Alt+F3 / Select Company).",
                               "If you set tally.company in config.yaml, check the spelling."]}
    if isinstance(exc, EducationalModeError):
        days = cfg.get("educational_mode", {}).get("allowed_days", [1, 2, 31])
        return {"ok": False, "error": "educational_mode",
                "message": f"TallyPrime is running in Educational mode: it only allows dates {days} of a month, "
                           "so data for other dates is not available.",
                "detail": str(exc), "how_to_fix": ["Activate your TallyPrime licence, or test only with those dates."]}
    if isinstance(exc, TallyConnectionError):
        return {"ok": False, "error": "tally_not_reachable",
                "message": f"Could not reach TallyPrime at {host}:{port}. Either Tally is not running or its "
                           "XML/HTTP port is off.",
                "how_to_fix": ["Start TallyPrime and open your company.",
                               "Press F1 (Help) > Settings > Connectivity > Client/Server configuration: set "
                               f"'TallyPrime acts as' to Both (or Server), Port to {port}; save and restart Tally.",
                               "Check config.yaml tally.host / tally.port (use 127.0.0.1, not localhost)."]}
    if isinstance(exc, TallyResponseError):
        msg = str(exc)
        if "could not parse" in msg.lower() or "unknown request" in msg.lower():
            return {"ok": False, "error": "not_tally_xml",
                    "message": f"Something answered on {host}:{port}, but not Tally's XML interface ({msg}).",
                    "how_to_fix": ["Make sure the port in config.yaml is TallyPrime's port (F1 > Settings > "
                                   "Connectivity) and no other program uses it."]}
        return {"ok": False, "error": "tally_error", "message": f"Tally reported an error: {msg}",
                "how_to_fix": ["Check the company is open and the period exists in the books."]}
    return {"ok": False, "error": type(exc).__name__, "message": str(exc)}
