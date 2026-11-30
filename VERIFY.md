# Items to verify

Every legal rule, threshold and rate this server uses is listed here with its source. Numbers live in
`src/tally_compliance_mcp/data/config.yaml` or in the engine packages' data files, never in Python code.
Please check each one and update `last_verified`.

## Legal rules and thresholds

| # | Rule / number | Used by | Where it lives | Source cited | What to verify |
|---|---------------|---------|----------------|--------------|----------------|
| 1 | GST 2.0 effective **22-09-2025**; **12% and 28%** removed for most items | `check_old_gst_rates` | `config.yaml` → `gst.gst_2_0` | Notification 9/2025-CT(Rate) dated 17-09-2025 | Date and slab list; items still at 28% (tobacco) will show as findings |
| 2 | Standard GST rate list `0, 0.1, 0.25, 1, 1.5, 3, 5, 6, 7.5, 12, 18, 28, 40` | rate derivation | `config.yaml` → `gst.standard_rates` | gst-calc-india `gst_config.json` | Current notified rates |
| 3 | Intra-state → CGST+SGST/UTGST; inter-state → IGST | `check_gst_tax_type` | logic | IGST Act Sec 7 & 8 | SEZ/export vouchers (IGST even within a state) are **not** yet excluded, so they may show as false positives |
| 4 | HSN digits: 4 (AATO ≤ ₹5 Cr), 6 (> ₹5 Cr) | `check_hsn` | hsn-sac-india `data/config.json` + `company.aato_crore` | Notification 78/2020-CT | B2C relaxation for small taxpayers is not applied here (all sales lines are checked) |
| 5 | GSTIN structure, check digit, state codes | `check_party_gstins` | indian-tax-ids data | CGST Rule 10 | Special GSTIN kinds (TDS, UIN …) are accepted as valid |
| 6 | PAN required; **206AA** higher TDS rate without PAN | `check_party_gstins`, `check_tds_missed` | tds-calc-india rules | Sec 139A, 206AA | Missing PAN is flagged only for creditors without GSTIN |
| 7 | TDS sections, rates and thresholds: **194C** 1%/2%, ₹30,000/₹1,00,000; **194J** 2%/10%, ₹50,000; **194I** 2%/10%, ₹50,000 per month; **194H** 2%, ₹20,000; **194Q** 0.1% above ₹50 lakh; **194T** 10%, ₹20,000; **194A** 10%, ₹50,000/₹1,00,000/₹10,000 | `check_tds_missed` | tds-calc-india `tds_rules_2025-26.json` / `tds_rules_2026-27.json` | Finance Act 2025 etc. (see that repo's VERIFY.md) | The 2026-27 file is **low confidence** (Income-tax Act 2025) |
| 8 | 194Q applies only if the buyer's turnover > ₹10 crore | `check_tds_missed` | `config.yaml` → `tds.buyer_turnover_above_10cr` | Sec 194Q | Set the flag for each client |
| 9 | TDS thresholds counted **from FY start** to the period end, per party and section family | `check_tds_missed` | logic | Sec 194C/194J etc. | Practice for parties whose PAN differs from the ledger |
| 10 | Cash payment limit **₹10,000** per person per day; **₹35,000** for goods-carriage operators | `check_cash_payments` | `config.yaml` → `cash_40A3` | Sec 40A(3), Rule 6DD | Rule 6DD exceptions are not modelled; the new-Act section number (from 01-04-2026) is not recorded |
| 11 | Cash receipt of **₹2,00,000 or more** prohibited (per person per day / transaction / event); penalty Sec 271DA | `check_cash_payments` | `config.yaml` → `cash_269ST` | Sec 269ST | Only per party per day is checked; new-Act section number |
| 12 | MSME payment: **45 days** with written agreement, **15 days** without | `check_msme_43bh` | `config.yaml` → `msme_43bh` | Sec 43B(h) with MSMED Act Sec 15 | Applies to micro and small enterprises only (not medium). **Check whether traders registered on Udyam are covered**; I understand their registration is for priority-sector lending only. You maintain the MSME list. Sec 43B(h) bites at year end, but the tool flags as of the period end |
| 13 | Educational mode allows only dates **1, 2 and 31** | error message | `config.yaml` → `educational_mode` | TallyPrime Help | Confirm for the current TallyPrime release |
| 14 | ITC only for invoices in GSTR-2B | `reconcile_2b` | gst-recon | CGST Sec 16(2)(aa), Rule 36(4) | |
| 15 | Due dates (GST, TDS, PF, ESI, advance tax, ITR) | `upcoming_due_dates` | india-fy `due_dates.yaml` | see india-fy VERIFY.md | Extensions by notification |
| 16 | Health score weights HIGH 10, MEDIUM 4, LOW 1; grades A ≥ 90, B ≥ 75, C ≥ 50 | `health_report` | `config.yaml` → `scoring` | Policy choice, not law | Adjust to taste |
| 17 | Severity choices (e.g. missing GSTIN = LOW, debtor in credit = LOW, short TDS = MEDIUM, no TDS = HIGH) | all checks | code / `gst.missing_gstin_severity` | Policy choice | Agree with your practice |

## Tally XML details (from documentation, tested only against the mock)

| # | Item | Where |
|---|------|-------|
| T1 | Voucher fields `REFERENCE` (supplier invoice no.), `REFERENCEDATE`, `PLACEOFSUPPLY` (state name), `PARTYGSTIN`, `ALLINVENTORYENTRIES.LIST/STOCKITEMNAME` | `tally.py` `VOUCHER_FETCH` |
| T2 | Ledger PAN in `INCOMETAXNUMBER`; GSTIN/state via tallypy (`LEDGSTREGDETAILS.LIST` / `PARTYGSTIN`) | `tally.py` `LEDGER_FETCH` |
| T3 | Stock item HSN in `HSNDETAILS.LIST/HSNCODE` or `GSTDETAILS.LIST/HSNCODE` (latest `APPLICABLEFROM`), else `HSNCODE` | `tally.py` `_hsn_of` |
| T4 | Company `STATENAME`, `GSTIN`, `BOOKSFROM` on the Company collection | `tally.py` `COMPANY_FETCH` |
| T5 | Bill-wise outstanding via a `Bill` collection (`BILLDATE`, `CLOSINGBALANCE`, positive = payable) | `Books.bills` |
| T6 | Educational-mode error text contains "Educational" | `ReadOnlyTallyClient.post` |
| T7 | Tax ledgers recognised by name (`CGST`, `SGST`, `UTGST`, `IGST`, `CESS`, `TDS`) | `config.yaml` → `ledgers.tax_name_patterns` |

Run `python ../04-tallypy/scripts/smoke_test.py` against your real Tally first; then run
`tally_status` and one check from Claude and compare with what Tally shows.
