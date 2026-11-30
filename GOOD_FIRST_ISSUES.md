# Good First Issues

Each new check needs: a planted example in `testing/sample_books.py`, a test that finds it, the clean-books test
still passing, and any legal number in `config.yaml` with `source` and `last_verified`.

1. **RCM liability check** - purchases from unregistered suppliers or of notified services (GTA, legal, security)
   with no RCM tax ledger entry. Notified services list in config with the notification number.

2. **E-way bill check** - sales/purchase vouchers of goods above the e-way bill limit (config, with source)
   with no e-way bill number in the voucher.

3. **194R check** - benefits/perquisites to business parties (map ledgers like "Gifts to Dealers") above
   ₹20,000 (verify threshold) with no TDS.

4. **SEZ / export exclusion in `check_gst_tax_type`** - don't flag IGST on vouchers to SEZ/export parties (use
   the party's GST registration type from `LEDGSTREGDETAILS.LIST`).

5. **Migrate to MCP Python SDK 2.x** - FastMCP was renamed `MCPServer`; update `server.py`, the tests' in-memory
   client and the version pin, keeping behaviour identical.
