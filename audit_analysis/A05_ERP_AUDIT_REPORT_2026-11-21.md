# A05 Circular Economy — ERP audit and remediation (20–21 Nov 2026)

Scope: M13 Rental & EaaS, M14 Trade-In / Refurbishment / Resale, M18 E-Waste & Circular Economy, and their
links to M19 GL, M20 AR (billing engine), M49 fixed assets, M50 treasury, M51 VAT/TDS, M06 data wipe, M15
stock, M12 marketplace, M38 storefront, M27 notifications, M63 approvals.
Branch `fix/a05-erp-audit` (worktree `1000 fix/a05erp-wt`), rebased on the shared branch at 718327a9.

## How it was checked
- Five read-only audits against the M13/M14/M18 specs (FR/BRU/AUT/KPI ids): one per module, one on all A05
  money and accounting, one cross-cutting (screens, reports, documents, approvals, events, security).
  ~150 findings, 18 P0. Every finding was re-verified in code by the stream that fixed it.
- Executable evidence on a **copy of fix_real** (real 376-account chart, 58 OUs / 73 branches): money probes
  by the auditors, then an end-to-end walk of all three flows after the fixes (below).
- Screens: 60 lists / 464 columns, 69 forms / 985 fields, 133 buttons, 13 save actions, the whitelists —
  0 dropped columns, 0 dead buttons, 0 guarded fields on a form.
- Seven builder streams, each fix with an ORM test and a mutation check (defect re-introduced → test red):
  M13 36/36, M14 24/24, M18 32/32, treasury/M49/M20 19/19, reports/documents 26/26, wiring 10/12 (the two
  survivors are redundant branch inferences), e2e fixes 4/4.

## What was wrong — headline defects (all fixed)
1. **Trade-in money never reached the books (P0).** The payout posted only Dr 100102 Bank Suspense / Cr bank;
   no stock, no seller payable, the withheld TDS on no liability, refurbished resale with no cost of sale.
   Now (owner D3) the seller is paid at purchase: Dr 100513 refurbished stock / Cr 200101 seller payable /
   Cr 200905 TDS through M19, the TDS recorded on that move, treasury clearing the payable; a valued
   refurbished ledger absorbs M15 parts and M31 labour and posts Dr 600001 / Cr stock at sale, NRV
   markdowns, write-offs (500905), harvest relief; warranty provision by grade (D7/D11).
2. **No rental deposit could post on fix_real (P0)** — accounts 212000/450000 do not exist, so every rental
   was stuck open. Accounts are now owner parameters that fail closed (D1).
3. **Rental revenue leaked (P0):** the counter typed the tariff (BDT 1/day accepted), the ladder was not the
   cheapest, extensions and late fees were never billed, a rental closed with no invoice, a cancelled
   rental kept its invoice. Now: SKU tariff, cheapest ladder persisted, cumulative billing with supplementary
   invoices, close refused while anything is unbilled, credit note on cancel, revenue deferred over the
   service period (M20), early return / minimum hire, late and cancellation fees with 15% VAT (D2).
4. **Controls open to anyone (P0):** exposure limits and overrides, waiver plans, graded-stock cost and price,
   a returned refurbished unit restocked unwiped. Now Finance-only limits, routed tiered approvals, guarded
   stock born only at Resale Ready, a return held for a new wipe/QA/grade.
5. **E-waste payouts unpinned and never expensed (P0);** recovery income on Service Sales with VAT forced to 0;
   all M18 money on the company's first OU. Now pinned payment requests on the settlement's OU debiting the
   e-waste cost account, recovery income on 400109 with M51 VAT, one income settlement per batch.
6. **Branch dimension:** refunds, e-waste money and treasury confirmations fell back to the company's first
   OU. Now every A05 posting and treasury confirmation carries the transaction's branch and its OU.
7. Retirement of rental units: always approved (joint CSH + CFO), M06 wipe gate, resale/recycle route into
   M14/M18 (event `rental.asset_retired`) and an M49 disposal of the matching kind (transfer to resale stock
   at book value / recycle); a unit never on the register crosses at nil (D13).
8. M18: hazmat inside the certificate scope and only at a point with a ceiling for its class, a
   certificate-due clock that suspends late recyclers, one GRI 306-4 diversion definition, a kg mass-balance
   DoE return with EPR achievement, outbound weighing before the manifest, cumulative Basel PIC, SoD.
