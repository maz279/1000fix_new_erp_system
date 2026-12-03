# A06 Supply Chain — ERP audit and remediation (20–21 Nov 2026)

Branch `fix/a06-erp-audit`; ledger `A06_ERP_AUDIT_LEDGER_2026-11-20.md`; builder brief `A06_ERP_BUILDER_BRIEF.md`.

Scope: M15 Spare Parts & Inventory, M41 Warehouse, M16 Procurement, M42 Supplier Relationship,
M43 Demand Planning, M44 Import & Landed Cost, and their hand-offs to finance (M19 GL, M52 AP,
M50 treasury, M51 VAT), A02 service jobs (M01/M02/M31 part issue), M14 refurbishment, M37
catalogue, M38 storefront, M63 approvals and the A07 asset registers.
(cd_consignment is M03 / A02 and was audited by the A02 session; only the M15 hand-off is here.)
Branch `fix/a06-erp-audit` (worktree `1000 fix/a06erp-wt`), base d0589b7b.

## How it was checked
- Five read-only audits (M15, M41, M16+M42, M43+M44, and one cross-cutting audit of money-to-ledger
  and cross-area hand-offs) against the six specs, with SELECT-only SQL on a copy of fix_real.
  ≈200 findings (6 P0), each with file:line evidence; the lead re-checked the P0s in the code.
- Eight owner decisions (D1-D8, below), all taken as recommended.
- Five builder streams, each in its own worktree with its own test DB and fix_real copy; every fix
  has an ORM test; each stream ran a mutation check (defect re-introduced -> a test goes red):
  LEDGER 20/20, M15 29/29, M41 33/33, M43/M44 7/7, P2P 48/48, integration 3/3.
- Integration on `fix/a06-erp-audit`: the streams merged, cross-stream defects fixed (below), then
  an end-to-end probe on a fix_real copy and a chunked regression.

## What was wrong — headline defects (fixed)
1. **Stock never reached the general ledger (P0).** Every movement only wrote a row to a holding
   account (110999) for a month-end journal someone would type; fix_real's BDT 165.26M of stock
   showed 0 in the GL. Now (D1) every receipt, issue to a job, return, transfer between branches,
   count difference, write-off, RTV and price variance posts its own balanced journal at the moment
   it happens, on the legacy chart (D2): stock by brand (Samsung 100506, Xiaomi 100508, Huawei
   100509, Whirlpool 100511, others 100502), received-not-billed 100503, parts cost 600002,
   count/write-off 500905, price variance 600007 — each line at the stock's own branch OU.
   Take-on (D4) proven on the fix_real copy: 28 entries (one per OU), BDT 165,260,650.54; the new
   Stock-to-GL Tie-out report shows subledger = GL to the paisa.
2. **A purchase order's goods could be received twice (P0)**: a manual M15 receipt against a PO was
   invisible to M16, so the M16 receipt took the goods in again. Receipts against a PO now come only
   through M16's goods receipt.
3. **USD vendor bills were booked as taka (P0)**: USD 100 posted BDT 100; approval bands, TDS and
   VDS were computed on the USD figure. (P2P stream: full FX, D5.)
4. **The warehouse could ship stock with no document behind it (P0)**: a wave line or cross-dock of
   manual/job/refurb demand wrote the stock off as a "shipment". Nothing leaves the warehouse now
   without an M15 transfer, RTV or job issue.
5. **Received-not-billed never cleared**: local receipts credited nothing, the bill debited
   GRNI for everything (services included). Now the receipt credits 100503 and the bill clears it
   at the received value, price difference to 600007, rate difference to 500030.
6. **Imports**: an LC payment and the supplier's bill could both be paid (D6: the LC payment now
   settles the bill, or is an advance on 10255 that the bill applies); variance account 610000 did
   not exist (now 600007); customs was credited with the computed, not the assessed, figure; duty was
   spread by value instead of each line's own HS duty; CIF/CFR assessable value left out freight
   and insurance; serialised imported parts could never be received.
7. **Replenishment ordered twice** (M43 plan and M15 sweep both raised requisitions) and bought
   from suppliers what a van or branch should get from the warehouse (D7: one engine; vans and
   branches by transfer). Safety stock now includes lead-time variability.
