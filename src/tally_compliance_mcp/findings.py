"""Common result format for every check, and period parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .tally import Voucher

SEVERITIES = ("HIGH", "MEDIUM", "LOW")


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def finding(severity: str, rule: str, source: str, fix: str, voucher: Optional[Voucher] = None,
            amount: Any = None, party: str = "", **details: Any) -> Dict[str, Any]:
    """One finding. Every check returns a list of these."""
    if severity not in SEVERITIES:
        raise ValueError(f"severity must be one of {SEVERITIES}")
    ref = voucher.ref() if voucher else {"date": None, "voucher_type": None, "voucher_number": None, "party": ""}
    return _jsonable({
        "severity": severity, **ref, "party": party or ref["party"], "amount": amount,
        "rule": rule, "source": source, "suggested_fix": fix, "details": details,
    })


@dataclass
class CheckResult:
    check: str
    title: str
    period: Dict[str, str]
    findings: List[Dict[str, Any]] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)

    def counts(self) -> Dict[str, int]:
        return {s: sum(1 for f in self.findings if f["severity"] == s) for s in SEVERITIES}

    def to_dict(self, max_findings: Optional[int] = None) -> Dict[str, Any]:
        """JSON-ready result, most severe first. ``max_findings`` caps the list (counts stay complete)."""
        order = {s: i for i, s in enumerate(SEVERITIES)}
        findings = sorted(self.findings, key=lambda f: (order[f["severity"]], f.get("date") or ""))
        hidden = 0
        notes = list(self.notes)
        if max_findings is not None and len(findings) > max_findings:
            hidden = len(findings) - max_findings
            findings = findings[:max_findings]
            notes.append(f"{hidden} more finding(s) not listed here (counts include them); run health_report for "
                         "an Excel file with every finding, or narrow the period.")
        return _jsonable({"ok": True, "check": self.check, "title": self.title, "period": self.period,
                          "counts": self.counts(), "findings": findings, "findings_not_shown": hidden,
                          "notes": notes, **self.extra})


MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                       "nov", "dec"], start=1)}


def _month(y: int, m: int) -> Tuple[date, date]:
    end = date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)
    return date(y, m, 1), end


def resolve_period(period: Optional[str] = None, from_date: Optional[str] = None, to_date: Optional[str] = None,
                   default_fy: Optional[str] = None) -> Tuple[date, date]:
    """Turn user input into (start, end).

    Accepts ``"2025-10"``, ``"10-2025"``, ``"102025"`` (GST period), ``"October 2025"``,
    ``"Oct-2025"``, ``"2025-26"`` / ``"FY 2025-26"`` (whole FY), or explicit
    ``from_date``/``to_date`` (YYYY-MM-DD or DD-MM-YYYY). Default: ``default_fy``.

    Raises:
        ValueError: if the text is not understood.
    """
    def parse_d(text: str) -> date:
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                return datetime.strptime(text.strip(), fmt).date()
            except ValueError:
                continue
        raise ValueError(f"Date {text!r} must be YYYY-MM-DD or DD-MM-YYYY")

    if from_date or to_date:
        if not (from_date and to_date):
            raise ValueError("Give both from_date and to_date")
        start, end = parse_d(from_date), parse_d(to_date)
        if end < start:
            raise ValueError("to_date is before from_date")
        return start, end
    text = (period or default_fy or "").strip()
    if not text:
        raise ValueError("No period given")
    low = text.lower().replace("fy", "").strip()
    m = re.fullmatch(r"(\d{4})\s*[-/]\s*(\d{2}|\d{4})", low)
    if m and (int(m.group(1)) + 1) % 100 == int(m.group(2)[-2:]):
        y = int(m.group(1))
        return date(y, 4, 1), date(y + 1, 3, 31)
    m = re.fullmatch(r"(\d{4})[-/](\d{1,2})", low)
    if m and 1 <= int(m.group(2)) <= 12:
        return _month(int(m.group(1)), int(m.group(2)))
    m = re.fullmatch(r"(\d{1,2})[-/]?(\d{4})", low)
    if m and 1 <= int(m.group(1)) <= 12:
        return _month(int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"([a-z]+)[\s,'-]*(\d{4})", low)
    if m and m.group(1)[:3] in MONTHS:
        return _month(int(m.group(2)), MONTHS[m.group(1)[:3]])
    raise ValueError(f"Period {period!r} not understood. Use 2025-10, 102025, October 2025 or 2025-26")


def fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def period_dict(start: date, end: date) -> Dict[str, str]:
    return {"from": start.isoformat(), "to": end.isoformat()}