9. Reports/KPIs: every pack honours the period in Dhaka days, the M29 gate on `/p03/circular/kpis`, OU fence;
   wrong measures fixed (M14 margin, stock value/ageing, M13 utilisation, category P&L from invoices, M18
   diversion); new spec KPIs and zero-target control packs.
10. Documents: nine printable A05 documents (rental agreement, condition report, deposit receipt, trade-in
    purchase voucher with seller declaration, refurb job card, resale warranty card with buyer disclosure,
    Form-1 manifest with hazmat declaration, disposal certificate, DoE return). M27 SMS/e-mail for
    return-due, overdue (1/3/7 days), offer issued, payout.

## Owner decisions (all applied)
D1 accounts (400108 rental, NEW 200020 deposit liability, 400111 recovery, NEW 100513 refurbished stock,
200101, 200905, 600001, 500905, 200005/500229, 400109 scrap, NEW 500911 e-waste cost; 500910 was taken by A07 impairment) · D2 15% VAT via M51
(damage outside VAT) · D3 payout at purchase · D4 manual NEIR result with evidence · D5 defects + core gaps ·
D6 listing price 4-eyes · D7 warranty provision A 2 / B 3 / C 5 % · D8 deposit = max(SKU floor, book value ×
10/20/35 %) · D9 Rental Finance + Rental CFO = the 3 Finance Managers (CSH and Fleet Manager to be named) ·
D10 NEW 600008 refurbishment absorption, resale revenue 400101 · D11 grade D 7 % · D12 damage treatment as a
DRAFT for adviser + CFO sign-off · D13 off-register retired units at nil · D14 storefront refurbished
revenue stays on the storefront account (follow-up) · D15 one cash journal on 100108 · D16 treasury
authorisers left to the owner.
Deploy data: `1000_fix_codebase/tooling/scripts/deploy_a05_erp_data.py` (idempotent; dry run with
A05_DRY_RUN=1).

## End-to-end walk on a fix_real copy (21 Nov, 176 steps OK)
Real branches BR-0002 Motijheel and BR-0003 Elephant Road, non-admin role users, rolled back.
- Rental: cash deposit Dr 100108 / Cr 200020 on Motijheel; invoice Cr 400108 + VAT with deferral/release on
  200401; late fee 3,000 + 450 VAT supplementary invoice; deposit taker refused to close; damage deduction
  Dr 200020 / Cr 400111; refund by cash voucher Dr 200020 / Cr 100108 on the booking branch.
- Trade-in: NEIR clear by a second officer; payout Dr 100513 20,000 / Cr 200101 18,500 / Cr 200905 1,500 with
  the TDS line on that move; M06 wipe on the trade-in's own request; listing price approved by a second
  pricing manager; counter sale Cr 400101 30,000 + 4,500 VAT, COGS Dr 600001 / Cr 100513 20,000, provision
  Dr 500229 / Cr 200005 900 (grade B 3 %).
- E-waste: full physical chain to an issued certificate; recycler fee as a pinned request debiting 500911 on
  the batch OU; recovery income Cr 400109 320 + 48 VAT; GRI 306-4 100 %; DoE mass balance closes.
- The walk found four defects, fixed and tested: the damage treatment deployed active (now a proposal and
  invoicing needs sign-off), a paid refund left "queued" (consumer of `payment.executed`), an undated damage
  missing from reports (Dhaka-day default), an MFS payout without a pinned wallet. A fifth (a returned unit
  could never be re-wiped) was found by its test and fixed.

## Open items (business data / follow-up)
- D9 round 3 (owner, 30 Nov): the 3 Finance Managers also hold the Corporate Services Head and Rental Fleet
  Manager roles (a retirement still needs a CSH and a CFO who are two different people, not the requester).
- Treasury authorisers (D16): every payout's release needs a DOFA tier-2 approver; on fix_real only admin.
- The damage-compensation VAT treatment A05-DAMAGE-COMP awaits the tax adviser and the CFO in M51 (D12);
  damage/loss invoices are refused until then. The tax adviser should also confirm the scrap VAT rate.