8. **Controls**: quarantine release by anyone (now Quality Manager / Inventory Controller); returns
   of parts from closed, invoiced jobs; warranty jobs drawing non-warranty stock (D3); counts
   double-counting movements made between count and approval; count losses breaking reservations
   and stopping the expiry job; van reconciliation by total pieces only; transfers across companies;
   operators arming automatic wave release, re-pointing bins to other ledger locations, editing
   handling-equipment requirements; put-away override bypass; sealed-bid / screening / requester
   segregation gaps; payments to sanctioned suppliers; non-PO bills buying stock parts.
9. **Data**: 4,863 stock buckets (BDT 38.4M) stamped with the main OU instead of their branch's,
   hiding stock from branch users (repaired by migration); the receiving branch could not see a
   transfer addressed to it.
10. **Reports and KPIs**: date ranges and Dhaka dates on every A06 report; ageing that works without
    lots; stock-out KPI on real minimums (14,011 of 16,178 parts "out" was the default min 5);
    honest pick accuracy; seven new M41 reports including slot-vs-ledger reconciliation; new M15
    registers; WAPE/bias/fill rate in M43.

## Integration (lead) — cross-stream defects found only after merging
- Imports posted their own journals to the retired 110999: now each part's brand stock account at
  the receiving/holding branch, with M15's rows linked to the import's entry (never posted twice);
  a later serial receipt links to the import's goods entry. Probe: 0 import lines on 110999.
- Two transfer posting paths (LEDGER hook and M15 rows): one path in a real-time company.
- Two uncosted-issue controls (X19): one control — a controller's approval of the issue or an
  approved release, either honoured by the other check.
- Import entries dated in UTC, stock entries in Dhaka: a receipt between 00:00 and 06:00 Dhaka would
  have split across two periods. Import entries now take the Dhaka business date.
- Stock-to-GL tie-out flagged a 2-paisa unit-cost rounding as a break: GL vs subledger stays exact;
  subledger vs qty x unit cost now has a provable rounding bound (tested both ways).
- The item master and its standard-cost action move from M41 to M15 (no cost in M41).
- Tests that encoded replaced behaviour updated (A02 d11 return-after-delivery, A36 van custodian).


## Verification (21 Nov 2026, merged branch incl. A02 pass 2, A04 and A07)
- Full chunked regression on a test-template copy upgraded with the 54 changed modules: inventory 590/0,
  imports 241/0, demand planning 150/0, GL 341/0, AP 235/0, requisition + supplier portal 394/0,
  A06 workspace screens 916/0, A07 money and fixed-asset suites 216/0. A02 links 757/762: the five
  failures are an A02 pass-2 field-cash defect (a cd_front_desk method needs a `reference` that the
  new cd_field_service caller does not pass, harmless where cd_front_desk_finance is installed, i.e.
  fix_real and fix_dev), reported to and fixed by the A02 session.
- On a fix_real copy: ledger, counter/storefront parts-cost and M44 suites 53/53; import probe: 0 import
  lines on 110999, receipt and landed-cost rows linked to the import's own entries, GL = stock subledger
  to the paisa after take-on + a USD LC import.
- Deploy rehearsal on a fresh fix_real copy: -u 0 errors (200 s); data script idempotent; take-on 12,776
  rows, BDT 165,260,650.54; tie-out subledger = on-hand = GL; 658 suppliers reset; D8 limits set.

## Cross-area defects found during integration (fixed)
- A07 rent / garage / fit-out bills were refused by the new non-PO supplier rule (P09): a bill backed
  line by line by an approved A07 source document needs no M42 register entry (audit O6).
- GR/IR had lost its "invoiced, not received" side in the P2P rewrite: restored on the posted basis.
- M16 goods that are not spare parts left GRNI debited by the bill and never credited: accrued at receipt.
- Cost-document bills compared against base BDT instead of the company currency.
- M43 converted to base BDT instead of the company currency.
- AP users could not open a bill (no read on its LC advance take-backs).
- Foreign import supplier bills withheld TDS/VDS already collected at customs.

