"""MCP server (FastMCP, stdio). Read-only compliance checks on TallyPrime books.

Run:  tally-compliance-mcp            (or: python -m tally_compliance_mcp)
      tally-compliance-mcp --config C:\\path\\config.yaml
"""

from __future__ import annotations

import argparse
import functools
import os
import sys
from datetime import date
from typing import Any, Callable, Dict, List, Optional

from mcp.server.fastmcp import FastMCP
from tallypy.errors import TallyError

from . import __version__
from .checks import ALL_CHECKS
from .config import fy_label, load_config
from .filings import build_gstr1 as _build_gstr1
from .filings import reconcile_2b as _reconcile_2b
from .filings import tally_status as _tally_status
from .filings import upcoming_due_dates as _upcoming
from .findings import resolve_period
from .report import health_report as _health_report
from .tally import Books, describe_error

INSTRUCTIONS = (
    "Read-only compliance health checks for TallyPrime books (GST, TDS, income-tax). The server never writes to "
    "Tally. Periods: '2025-10', '102025', 'October 2025', a FY like '2025-26', or from_date/to_date "
    "(YYYY-MM-DD). Each check returns findings with severity HIGH/MEDIUM/LOW, voucher date/number/party/amount, the "
    "rule, its source and a suggested fix. Findings are pointers for a professional to verify, not legal advice."
)


