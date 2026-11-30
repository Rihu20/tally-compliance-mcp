"""Configuration: bundled defaults (data/config.yaml) merged with the user's YAML file and env vars.

Environment variables (handy for Claude Desktop / MCPB):
    TALLY_COMPLIANCE_CONFIG  path to a user config.yaml
    TALLY_HOST, TALLY_PORT, TALLY_COMPANY, TALLY_COMPLIANCE_OUTPUT, COMPANY_GSTIN, COMPANY_AATO_CRORE, COMPANY_FY
"""

from __future__ import annotations

import copy
import os
from datetime import date
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Optional, Union

import yaml

PathLike = Union[str, Path]


def _defaults() -> Dict[str, Any]:
    text = resources.files("tally_compliance_mcp").joinpath("data").joinpath("config.yaml").read_text(encoding="utf-8")
    return yaml.safe_load(text)


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge ``override`` into a copy of ``base`` (lists and scalars are replaced)."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def load_config(path: Optional[PathLike] = None, overrides: Optional[Dict[str, Any]] = None,
                use_env: bool = True) -> Dict[str, Any]:
    """Defaults <- user YAML (``path`` or $TALLY_COMPLIANCE_CONFIG) <- env vars <- ``overrides``."""
    cfg = _defaults()
    path = path or (os.environ.get("TALLY_COMPLIANCE_CONFIG") if use_env else None)
    if path:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Config file not found: {p}")
        cfg = deep_merge(cfg, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
    if use_env:
        env_map = {
            "TALLY_HOST": ("tally", "host", str), "TALLY_PORT": ("tally", "port", int),
            "TALLY_COMPANY": ("tally", "company", str), "COMPANY_GSTIN": ("company", "gstin", str),
            "COMPANY_AATO_CRORE": ("company", "aato_crore", float), "COMPANY_FY": ("company", "fy", str),
        }
        for var, (section, key, cast) in env_map.items():
            if os.environ.get(var, "").strip():
                cfg[section][key] = cast(os.environ[var].strip())
        if os.environ.get("TALLY_COMPLIANCE_OUTPUT", "").strip():
            cfg["output_folder"] = os.environ["TALLY_COMPLIANCE_OUTPUT"].strip()
    if overrides:
        cfg = deep_merge(cfg, overrides)
    return cfg


def company_state(cfg: Dict[str, Any]) -> str:
    """Company GST state code from config (state_code, else first 2 digits of the GSTIN)."""
    comp = cfg["company"]
    code = str(comp.get("state_code") or "").strip()
    if code:
        return code.zfill(2)
    gstin = str(comp.get("gstin") or "").strip()
    return gstin[:2] if len(gstin) >= 2 and gstin[:2].isdigit() else ""


def output_folder(cfg: Dict[str, Any]) -> Path:
    folder = Path(cfg.get("output_folder") or "tally-compliance-output")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def fy_label(cfg: Dict[str, Any], today: Optional[date] = None) -> str:
    from india_fy import fy_from_date

    return str(cfg["company"].get("fy") or fy_from_date(today or date.today()))