## Owner decisions (20 Nov 2026, all the recommended option)
D1 real-time stock posting; D2 legacy account map; D3 brand warranty parts company-owned, warranty
jobs from warranty stores; D4 stock take-on, zero-cost lines to Finance; D5 full FX; D6 LC settles
the bill, accounts 10255/100812/100302/500030/600007, BDT 10 customs tolerance; D7 one replenishment
engine, vans/branches by transfer; D8 limits (count 2%, van 1%, transfer > BDT 50,000, write-off >
BDT 5,000, AP match +2%/+BDT 500, 3 quotes > BDT 50,000, emergency BDT 25,000).
21 Nov: 658 cut-over suppliers reset to prospect; forecast window 12 months / minimum history 6;
Redmi valued with Xiaomi (100508); 100510 cooler parts left unmapped. A02 (relayed): each workshop has
a non-warranty and a warranty store (fix_real W0003 / WARRANTY-HO, fix_dev HO-NWT / HO-WTY).

## Still open (needs a business figure or decision)
- 4,527 stock lines (fix_real) carry zero cost, in the legacy Stock Report too: Finance fills
  `all_working_folder/working/A06_zero_cost_pricing_template_2026-11-30.xlsx`, then
  `A06_load_zero_cost_prices.py` posts it (dry run first). The other 158 were priced from the legacy
  report and posted on 30 Nov (BDT 2,747,419.64, owner OK).
- Graded (refurbished) stock accounts on fix_dev (fix_real set 30 Nov, see below).
- LCA coverage: top-up or replacement LCAs.
- 0 Procurement Managers are appointed; the 658 prospect suppliers are onboarded in waves (documents,
  screening, qualification with approved categories) before POs can be sent to them.
- W0001: lay out zones/bins, then load opening slots (tool built).
- Deferred features (listed in the ledger): Croston/seasonal forecasting, portal RFQ bidding,
  multi-line requisitions with UoM, automatic put-away, per-category scorecard weights.

## Deploy record
- 22 Nov 2026 (wave shared with the A02 pass-2 follow-ups, user-approved for both). Backups
  `_migration/backups/fix_{real,dev}_pre_a06_erp_2026-11-22.dump`.
- Landed fast-forward efbfee5b..19dad0e3 on `fix/a03-live-data-and-pending-work`, pushed; `fix/a06-erp-audit`
  pushed.
- `-u` cd_ap_ext, cd_asset_finance_hse_bridge, cd_data_case, cd_demand_plan, cd_field_service, cd_gl_ext,
  cd_import_order, cd_inventory, cd_p03_portal, cd_requisition, cd_service_order, cd_subscription,
  cd_vendor_portal, cd_wms_structure, cd_workshop on fix_real (199 s) and fix_dev (166 s): 0 errors.
  One restart of 8069 / 8090 at 17:21:37 UTC (21 Nov); registries loaded with no error.
- Data (script `deploy_a06_data.py`, rehearsed and idempotent): D8 limits, AP match tolerances, forecast
  12/6, 658 (fix_real) / 23,817 (fix_dev) cut-over "qualified" suppliers reset to prospect, workshop
  stores (fix_real W0003 + WARRANTY-HO; fix_dev HO-NWT + HO-WTY).
- fix_real stock take-on at 17:22:59 UTC: 12,776 rows, BDT 165,260,650.54 by brand stock account and
  branch OU; tie-out subledger = on-hand = GL; fix_real posts every stock movement in real time from then.
  4,685 zero-cost lines for Finance: `all_working_folder/working/A06_fix_real_zero_cost_stock_lines_2026-11-22.csv`.
- fix_dev keeps the old cut-over (no take-on). Its chart is generic: AP / import roles pointed at its own
  accounts (GRNI 211100, PPV and import variance 610000, FX 641000); its LC-margin role stays unset
  (an LC there fails closed until Finance names one).
- Live probe on both ports: 196/197 A06 reports and list screens; the one flag is the van-recon blind
  count (expected quantity hidden from a non-controller, by design).
- Also published with this push (not A06): 4ad0c295 "payables-open KPI counts the take-on lane too" (A08 M52).

## Post-deploy (22-30 Nov 2026)