def create_server(config_path: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None,
                  use_env: bool = True) -> FastMCP:
    """Build the FastMCP server. ``overrides`` / ``use_env`` are for tests and demos."""
    mcp = FastMCP("tally-compliance", instructions=INSTRUCTIONS)

    def cfg() -> Dict[str, Any]:
        return load_config(config_path, overrides, use_env=use_env)

    def guarded(fn: Callable[..., Dict[str, Any]]) -> Callable[..., Dict[str, Any]]:
        """Turn Tally / input problems into a clear JSON answer instead of a stack trace."""
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Dict[str, Any]:
            c = cfg()
            try:
                return fn(c, *args, **kwargs)
            except TallyError as exc:
                return describe_error(exc, c)
            except (ValueError, FileNotFoundError, KeyError) as exc:
                return {"ok": False, "error": "bad_input", "message": str(exc)}
        return wrapper

    def period_of(c: Dict[str, Any], period: str, from_date: str, to_date: str):  # type: ignore[no-untyped-def]
        return resolve_period(period or None, from_date or None, to_date or None, default_fy=fy_label(c))

    def run_check(name: str) -> Callable[..., Dict[str, Any]]:
        def impl(c: Dict[str, Any], period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
            start, end = period_of(c, period, from_date, to_date)
            return ALL_CHECKS[name](Books(c), c, start, end).to_dict(max_findings=c["reply"]["max_findings"])
        return guarded(impl)

    # ------------------------------------------------------------- tools
    @mcp.tool(structured_output=False)
    def tally_status() -> Dict[str, Any]:
        """Is TallyPrime reachable? Open companies, Tally version and books period. Run this first."""
        return guarded(lambda c: _tally_status(Books(c), c))()

    @mcp.tool(structured_output=False)
    def check_party_gstins(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Party ledgers with invalid/missing GSTIN or PAN, and GSTIN state vs ledger state mismatches."""
        return run_check("check_party_gstins")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_gst_tax_type(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Vouchers with IGST on an intra-state supply, or CGST+SGST on an inter-state supply."""
        return run_check("check_gst_tax_type")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_old_gst_rates(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """12% or 28% GST used on vouchers dated on/after 22-09-2025 (GST 2.0)."""
        return run_check("check_old_gst_rates")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_hsn(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Stock items / sales lines with missing HSN or fewer digits than required for the AATO."""
        return run_check("check_hsn")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_tds_missed(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Parties whose FY-to-date expenses crossed a TDS threshold (194C/194J/194I/194H/194Q/194T/194A) with no
        or short TDS. Also lists expense ledgers that are not mapped to a section (never guessed)."""
        return run_check("check_tds_missed")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_cash_payments(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Cash paid to one party in a day above Rs 10,000 (Sec 40A(3)); cash received Rs 2,00,000 or more (269ST)."""
        return run_check("check_cash_payments")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_msme_43bh(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Bills of MSME parties (listed in config) outstanding beyond 45 days (15 without agreement) - Sec 43B(h)."""
        return run_check("check_msme_43bh")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_duplicates(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Same party + same supplier invoice number entered twice; same amount + date + party."""
        return run_check("check_duplicates")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def check_negative_balances(period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Cash going negative on any date; debtors with credit balance; creditors with debit balance."""
        return run_check("check_negative_balances")(period, from_date, to_date)

    @mcp.tool(structured_output=False)
    def reconcile_2b(gstr2b_path: str, period: str = "", from_date: str = "", to_date: str = "") -> Dict[str, Any]:
        """Reconcile Tally purchase vouchers for a period with a GSTR-2B JSON file. Returns a summary and writes Excel."""
        def impl(c: Dict[str, Any]) -> Dict[str, Any]:
            start, end = period_of(c, period, from_date, to_date)
            return _reconcile_2b(Books(c), c, start, end, gstr2b_path)
        return guarded(impl)()

    @mcp.tool(structured_output=False)
    def build_gstr1(period: str) -> Dict[str, Any]:
        """Build GSTR-1 JSON (one month, e.g. '2025-10') from Tally sales vouchers, with an error report."""
        def impl(c: Dict[str, Any]) -> Dict[str, Any]:
            start, end = period_of(c, period, "", "")
            return _build_gstr1(Books(c), c, start, end)
        return guarded(impl)()

    @mcp.tool(structured_output=False)
    def upcoming_due_dates(days: int = 30, categories: Optional[List[str]] = None) -> Dict[str, Any]:
        """Filing due dates in the next N days (GST, TDS, PF, ESI, ADVANCE_TAX, INCOME_TAX)."""
        return guarded(lambda c: _upcoming(c, days, categories))()

    @mcp.tool(structured_output=False)
    def health_report(period: str = "", from_date: str = "", to_date: str = "",
                      include_details: bool = False) -> Dict[str, Any]:
        """Run all checks for a period, return a score (0-100), the HIGH findings and write an Excel workbook
        (one sheet per check). include_details=True also returns every finding (large reply)."""
        def impl(c: Dict[str, Any]) -> Dict[str, Any]:
            start, end = period_of(c, period, from_date, to_date)
            return _health_report(Books(c), c, start, end, include_details=include_details)
        return guarded(impl)()

    # ----------------------------------------------------------- prompts
    @mcp.prompt()
    def monthly_gst_review(period: str) -> str:
        """Monthly GST review before filing GSTR-1 / GSTR-3B."""
        return (f"Do a monthly GST review of my TallyPrime books for {period}. Use the tally-compliance tools in "
                f"this order: 1) tally_status; 2) check_party_gstins; 3) check_gst_tax_type; 4) check_old_gst_rates; "
                f"5) check_hsn; 6) check_duplicates; 7) build_gstr1 for {period}; 8) if I give you a GSTR-2B JSON path, "
                f"reconcile_2b. Then give me a short summary: what blocks filing (HIGH), what to fix soon, and the "
                f"GST due dates from upcoming_due_dates. Quote each finding's voucher number and suggested fix.")

    @mcp.prompt()
    def tds_review(fy: str) -> str:
        """TDS review for a financial year."""
        return (f"Review TDS compliance in my TallyPrime books for FY {fy}. Call tally_status, then "
                f"check_tds_missed for period '{fy}', then check_party_gstins (PAN problems raise TDS to 20% under "
                f"206AA). List parties with missed or short TDS, the amount to deduct, and any expense ledgers that "
                f"are not mapped to a TDS section (ask me which section applies - do not guess). End with the TDS due "
                f"dates from upcoming_due_dates(categories=['TDS']).")

    @mcp.prompt()
    def pre_audit_checklist(fy: str) -> str:
        """Pre-audit / tax-audit checklist for a financial year."""
        return (f"Prepare a pre-audit checklist for FY {fy} from my TallyPrime books. Run health_report for period "
                f"'{fy}', then explain every HIGH finding in plain language (Hinglish is fine), grouped as GST, TDS, "
                f"Income-tax (40A(3), 269ST, 43B(h)) and Books hygiene. Mention the Excel report path, the score, and "
                f"what to fix before the tax audit. Remind me these are pointers to verify, not conclusions.")

    return mcp


HEAVY_MODULES = ("openpyxl", "indian_tax_ids", "gst_calc_india", "hsn_sac_india", "tds_calc_india", "gst_recon",
                 "gstr1_builder", "india_fy")


def _block_numpy() -> bool:
    """Stop openpyxl from importing numpy in the server process (it only uses it if present).

    Importing numpy's C extension inside the stdio server process hung on Windows during testing; this
    server never needs numpy. Set TALLY_COMPLIANCE_ALLOW_NUMPY=1 to keep numpy importable.
    Returns True if numpy was blocked.
    """
    if os.environ.get("TALLY_COMPLIANCE_ALLOW_NUMPY") == "1" or "numpy" in sys.modules:
        return False
    sys.modules["numpy"] = None  # type: ignore[assignment]  # makes "import numpy" raise ImportError
    return True


def _prewarm() -> None:
    """Import the engine packages up front, in the main thread, before serving.

    Opt-in (``--prewarm``): start-up takes longer but the first tool call is fast. It must NOT run in a
    background thread - importing C extensions (numpy via openpyxl) from two threads at once deadlocked
    on Windows during testing.
    """
    import importlib

    for name in HEAVY_MODULES:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001 - a failed warm-up import will surface when the tool runs
            pass


def main(argv: Optional[List[str]] = None) -> None:
    p = argparse.ArgumentParser(prog="tally-compliance-mcp", description=INSTRUCTIONS)
    p.add_argument("--config", help="Path to config.yaml (or set TALLY_COMPLIANCE_CONFIG)")
    p.add_argument("--prewarm", action="store_true",
                   help="Import the engine packages before serving (slower start, faster first tool call)")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    a = p.parse_args(argv)
    dump_every = os.environ.get("TALLY_COMPLIANCE_DEBUG_STACKS", "").strip()
    if dump_every.isdigit():  # troubleshooting: dump all thread stacks to stderr every N seconds
        import faulthandler

        faulthandler.dump_traceback_later(int(dump_every), repeat=True, file=sys.stderr)
    _block_numpy()
    server = create_server(a.config)
    if a.prewarm:
        _prewarm()
    server.run(transport="stdio")


if __name__ == "__main__":  # pragma: no cover
    main(sys.argv[1:])
