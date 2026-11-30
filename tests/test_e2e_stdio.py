"""Launch the real server process over stdio (like Claude Desktop) against the mock Tally."""

import runpy
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_end_to_end.py"


def load():
    return runpy.run_path(str(SCRIPT))


def test_end_to_end_dirty(tmp_path, capsys):
    result = load()["main"](["--out", str(tmp_path)])
    assert result["server"] == "tally-compliance" and len(result["tools"]) == 14
    assert result["status"]["reachable"] and result["report"]["grade"] == "D"
    assert result["write_requests"] == 0
    assert Path(result["report"]["excel_report"]).exists()
    assert "HEALTH REPORT" in capsys.readouterr().out


def test_end_to_end_clean(tmp_path):
    result = load()["main"](["--clean", "--out", str(tmp_path)])
    assert result["report"]["score"] == 100 and result["write_requests"] == 0