- Follow-ups not built in this pass (D5/D14): full EaaS / long-term billing, sub-rental, M03 consignments for
  rentals, M10 incentives, M24/M42 feeds, per-line revenue accounts in M20 (storefront refurbished revenue),
  a card-refund list in M50, M53 lease classification beyond the activation gate.
- Seeded business figures to confirm (in parameters): margin floor 15 %, battery minimums, warranty 6 months,
  KYC cap 100,000, hold 7 days, return window 7 days, late-fee multiplier, retirement triggers, markdown
  ladder 90/10 %, 180/20 %.

## Regression
Full run at the first rebase (10,311 tests): the A05 failures were fixed; the remaining failures were in other
areas and were reported to their sessions (M05 MSP report route, M03 duplicate form field, M08 SLA period
format, journey 07 / M12-M53 marketplace source checks; A02 COD tests need cd_front_desk_finance installed).
Final regression (30 Nov 2026) at 85cd71b6, rebased on the shared tip 7bf8f388, on a fresh copy of the
83-module template fix_test_aud1129 upgraded with `-u all`:
- domain shard (the 11 A05-touched modules): 2,801 tests, 33 failures;
- portal shard (P03 A05/M13/M14/M18/M49/M50/A08 and estate standards + journeys 08/09): 1,786 tests,
  11 failures.

One failure was A05's: merging A06's ledger hook with A05's cost-field restriction (M14-30) made
`fix.graded.stock.write()` read `inventory_valuation` as the acting user, so an Inventory Controller without
the Stock Cost Viewer group could not reserve, release or sell a graded unit. Fixed in 531f4815; the test and
45 graded-stock/ledger/trade-in tests pass.

All 44 other failing tests were re-run at the base 7bf8f388 (no A05) against the same databases and failed
there too (33/33 and 11/11), so none comes from A05: transfer/write-off auto-approval under the template's
thresholds (A06 tests), marketplace seller API payloads (A04), M41 wave building (A06), and P03 page
standards for M22/M24/M25/M26/M49 take-on/M57/M63.

## Deployment (30 Nov 2026, owner-approved "after green tests")
- Backups: `1000 fix\backups\fix_real_pre_a05_20261130_0151.dump`, `fix_dev_pre_a05_20261130_0151.dump`
  (valid: 2,134 / 2,135 table-data entries).
- Landed fast-forward on `fix/a03-live-data-and-pending-work` (7bf8f388 -> 946c8744) and pushed; the rebased
  feature branch is `fix/a05-erp-audit-rebased` (the old remote `fix/a05-erp-audit` is pre-rebase).
- `-u` from the live-release worktree on fix_real and fix_dev: the 12 A05 modules, then (owner decision)
  cd_catalogue, whose 22 Nov A04 change had never been upgraded (its numbering model had no table).
- Deploy data (`tooling/scripts/deploy_a05_erp_data.py`, dry run first, re-run idempotent). Found at deploy:
  D1's proposed 500910 is fix_real's Impairment Loss on Fixed Assets (A07), so the e-waste recycling cost is
  the NEW 500911; the script now stops if a NEW account's code belongs to another account. fix_dev's test
  chart got the D1 accounts with fix_real's codes, names and types.
- Restart 02:57 local: both servers "Modules loaded.", no errors, `/web/login` 200.
- Live probe as admin over HTTP: every A05 list surface, report and KPI set (M13 19+13, M14 14+10,
  M18 23+7, 3 KPI sets) - 89/89 on fix_real and 89/89 on fix_dev; the 9 A05 documents are registered on both.
  Neither DB holds A05 business records yet, so no live PDF was printed (rendering is covered by the tests
  and the 176-step walk on a fix_real copy).
- Post-deploy business walk on a copy of the deployed fix_real (`fix_real_a05v`, dropped after): 180/180 steps
  OK as non-admin users: rental, trade-in, e-waste and the reports. Postings: the trade-in purchase is Dr 100513
  20,000 / Cr 200101 18,500 / Cr 200905 1,500 with OU and branch; the e-waste recycler fee is debited to 500911;
  treasury is refused when it tries to swap the wallet the approver pinned.
- 03:06 UTC: the readiness-audit session moved 8069/8090 back onto live-release under the live-supervisor
  scripts (owner-approved); its scan shows 0 missing tables and 0 missing columns on both databases.
- 43 non-A05 failures went to the readiness-audit session with evidence (above).