- Final regression at the deployed code (441a8b0b), every chunk 0 failed: inventory + WMS 590, imports 241,
  demand plan 150, GL 341, AP 235, requisition + vendor portal 394, A02 core 762, A02 front desk /
  finance / MSP / warranty / device / consignment / data case / subscription 1,248, A07 197, P03 916.
  Two date-assert tests failed only when the run crossed Dhaka midnight and passed in daytime; the
  counter-sale suite needed cd_front_desk_finance installed on the private test DB (it is installed live).
- Cross-area proof on a fresh clone at shared tip 7bf8f388 (-u all clean): A06 x37 tests ran (not skipped)
  and pass. A counter sale books its parts cost once at sale time (Dr 600002 / Cr brand stock) and the
  refund reverses it once. A storefront dispatch books its parts cost once through retries and the hourly
  job. Neither leaks cost into the revenue entry.
- A02 counter-sale test made mode-aware (owner decision 30 Nov). The suspense row is `posted` on a
  real-time company and `pending_gl_cutover` before cut-over. The no-parameter fallback test skips on a
  chart without the engine's default accounts (fix_real has no 211000), and the fail-closed test covers
  that path. Verified: real-time on 17/0 (1 skip), off 15/0 (1 skip).
- Owner decisions carried out 30 Nov:
  - The 3 seed dynamic price rules (Demand Surge +15%, Off-Peak -10%, Clearance -25%, from
    `db/seeds/seed.py`) were active on live fix_real and fix_dev, on both channels. They are disabled
    through `action_disable` with the reason recorded; no dynamic rule is active. fix_real had taken
    no storefront orders yet.
  - fix_dev: account 100812 L/C Margin created for 1000Fix Services Limited (fix_real's definition);
    the LC-margin role already named it.
  - Zero-cost stock dry run against the legacy `Stock Report.xlsx`, matched by `legacy_reference`:
    158 of 4,685 lines take the part's quantity-weighted report cost elsewhere (BDT 2,747,419.63; one
    line's report costs differ by more than 50%). 4,527 lines cost 0 on every row of the legacy report
    itself, so only Finance can price them. Files: `A06_zero_cost_match_dryrun_2026-11-30.csv` and
    `A06_zero_cost_unmatched_2026-11-30.csv` in `all_working_folder/working/`.
  - The 158 were POSTED on fix_real 30 Nov on the owner's OK, after a backup
    (`_migration/backups/fix_real_pre_a06_zero_cost_158_2026-11-30.dump`) and a rolled-back
    rehearsal. Path: `action_price_uncosted_stock` (Dr brand stock / Cr 300101). Result: 158
    revaluation rows posted as 158 journal entries (STJ/2026/11/0029 onward), BDT 2,747,419.64;
    the stock / GL tie-out holds before and after.
  - The remaining 4,527 lines (2,263 parts) have no cost anywhere: none on the part master
    (unit, average or list cost) either. Owner decision: a template and loader for Finance.
    `A06_zero_cost_pricing_template_2026-11-30.xlsx` (protected sheet; only the yellow Unit Cost and
    Note columns are editable; positive-cost validation) and `A06_load_zero_cost_prices.py`. The
    loader dry-runs by default and refuses a line that has moved, gained a cost or has a bad price;
    COMMIT=1 posts through the same method. Tested on fix_real in dry run: a bad sheet was refused
    with nothing posted, and a valid 5-line sheet priced BDT 520.00 with the tie-out intact, then
    rolled back.
  - Procurement Manager: left unassigned on the owner's decision; high-value purchase approvals
    wait for an appointment.
- Clean-up (owner OK 22 Nov): every A06 worktree, branch and private DB removed.
- X17 graded (refurbished) stock accounts SET on fix_real 30 Nov on the owner's decision, after a
  backup (`_migration/backups/fix_real_pre_a06_graded_accounts_2026-11-30.dump`): graded_stock = 100513,
  graded_intake = new account 200130 "Graded Refurb Intake Clearing" (current liability). The stock / GL
  tie-out holds. fix_dev (generic chart) is not set: a graded unit there fails closed.
- Re-run at the current shared tip (30 Nov, 153 commits after the deployed code; clones of fix_real
  with -u all, price rules off): see "Regression 30 Nov" below.

## Regression 30 Nov 2026 (fix_real clones, shared tip 23f9cd6c)

Run on two clones of fix_real (`fix_audit_1129`), -u all, so the suites meet fix_real's own
settings rather than a clean test database. The Docker/WSL VM was torn down and recreated twice
during the day (09:11 and 11:20 UTC); every chunk after a stop skipped (the test harness skips when
the DB is unreachable), so those chunks were rerun.

What a fix_real clone has that a clean test DB does not, and how the A06 suites now deal with it
(each pin is inside the test's rolled-back transaction; nothing on any database changes):

| fix_real setting | Effect on the old tests | Change |
|---|---|---|
| Real-time stock posting since the 22 Nov take-on | suspense-mode asserts fail | M15 / M44 fixtures pin suspense mode; real time keeps its own suites |
| D8 transfer limit 50,000 and write-off limit 5,000 | auto-approved where a test expects a second approver | inventory fixture pins transfer 0; the scrap test sets a 500 limit |
| Owner's forecast window 12 / 6 months (21 Nov) | 3-month histories "not ready" | M43 fixture pins the shipped 3 / 2 |
| First branch sits in OU 3 | requisition OU != fixture OU | M43 fixture takes the branch's OU |
| Real staff in Inventory Controller / Import Approver | "group ships empty" fails | tests check that no role grants the approver implicitly |
| AP control account 200101 (not 211000) | AP line not found | shared AP fixture resolves the account as the posting code does |
| Odoo demo currency rates (USD is the base, BDT 100.59) | a raw `rate` of 1/125 reads as 12,573.75 BDT/USD | the rate helper writes `inverse_company_rate` (BDT per unit) |
| D6 default customs account 100302 | a blank parameter does not fail | the test names an account code the chart lacks |

New test: `test_m44_c03r` covers fix_real's actual import path (real-time receipt + landed-cost
finalise): goods and landed cost post to the part's stock account, nothing to suspense, nothing twice.
There was no test of this path before.

Results on the clones after the changes: inventory + WMS 590 (1 stale test fixed, its file 9/9),
imports 242/0, demand plan 150/0, A06 AP files (LC settlement, P2P money, supplier advance) 0 failed.

Defects and live findings from this run:

- **FX: stale rates were accepted (fixed in code, owner decision 30 Nov).** fix_real and fix_dev
  hold only Odoo's 2010 demo rates (USD 100.59 BDT, CNY, EUR). `bdt_rate` (cd_requisition; used by
  POs, RFQ bids, supplier terms, AP bills, supplier advances and the demand plan) refused a currency
  with no rate but took the 2010 one, so a USD PO today would have converted at 100.59. It now
  refuses a rate more than `cd_requisition.fx_rate_max_age_days` days (default 7) older than the
  document day; an unset or bad value means 7, never "any age". Test `test_p01_stale_rate_fails_closed`.
  No foreign-currency PO, bill or import exists on either database, so nothing booked is affected.
  Finance must record the day's USD / CNY / EUR rate before the first foreign document.
