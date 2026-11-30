"""Build the Claude Desktop extension (tally-compliance-mcp.mcpb).

Needs Node.js (for `npx @anthropic-ai/mcpb`) and Python 3.10+.

    python scripts/build_mcpb.py                      # deps from GitHub (pyproject)
    python scripts/build_mcpb.py --local-engines ..   # deps from sibling folders (before they are pushed)

The bundle contains compiled wheels (pydantic-core etc.) for the Python version and OS it was built on.
Build it on the platform/Python you ship for.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINES = ["01-indian-tax-ids", "03-gst-calc-india", "04-tallypy", "05-gstr1-builder", "06-gst-recon",
           "08-hsn-sac-india", "09-india-fy", "10-tds-calc-india"]


def run(cmd: list, **kw) -> None:  # type: ignore[type-arg]
    print("+", " ".join(str(c) for c in cmd))
    subprocess.run(cmd, check=True, **kw)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--local-engines", help="Folder that holds the engine repos (e.g. '..')")
    p.add_argument("--out", default=str(ROOT / "tally-compliance-mcp.mcpb"))
    a = p.parse_args()
    build = ROOT / "mcpb" / "build" / "bundle"
    if build.exists():
        shutil.rmtree(build)
    (build / "server").mkdir(parents=True)
    shutil.copy(ROOT / "mcpb" / "manifest.json", build / "manifest.json")
    shutil.copy(ROOT / "mcpb" / "server" / "main.py", build / "server" / "main.py")
    shutil.copy(ROOT / "LICENSE", build / "LICENSE")
    lib = build / "server" / "lib"
    pip = [sys.executable, "-m", "pip", "install", "--quiet", "--target", str(lib)]
    if a.local_engines:
        base = Path(a.local_engines).resolve()
        run(pip + [str(base / e) for e in ENGINES] + ["mcp>=1.10,<2", "PyYAML>=5.4", "openpyxl>=3.0"])
        run(pip + ["--no-deps", str(ROOT)])
    else:
        run(pip + [str(ROOT)])
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        print("npx not found: install Node.js, then run: npx @anthropic-ai/mcpb pack mcpb/build/bundle <out>.mcpb")
        return 1
    run([npx, "-y", "@anthropic-ai/mcpb", "validate", str(build / "manifest.json")])
    run([npx, "-y", "@anthropic-ai/mcpb", "pack", str(build), a.out])
    print(f"Built {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
