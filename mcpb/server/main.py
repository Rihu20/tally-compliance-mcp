"""Entry point inside the .mcpb bundle: bundled dependencies live in ./lib.

``site.addsitedir`` (not a plain sys.path insert) so that .pth files in lib are processed - pywin32,
which the MCP SDK needs on Windows, only works through its .pth file.
"""

import os
import site
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "lib")
site.addsitedir(LIB)
sys.path.remove(LIB)
sys.path.insert(0, LIB)  # bundled packages win over anything installed globally

from tally_compliance_mcp.server import main  # noqa: E402

main([])