- **Odoo `admin` holds DOFA tier 4 (CFO) on fix_real and fix_dev**, assigned by hand (no code or
  data grants it). It could approve CFO-tier requisitions and every other tier-4 control.
  **Removed on fix_real 30 Nov on the owner's decision** (backup
  `_migration/backups/fix_real_pre_a06_admin_tier4_2026-11-30.dump`); tier 4 there is now
  ashish.kumar and rizwan. Left on fix_dev, where sessions drive live probes as admin. Test
  `test_m16_R03` fails on any clone taken before the change, as it should.
- **Periods counted from UTC midnight, not Dhaka midnight (fixed).** Found by the final run, which
  crossed Dhaka midnight. A Dhaka day starts at 18:00 UTC the day before; three A06 windows started
  at 00:00 UTC (06:00 Dhaka):
  - M15 brand consignment statement (`fix.consignment.reconciliation.action_compute`): stock received
    or issued 00:00-06:00 Dhaka on the first day was left out of the statement.
  - AP consignment settlement (`fix.ap.consignment.settlement`, M15 -> AP): a part used at 00:30
    Dhaka on the 1st was billed to the brand in the previous month (month-end cut-off).
  - M42 supplier scorecard responsiveness: a PO sent 00:00-06:00 Dhaka on the 1st fell out of its month.
  - M42 scorecard event consumer (`consume_supplier_fact`, po.acknowledged): filed the PO under the UTC
    date of `sent_at`, so the previous month's card was refreshed (test `test_m16_E02` failed at
    01:40 Dhaka; new deterministic test `test_m42_P01d`).
  - M43 observed lead times (domestic PO, import, plan close-out) took the UTC date of the send /
    commitment / approval stamp against a Dhaka receipt date: one day too long whenever the stamp
    fell 00:00-06:00 Dhaka, feeding reorder points (test `test_b19_lead_time_counts_dhaka_days`:
    22 on the old code, 21 on the fix). The PO-overdue message date had the same slip.
  A sweep of A06 code for `.date()` of a UTC timestamp found no others; A08's dispute ageing
  (`fix_ap_capture.py` resolved_at) has the same one-day slip and is left to A08.
  Each now opens and closes at Dhaka midnight; tests `test_the_brand_statement_period_starts_at_dhaka_midnight`,
  `test_consignment_settlement_period_is_in_dhaka_days`, `test_m42_P01c_responsiveness_counts_dhaka_days`
  each fail on the old code (0 instead of 5/1; 12 instead of 9; no data) and pass on the fix.

