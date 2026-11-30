# Claude Desktop extension (.mcpb)

A `.mcpb` file installs this server in Claude Desktop with one double-click. Claude Desktop then asks for the
Tally host/port, company name, GSTIN, turnover, and optionally a `config.yaml` and output folder.

## Build

Requirements: Python 3.10+ and Node.js (for `npx @anthropic-ai/mcpb`).

```bash
# while the engine packages are not on GitHub/PyPI yet, install them from the sibling folders:
python scripts/build_mcpb.py --local-engines ..
# once they are published:
python scripts/build_mcpb.py
```

Output: `tally-compliance-mcp.mcpb` in the repo root (ignored by git).

What the script does:
1. copies `manifest.json` and `server/main.py` into `mcpb/build/bundle/`
2. `pip install --target mcpb/build/bundle/server/lib` this package and its dependencies
3. `npx @anthropic-ai/mcpb validate` then `pack`

**Platform note:** the bundle includes compiled wheels (e.g. `pydantic-core`) for the Python version and OS used
to build it, and it runs with the user's `python`. Build on Windows with the Python version your users have, or
publish one bundle per platform.

## Install

Double-click `tally-compliance-mcp.mcpb` (or Claude Desktop → Settings → Extensions → Install extension), fill in
the settings, and make sure TallyPrime's XML port is on (F1 → Settings → Connectivity).
