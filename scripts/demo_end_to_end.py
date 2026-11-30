"""End-to-end demo: start the mock TallyPrime, launch the MCP server over stdio exactly as
Claude Desktop would, call tally_status and health_report, and print a summary.

    python scripts/demo_end_to_end.py
    python scripts/demo_end_to_end.py --clean        # sample books without problems
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict

import anyio
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tally_compliance_mcp.testing import ComplianceMockServer, clean_books, dirty_books, sample_config  # noqa: E402


async def run_session(config_path: Path, period: str, errlog: Any) -> Dict[str, Any]:
    import os

    from mcp.client.stdio import get_default_environment

    env = get_default_environment()
    if os.environ.get("TALLY_COMPLIANCE_DEBUG_STACKS"):
        env["TALLY_COMPLIANCE_DEBUG_STACKS"] = os.environ["TALLY_COMPLIANCE_DEBUG_STACKS"]
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "tally_compliance_mcp", "--config", str(config_path)], env=env)
    # The server's stderr (its log) goes to a real file: an unread pipe or a test-capture object would block it.
    async with stdio_client(params, errlog=errlog) as (read, write):
        async with ClientSession(read, write) as session:
            with anyio.fail_after(TIMEOUT_SECONDS):  # a stalled transport fails loudly instead of hanging
                init = await session.initialize()
                tools = [t.name for t in (await session.list_tools()).tools]
                status = json.loads((await session.call_tool("tally_status", {})).content[0].text)
                report = json.loads((await session.call_tool("health_report", {"period": period})).content[0].text)
            return {"server": init.serverInfo.name, "tools": tools, "status": status, "report": report}


TIMEOUT_SECONDS = 600


def main(argv: Any = None) -> Dict[str, Any]:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--clean", action="store_true")
    p.add_argument("--period", default="2025-10")
    p.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "tally-compliance-demo"))
    a = p.parse_args(argv)
    with ComplianceMockServer(clean_books() if a.clean else dirty_books()) as mock:
        cfg_path = Path(a.out) / "demo_config.yaml"
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        cfg_path.write_text(yaml.safe_dump(sample_config(a.out, mock.port)), encoding="utf-8")
        with open(Path(a.out) / "server_stderr.log", "w", encoding="utf-8") as errlog:
            result = anyio.run(run_session, cfg_path, a.period, errlog)
        writes = [r for r in mock.requests if "IMPORT" in r.upper() or "<TALLYMESSAGE" in r.upper()]
    rep, st = result["report"], result["status"]
    print(f"MCP server '{result['server']}' over stdio - {len(result['tools'])} tools")
    print(f"Tally: {st['tally_version']} | company: {st['selected_company']} | books from {st['books_period']['books_from']}")
    print(f"\nHEALTH REPORT  {rep['company']}  {rep['period']['from']} to {rep['period']['to']}")
    print(f"Score {rep['score']}/100  grade {rep['grade']}   HIGH {rep['counts']['HIGH']}  MEDIUM {rep['counts']['MEDIUM']}  "
          f"LOW {rep['counts']['LOW']}")
    for c in rep["checks"]:
        cnt = c["counts"]
        first = f"  e.g. {c['top_findings'][0][:90]}" if c["top_findings"] else ""
        print(f"  {c['title'][:46]:46} H{cnt['HIGH']:>2} M{cnt['MEDIUM']:>2} L{cnt['LOW']:>2}{first}")
    print(f"\nExcel: {rep['excel_report']}")
    print(f"Tally requests made: {rep['tally_requests']} | write requests sent to Tally: {len(writes)}")
    result["write_requests"] = len(writes)
    return result


if __name__ == "__main__":
    main()