Final run on the fix_real clone (23:20-02:30 local, 30 Nov-1 Dec), all A06 changes in:

| Chunk | Tests | Failed | What failed |
|---|---|---|---|
| Inventory + WMS | 590 | 1 | brand statement at Dhaka midnight: the defect above, fixed (file 19/19) |
| Imports | 242 | 0 | |
| Demand plan | 150 | 0 | |
| AP | 256 | 10 | A08 expense / TDS tests vs fix_real's real expense policy and TDS table (not A06) |
| Requisition + vendor portal | 407 | 1 | R03: admin in CFO tier on the clone (removed on fix_real) |
| P03 (A06 screens) | 916 | 1 | D8 transfer limit in a screen fixture: pinned (files 31/31) |

Not runnable on a fix_real clone (reported, not changed; owned by other areas): A02 suites (their
fixture creates a second `fix.entity` for company 1, plus the QG-02 gate), A08 GL suites (they
hard-code the generic test chart: 121000, 600000 ...). These pass on a clean test database
(regression of 22 Nov).

Rerun inside the Dhaka early-hours window (1 Dec, 01:07-03:28 Dhaka; the hours when a UTC date
and the Dhaka date differ), all fixes in:

| Chunk | Tests | Failed |
|---|---|---|
| Inventory + WMS | 591 | 0 |
| Imports | 242 | 0 |
| P03 (A06 screens) | 916 | 0 |
| Demand plan | 151 | 0 (after two M43 tests were made to read the Dhaka day: they took "today" from the UTC server clock while the code plans in Dhaka days, which is why M43 statistics "failed across Dhaka midnight" in earlier runs) |
| Requisition + vendor portal | 409 | 1 (R03, admin on the pre-change clone) |
| AP | 257 | 10 (the A08 expense / TDS tests above; every A06 test passes) |

Cross-area check on a clean test database at the deployed code b273bfdb (1 Dec, copy of
fix_test_erprdy_intfix, -u all 0 errors), so other areas' suites meet their own fixtures:

| Chunk | Tests | Failed |
|---|---|---|
| A02 service order / workshop / field | 767 | 5 |
| A02b front desk / MSP / warranty / devices / consignment / data case / subscription | 1,283 | 6 (1 clock-only, passes after 00:00 UTC) |
| A07 asset bridge / fixed assets | 212 | 2 |
| GL (A08) | all | 0 |
| AP | 257 | 1 -> 0 (a hard-coded "future" release date of 2026-11-30 had expired; now today + 60) |
| Requisition + vendor portal | 409 | 0 |
| Demand plan | 151 | 0 |
| Imports | 242 | 0 |
| P03 (A06 screens) | 916 | 0 |
| Inventory + WMS | 591 | 0 |

R03 rerun on a fix_real copy with admin removed (as on live): passes; M16 controls 86/86.

