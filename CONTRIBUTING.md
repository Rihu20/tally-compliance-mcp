# Contributing to tally-compliance-mcp

Thank you for helping! This project is beginner-friendly. If you are new to open
source, start with [GOOD_FIRST_ISSUES.md](GOOD_FIRST_ISSUES.md).

## Setup

```bash
git clone https://github.com/Rihu20/tally-compliance-mcp.git
cd tally-compliance-mcp
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Ground rules

1. **No hardcoded tax law.** Every rate, threshold, due date, state code or schema
   version lives in a file under `src/*/data/` with a `source` and a
   `last_verified` date. If you change a value, update both fields and cite the
   official CBIC / CBDT / GSTN notification or circular in your PR.
2. **Tests for everything.** Every bug fix gets a test that fails before the fix.
3. **Keep it simple.** Plain functions, type hints, docstrings. Avoid new
   dependencies unless really needed.
4. **Small PRs.** One change per pull request is easiest to review.

## Never write to Tally

This server is read-only by design. Do not add code that builds Import requests, `TALLYMESSAGE` blocks or calls tallypy's `create_ledger` / `post_voucher`; `tests/test_readonly.py` will fail if you do.

## Adding a check

1. Plant one example in `src/tally_compliance_mcp/testing/sample_books.py` (`dirty_books`).
2. Write the check in `checks.py` returning `finding(...)` items with severity, rule, source and fix.
3. Add a test that finds it; keep `test_clean_books_have_no_findings` green.
4. Put any legal number in `data/config.yaml` with `source` and `last_verified`, and list it in VERIFY.md.

## Pull request checklist

- [ ] `pytest` passes locally
- [ ] New/changed behaviour has tests
- [ ] Data changes cite an official source and update `last_verified`
- [ ] `CHANGELOG.md` updated under "Unreleased"

## Reporting a wrong rate or rule

Open an issue using the "Bug report" template and link the official source
(notification number, date, and URL). Tax correctness reports are our highest
priority.
