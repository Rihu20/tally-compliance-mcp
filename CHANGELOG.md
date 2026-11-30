# Changelog

All notable changes to this project are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-11-27

### Added
- Read-only MCP server (FastMCP, stdio) for TallyPrime with 14 tools: `tally_status`, nine compliance checks,
  `reconcile_2b`, `build_gstr1`, `upcoming_due_dates`, `health_report` (score + Excel workbook).
- Prompts `monthly_gst_review`, `tds_review`, `pre_audit_checklist`.
- Read-only guard on every request (tallypy `is_import_request`), disabled write methods, and tests proving no
  write request is sent.
- Month-by-month voucher paging with a per-month cache.
- Clear messages for Tally not running / XML port off, no company open, non-Tally answer, Educational mode.
- `config.yaml` with sources and `last_verified` for every legal number; env-var overrides for MCPB.
- Mock TallyPrime with sample books containing one example of every problem, plus clean books.
- End-to-end stdio demo script and MCPB manifest/build script.
- Compact replies: at most `reply.max_findings` (40) findings per tool reply, `health_report` returns HIGH findings
  only unless `include_details=true`, and structured-output duplicates are off. Large single stdio messages
  stalled the connection on Windows during testing.
- `--prewarm` option: import the engine packages before serving (synchronous; a background import thread deadlocked
  on Windows when numpy loaded in two threads).
- `TALLY_COMPLIANCE_DEBUG_STACKS=<seconds>` env var: dump all thread stacks to the server's stderr for troubleshooting.