12 failures remain after 00:00 UTC, all outside A06 and none touched by the A06 commits
(23f9cd6c..b273bfdb changes no file outside e_supply_chain, cd_ap_ext, cd_p03_portal):
- A02 workshop: a DOFA approver who is not workshop staff cannot approve an extra part from the
  inbox (`action_dofa_approve` reads the part line without rights: AccessError). Likely a defect.
- Tests behind newer rules: M22 certification gate now fail-closed (3), warranty-claim role (1),
  trade-in needs an operating unit (2).
- Calendar-dependent tests: subscription proration assumes a 30-day month (2; the code prorates by
  the real month, 16/31), M49 lease months (1), M05 MSP month deferral (1).
Owner decision 1 Dec: handed to a separate session (the A02 audit session has 145 uncommitted
files in these modules).

Follow-up 1 Dec (owner: fix the 12 here). A02 was audited separately
(`A02_INDEPENDENT_AUDIT_REPORT_2026-12-01.md`: 78 findings, 53 fixed). Rerun of the 12 on a clean DB
at shared f39e5a2d: proration x2 and MSP f8 now pass. `test_a07_p1_handoffs` fixed here (c2b07add4:
the bridge clerk holds the Warranty Claims Clerk role the submit now checks; file 19/19). The other 8
are owned elsewhere, to avoid merge conflicts:
- **Release wave `fix/erprdy-int3`, not pushed yet:** M17 trade-in x2 and M49 lease months.
- **A02/A04 lead on `fix/a02-preexisting`:** workshop extra-part inbox approval x2 (to be fixed under
  owner decision 4: every approval goes through the inbox), L2 certification x2, service-order
  dispatcher M22.
The next live deploy merges the wave, fix/a06-erp-audit and the A02 lead branches together
(release lead); this session does not deploy.

Re-verified 1 Dec, evening, at shared 45f705faa (the A02 lead's `fix/a02-preexisting` landed). Clean DB
`fix_test_a06v3` from `fix_test_erprdy_intfix`, `-u all` rc 0 with 0 errors:

| Chunk | Tests | Failed |
|---|---|---|
| A06 inv / imp / dp / req | 594 / 242 / 151 / 409 | 0 |
| A06 ap / gl / p03 | 257 / 354 / 916 | 0 |
| A02 (service order, workshop, field service) | 815 | 1 |
| A02b (front desk, MSP, warranty, device registry, consignment, data case, subscription) | 1,332 | 2 |
| A07 (asset bridge, fixed asset) | 212 | 1 |

- 9 of the 12 cross-area tests now pass: the 5 the A02 lead fixed, plus proration x2, MSP f8 and the
  A07 hand-off.
- Still failing, owned by the release wave `fix/erprdy-int3` (not pushed): M17 trade-in x2 ("a
  trade-in is taken in at an operating unit") and M49 m49_61.
- `test_a02aud1_m01::test_n12` fails because of the test template, not the code. The template already
  records cd_service_order at 19.0.2.4.2 with a `standard` SO sequence, so the gap-free migration for
  19.0.2.4.2 never runs on its clones. fix_real (no_gap, next 941) and fix_dev (no_gap, next 1026) are
  correct. Reported to the release lead.
- Operations: at about 22:36 local the Docker VM restarted again. compose-postgres-1 restarted by itself
  (`unless-stopped`), but its data-directory fsync over all the test databases took about 9 min. Back
  at 22:46; the supervisors and 8069/8090 were unaffected (200). The import chunk was rerun after that.

Final cross-check 2 Dec, at shared 162b34a7e (release wave `fix/erprdy-int3` landed and deployed by the
release lead; live-release is at 162b34a7e, and fix_real/fix_dev module versions match the tree).
Independent clean DB `fix_test_a06v4`, `-u all` rc 0 with 0 errors:

| Chunk | Tests | Failed |
|---|---|---|
| A06 inv / imp / dp / req | 608 / 248 / 171 / 444 | 0 |
| A06 ap / gl / p03 | 275 / 373 / 917 | 0 |
| A02 | 876 | 1 (N12, test template only, see above) |
| A02b | 1,406 | 0 |
| A07 | 221 | 0 |

All 12 cross-area tests from 30 Nov now pass (13 test IDs, checked one by one), including M17 trade-in
x2 and M49 m49_61. A06 still passes after the wave made access role-based (decision 2). The only failure is
`test_a02aud1_m01::test_n12`; fix_real and fix_dev have the gap-free sequence, and the failure comes from
the `fix_test_erprdy_intfix` template.

N12 shown to be a template artifact (2 Dec). Root cause: 98e86d927 (readiness wave, 30 Nov) moved
cd_service_order from 19.0.2.4.1 to 19.0.2.4.2, and the template `fix_test_erprdy_intfix` was built from it
that day (14:23 UTC). 166c9a265 (A02 audit, 1 Dec) then put the gap-free migration in folder 19.0.2.4.2,
which a database already at 2.4.2 skips.
Proof, on a private clone of the template:
- I set cd_service_order back to 19.0.2.4.1.
- `-u all` ran with rc 0 and 0 errors, and logged "SO sequence is gap-free from 602". The sequence is now
  no_gap at 19.0.2.4.6.
- `test_a02aud1_m01.py` passed 8/8, N12 included.
fix_real and fix_dev are no_gap. Hardening (repeat the idempotent check in a later migration folder, or
rebuild the template) is passed to the A02 owner and the release lead; it is not A06 code.

N12 hardened (owner decision, 3 Dec), e7963874d: `cd_service_order/migrations/0.0.0/post-migrate.py`. Odoo
runs it on any version increase; it applies the same idempotent gap-free switch and keeps the next number.
There is no manifest bump, so it cannot collide with another branch's version (round 3 on fix/erprdy-int3
moves the module to 2.4.7). New tests: `test_a06_n12_gap_free_guard.py` (3). Proof: an untouched template
clone (standard at 2.4.2) upgraded with rc 0, the guard logged "gap-free from 602", and cd_service_order
passed 425/0 with N12 included. Live (already no_gap) gets it as a no-op with the release lead's next
deploy.

A02 report reviewed, M11 item closed (3 Dec), 327932b9c. The A02 independent audit covers all seven
modules with four auditors: 78 findings, 57 fixed, 6 partly fixed, 12 owner-only, 0 open, deployed on
2 Dec. The owner accepted the owner-data list. Its only unaddressed code note was the M11 below-floor pass
(AUD1, static). Probed with tests:
- The suspected bypass does not exist: an unapproved line is refused even when saved together with an
  approved one.
- A real false refusal did exist: two approved lines at the same item and price saved in one write
  shared one pass, so the second line was refused. The test was red on the old code.
- Fix: passes are counted (`cd_rate_card/models/fix_price_service.py`). cd_rate_card 150/0;
  cd_service_order, cd_quotation and cd_storefront 760/0. It goes live with round 3 (release lead).

Live, 3 Dec 12:45 local. The release lead deployed round 3: live-release at 4a7d87a22, which contains the N12
guard e7963874d and the M11 pass fix 327932b9c. Verified read-only:
- 8069 and 8090 restarted at 12:45 from live-release, with no registry failure, and `/web/login` returns
  200 on both.
- On fix_real and fix_dev, the versions of cd_service_order 19.0.2.4.7, cd_rate_card, cd_requisition,
  cd_inventory, cd_import_order, cd_demand_plan, cd_vendor_portal, cd_device_registry and
  cd_fixed_asset_ext match the code. 0 module operations are pending.
- The SO sequence is no_gap on both databases (next 941 and 1026), unchanged by the guard as expected.

Full run at the live code, 3 Dec. Clean DB `fix_test_a06v5`, cloned from `fix_test_erprdy_int12` and
upgraded to 4a7d87a22 (`-u all` rc 0, 0 errors). Every A02, A07 and A06 test group passes: 5,582 tests,
0 failures.

| Group | Tests | Failed |
|---|---|---|
| A02: service order, workshop, field service | 880 | 0 |
| A02: front desk, MSP, warranty, device registry, consignment, data case, subscription | 1,430 | 0 |
| A07: asset bridge, fixed assets | 226 | 0 |
| A06: inventory/WMS, import, demand plan, requisition/vendor | 608 / 250 / 171 / 448 | 0 |
| A06: AP, GL, workspace screens | 279 / 373 / 917 | 0 |

This includes the round-3 role changes (plain users no longer read requisitions, devices and MSP).
