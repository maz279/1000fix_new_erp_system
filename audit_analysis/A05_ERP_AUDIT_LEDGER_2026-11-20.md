# A05 ERP audit ledger (20 Nov 2026) — auditor findings as raised

Status of each finding: see A05_ERP_AUDIT_REPORT_2026-11-21.md and the commit messages on fix/a05-erp-audit. Owner decisions:

## A05 owner decisions (user, 20 Nov 2026, via question dialog)

D1 GL account map (fix_real; create the 3 NEW accounts on fix_real AND fix_dev at deploy, via data/param, not code-hardcoded):
- Rental income: 400108 Rental Service Income (also late fees — they are rental consideration)
- Rental security deposit liability: NEW "Customer Security Deposit - Rental" (liability_current; proposed code 200020 — check free on both DBs)
- Rental damage / loss recovery income (deposit deduction, forfeit, excess damage, loss): 400111 Loss Adjustment Income
- Trade-in device stock: NEW "Stock of Inventory - Refurbished" (asset_current; proposed 100513)
- Trade-in seller payable / purchase clearing: 200101 Account Payable
- TDS withheld: 200905 Tax Payable
- Refurbished COGS: 600001 Cost of Goods Sold-Direct Sales
- Write-off (trade-in unit, harvest residue): 500905 Write Off Inventory
- Resale warranty provision: Cr 200005 Provision For Warranty cost / Dr 500229 Warranty Cost Expense
- E-waste recovered-material (scrap) income: 400109 Other Income
- E-waste incentives + recycler fees: NEW expense "E-waste Collection & Recycling Cost" (expense; proposed 500910 — check free)
Mechanism: config params (ir.config_parameter account codes) that FAIL CLOSED if unset/unknown; deploy data sets them.

D2 VAT: late fees, cancellation fees, scrap sales through M51 VAT engine at standard 15%; refurbished resale standard VAT on full price (no margin scheme); only genuine damage compensation outside VAT. Tax adviser to confirm scrap rate (note in report).

D3 Trade-in seller payout AT PURCHASE (spec §8.1): once offer accepted + device received + intake verified + provenance cleared. Device booked into stock at cost at that point (Dr Refurbished stock / Cr seller payable 200101 net / Cr 200905 TDS; treasury clears 200101). Wipe gate still blocks resale/harvest/recycle, not payout.

D4 NEIR: provenance officer (not the creator) records manual NEIR result (clear / blocked / not_found) with evidence (attachment or reference). Gate passes on 'clear' only. allow_neir_unchecked stays 0.

D5 Scope: fix every defect + core gaps (cumulative rental billing, early return/min hire, deposit by value & risk, offer expiry, NRV/markdown, M13->M14/M18 retirement route, certificate-due clock, hazmat cert scope, printable documents: rental agreement, condition report, deposit receipt, trade-in purchase voucher, resale warranty card, e-waste manifest, disposal certificate; reports honour period). M53 >=12-month flag and M39 recurring basis as gates/hooks. DEFERRED to later pass: full EaaS, sub-rental/cross-hire, M03 consignments, M10 incentives, M24/M42 feeds.

D6 Resale price: suggested price stays as a starting point; listing price must be approved by a pricing manager who did not enter it (4-eyes); never below landed cost unless an approved markdown; becomes M11 rate-card line per model x grade when one exists.

D7 Resale warranty provision: % of ex-VAT sale price by grade A 2% / B 3% / C 5% / parts-only none; parameters; released at warranty expiry.

D8 Rental deposit = max(SKU floor, unit book value x tier rate): low 10%, standard 20%, high 35% (parameters); manual reduction needs Finance Manager approval + reason (BRU-RNT-07).

## Round 2 (user, 21 Nov 2026)
D9 Rental roles: group_rental_finance + group_rental_cfo -> the 3 Finance Manager holders on fix_real (ashish.kumar@1000fix.com, mainul.hasan@1000fix.com, tanjin.rabby@1000fix.com; NOT admin). group_rental_csh + group_rental_fleet_manager stay EMPTY until the owner names them (retirements wait).
D10 Refurb accounts: (a) NEW contra-cost account "Refurbishment Cost Absorbed" (expense_direct_cost; proposed code 600008 — check free) = cd_tradein.account_code.refurb_absorption; (b) refurbished resale revenue 400101 Direct Sales Income.
D11 Grade D warranty provision 7% (cd_tradein.warranty_provision_pct.d = 7).
D12 Damage/loss compensation VAT: create a DRAFT fix.vat.treatment "Damage / loss compensation - outside VAT scope" (exempt) for CFO + tax adviser sign-off in M51; damage invoices wait for sign-off. Do NOT sign it.

## M13 Rental — auditor findings (29: P0 3, P1 11, P2 12, P3 3)
Probes (fix_real_a05, rolled back, user 2 non-superuser): probe1.py..probe3.py in this folder.
Paths: RA = addons/domain/d_circular/cd_rental_asset/models/, P03 = addons/platform/cd_p03_portal/

3 Nov status: M13-1 GL double post FIXED (idempotent fix_rental_fleet.py:744-746, savepoint :763, orphan adoption :715-734); M13-2 clerk can't reach GL FIXED (su=True :749,:831); M13-3 refund from editable field FIXED (deposit_collected frozen fix_rental_asset.py:104-106,473; refund=_ledger_balance :775-782); M13-4 late fee twice -> now ZERO times (see M13-03/09); M13-5 overbooking FIXED for unit bookings (:546-631; pool/device concurrency open M13-20); M13-6/7/8 FIXED; M13-9/10 FIXED (but M13-15/16); M13-11 wipe gate FIXED at turnaround, not at retirement (M13-14).

## P0
M13-01 [P0] Counter types the tariff. BRU-RNT-08(H), FR-RNT-013, BRU-RNT-09. writable.py:495,503,512 daily/monthly/weekly rate writable; fix_rental_asset.py:190-192 plain fields, onchange copies SKU (:416-423), no constraint. Probe: daily_rate 1.0 vs sku 1000 -> rental_charge 6.0; 6.3 6.00+0.90 VAT; late fee from typed rate (:976). Fix: rates computed from SKU/M11 rate card, out of writable.py; negotiated rate = M11-approved discount; persist applied rate.
M13-02 [P0] Extension re-prices but never billed; wipes overdue late fee. FR-RNT-016/033/037, BRU-RNT-12. fix_rental_capture.py:454-504 (late fee reset :474-481); fix_rental_asset.py:1384-1387 refuses 2nd invoice; fix_billing_engine.py:152 UNIQUE(source_model,source_id). Probe: charge 5000->20000, 6.3 taxable 5000. Fix: each extension its own charge/invoice keyed on the extension record; retroactive extension keeps accrued late fee unless BRU-RNT-12 suppression approval.
M13-03 [P0] Late fee never billed once 6.3 exists (default mode 'invoice', rental_policy.py:63-65). fix_rental_asset.py:1055 deducts only in deposit mode; :1380-1390 adds to 6.3 only if issued after return; :1384-1387 refuses 2nd invoice. Probe: 6.3 while active, returned 5 days late late_fee 7.5, 2nd invoice refused, closed, fee billed nowhere. Reports still show it (m13.py:333,395). Fix: separate late-fee charge/6.3 at return; block close while computed late fee unbilled.

## P1
M13-04 Rental closes with rental charge never invoiced. _gate_closed fix_rental_asset.py:737-760 (+fix_rental_capture.py:2010-2016) never checks mushak_6_3_id. Fix: auto 6.3 at delivery/activation or block close until invoiced; exception report.
M13-05 Real chart: every deposit posting refused. rental_gl.py:25-30 defaults 212000/450000 — neither exists in fix_real; no cd_rental_asset.account_code.* params. Close/cancel blocked (fix_rental_asset.py:753-770). Chart: 400108 Rental Service Income, 400109 Other Income exist; no customer security-deposit liability account (only advances 200014, 200016, 2001815). OWNER + DEFECT: Finance picks accounts; deployment data; readiness check.
M13-06 Branch/OU editable after deposit posts. _SET_AT_BOOKING fix_rental_asset.py:104-106 omits branch_id/operating_unit_id; writable.py:492,504; dims re-read each posting rental_gl.py:104-121. Probe: after collect at branch 107, changed branch+OU accepted, refund carried new OU. Fix: freeze once out of draft / pin dims on first ledger row.
M13-07 Refund instruction uses company FIRST OU. fix_rental_fleet.py:855-860 vs rental_gl.py:115-120 branch OU. Probe: collect at Motijheel OU, refund at Main Operating Unit. Fix: posting_dims; M50 posting (fix_cash_position.py:1239-1251) must carry instruction dims.
M13-08 Rental income -> 400100 Service Sales Income not 400108. 6.3 sets no revenue_account_id (fix_rental_asset.py:1455-1474) -> _revenue_account fallback (fix_billing_engine.py:439-446). Excess-damage invoice (:1121-1163) also 400100 while deposit-covered damage goes to recovery income. Fix: rental_revenue account param; excess/loss to recovery income account.
M13-09 Deposit-mode late fee: no VAT, labelled damage. fix_rental_asset.py:1055-1067, :1121-1152 VAT hard 0; cancellation-fee forfeit :1109-1112 same. Probe: late fee 15000; 5000 from deposit; 10000 invoiced VAT 0 "damage compensation, outside VAT". Fix: late/cancel fees through M51 tax determination; outside-VAT wording only for real damage. OWNER Q-03 confirm.
M13-10 Cancelled rental keeps its 6.3. action_cancel fix_rental_asset.py:1085-1119 ignores mushak_6_3_id; 6.3 raisable from reserved. Probe: draft 6.3 4600 left. Fix: cancel draft / Mushak 6.7 credit note for issued.
M13-11 Rate ladder not cheapest; SKU without daily rate rents for 0. FR-RNT-035, BRU-RNT-09, AC-05. fix_rental_asset.py:425-442 duplicated fix_rental_capture.py:1812-1823. Probe (1000/5000/20000): 6d 6000 (should 5000), 13d 11000 (10000), 29d 21000 (20000); weekly/monthly-only 5 days -> 0. Fix: min over combinations, persist ladder, refuse unpriceable tariff.
M13-12 Exposure limits/overrides uncontrolled. All M13 models base.group_user rwc (security/ir.model.access.csv); limit/risk tier writable (writable.py:429-442); override decision (fix_rental_capture.py:288-317) only checks decider != requester. Fix: limits Finance-only; overrides via M63 approval tiered on excess; hide limit/tier from counter.
M13-13 Loss write-off valuation typed, not covered by approval. valuation writable (writable.py:460-470; fix_rental_capture.py:913-919,993-994); approval = asset write-off on book value (:1050-1065, fix_rental_fleet.py:82-88); forfeit/invoice from valuation (:1089-1119). Valuation 1 BDT refunds deposit, invoices nothing. Fix: freeze+pin valuation in approval; below book needs loss-waiver approval.
M13-14 Retirement: no wipe gate, no M14/M18 route, always M49 write-off. BRU-RNT-03, FR-RNT-039 (P0), FR-RNT-040, AUT-RNT-16. fix_rental_fleet.py:361-395 no cert check; turnaround retire :1238-1247 bypasses _release_denial; fix_fixed_asset.py:543-557 always write_off disposal; nothing hands to M14; M18 has only a label (fix_m18_capture.py:314). Fix: wipe gate at retirement; required route resale/recycle creating M14/M18 record; M49 sale/transfer.

## P2
M13-15 Fleet book value stored once, never ages (fix_rental_fleet.py:222-240 stored compute on cost fields only). Feeds retirement tier, loss valuation, exposure, analytics. Fix: non-stored / daily recompute / read M49 book value.
M13-16 Zero-cost units retire with no approval (threshold (0.0,'tier_0') fix_rental_fleet.py:66-71; tier_0 passes fix_dofa.py:208-209); purchase_cost not required; BRU-RNT-15 joint CSH+CFO is single approval.
M13-17 Revenue recognised at 6.3 issue, not over period (fix_billing_engine.py:433-437 defers only subscription/contract); lease_income_per_day unused; no M53 flag >=12 months (BRU-RNT-18).
M13-18 Early return / min hire not implemented (action_return fix_rental_asset.py:980-1011 keeps full charge; min_hire_days never read; FR-RNT-017).
M13-19 Deposit ignores unit value and risk tier (fix_rental_asset.py:703-714 floor from SKU/kit only; SKU deposit basis 'share of asset value' gives 0; risk_tier unused). FR-RNT-014, BRU-RNT-07; levels OWNER Q-05.
M13-20 No hold expiry (AUT-RNT-02); grade-D unit dispatchable (BRU-RNT-14); _assert_available no row lock -> concurrent confirm of last pool unit/device both succeed.
M13-21 Damage cost free-typed (not priced from parts+labour, FR-RNT-024); total_repair_cost manual.
M13-22 Long rentals/EaaS/framework call-offs/sub-rental not built (FR-RNT-011/012/019/034).
M13-23 Reports: rental P&L subtracts assessed damage cost, counts reserved/unbilled, not from GL; utilisation capacity includes retired/lost; no financial utilisation; fleet-health thresholds invented (Q-08). m13.py:213-374,548-617.
M13-24 No printable documents: rental agreement, condition report, deposit receipt, dispute pack (AC-16).
M13-25 Fleet condition_grade and operating_unit_id writable on fleet asset (writable.py:358,365), bypassing redeployment receipt / turnaround re-grade.
M13-26 Overdue handling is one note + to-do (fix_rental_asset.py:1168-1201); no customer reminders 1/3/7 days; no rental.overdue event.

## P3
M13-27 m13.py:159 _today() UTC not Dhaka; '1.5x' hard-coded in report note; deposit reconciliation ignores date range; Deposits Held KPI subtracts queued refunds the GL still holds.
M13-28 Unused approval-matrix domains rental_damage_waiver, rental_asset_retirement (fix_rental_approval.py:115-126); models route on rental_loss_waiver / rental_asset_writeoff.
M13-29 ifrs16_classification writable by counter (writable.py:500); spec §3.2 gives it to M53.

## Also noted
- Refund instruction always uses company's first bank journal (AB Bank Elephant Road) even for cash/bKash deposits; no customer refund account captured (fix_rental_fleet.py:839-849).
- _hand_off_excess links every un-invoiced damage line to the excess invoice incl. deposit-covered lines (fix_rental_asset.py:1156-1158).
- Rental events registered in contracts/events but no M20/M49/M60 consumer.

## Checked correct
Deposit always liability (collect Dr tender 100108/100105/100111 Cr deposits held; deduction/forfeit Dr deposits held Cr recovery income; refunds only via M50 on bank confirmation; branch/OU dims on both lines). Deposit ledger append-only. Settlement from posted ledger. State machine gates on every write path. Agreement OTP e-sign, terms frozen. Damage charge approval routed with SoD and re-approval. Turnaround release M06 cert bound to serial (Dhaka day). Photos hashed and sealed. Availability constraint. KPI company fence. SoD on swap/redeploy/waiver/extension. P03 fields all exist; no guarded field in writable.py. 6.3 VAT from M51 15%.

## M14 Trade-in — auditor findings (34: P0 5, P1 14, P2 11, P3 4)
Probes (fix_real_a05, rolled back): probe1.py/.out, probe2.py/.out in this folder.
Paths: TI = addons/domain/d_circular/cd_tradein/models/, P03 = addons/platform/cd_p03_portal/

## P0
M14-01 Payout posts only Dr 100102 Bank Suspense / Cr Bank; nothing clears it. FR-TRF-007/015, AC-10. TI/fix_tradein.py:1709-1729 calls _fix_request_payment with no debit_account_id; bank confirmation posts Dr outgoing clearing / Cr bank (g_finance/cd_cash_position/models/fix_cash_position.py:1236-1252); live param cd_cash_position.account_code.outgoing_clearing=100102; trade-in not a self-posting source (fix_cash_position.py:56); AP consumer clears only AP/expense/advance (cd_ap_ext/models/fix_ap_payment_events.py:37-50); nothing consumes tradein.paid. Fix: at payout post Dr trade-in stock (or purchases) full graded value / Cr seller payable net / Cr 200905 TDS; pass payable as debit_account_id so treasury clears it. Accounts OWNER.
M14-02 Refurbished stock never reaches GL. e_supply_chain/cd_inventory/models/fix_graded_stock.py no JE/valuation; action_sell (197-215) only state; b_customer_engagement/cd_storefront_finance/models/fix_storefront_books.py:950-953 refurbished lines stock_state='not_required'. Revenue with no COGS, no inventory asset. Fix: valued ledger — capitalise unit, absorb refurb, Dr COGS / Cr inventory at sale.
M14-03 TDS register line has no GL liability. TI/fix_tradein.py:1608-1629 sudo().create bypasses register guard (g_finance/cd_tax_engine_bd/models/fix_tax_compliance.py:334-341) and _fix_record_deductions(vals, move) (363-373) which requires posted entry; deposit posts Dr liability (1085-1099). Probe: line 299 withheld 2250 move_id=False. 200905 goes debit at deposit. Fix: post acquisition entry crediting 200905, record via _fix_record_deductions.
M14-04 Any user creates/reprices a refurbished stock unit; storefront sells it. cd_inventory/security/ir.model.access.csv:30 all users create/write; fix_graded_stock.py:141-145 guards only state; P03/controllers/a04/writable.py:523-537 writes cost/price/tradein_id; cd_storefront/models/fix_storefront.py:203-210 checks only state==in_stock. Probe: plain user golam.mohiuddin created STK/GRD/00002 in_stock tradein_id=999999, price 1.0, cost 0. Fix: create only via action_resale_ready; guard tradein_id+cost; price only via M11 pricing action; remove from a04 writable.py; re-check wipe gate + NEIR at sale.
M14-05 Storefront return restocks with no wipe/QA. cd_storefront/models/fix_storefront_refund.py:398-404 writes in_stock under sudo; M14 return + first warranty untouched. Fix: hold returned unit; raise M14 return; require new verified wipe cert + QA + grade before restock; close first warranty.

## P1
M14-06 Warranty end-date crash 29-31st: TI/fix_tradein_ops.py:1210-1218 start_date.replace(month=..). Fix relativedelta.
M14-07 Second sale gets no warranty: TI/fix_tradein.py:1866-1868 idempotency keyed on stock unit name. Fix: key per sale; close prior warranty on return.
M14-08 No warranty provision at sale (BRU-TRF-17 H, AC-15). TI/fix_tradein.py:1840-1902 records only; term one param (6 months) not by grade. Fix: Dr warranty expense / Cr provision by grade; chart has 200005 and 500229; OWNER Q-03.
M14-09 QA-failed unit stuck forever. _refurb_denial needs passed QA to grade (TI/fix_tradein.py:922-938); payout only graded/resale-ready (1377); harvest needs graded/closed + grade E (fix_tradein_ops.py:1049-1058) + write-off routed 'harvest' (fix_tradein_capture.py:1430-1446); QA pass threshold 100%. Grade E needs 100% QA pass; 'recycle' write-off dead end (AC-20). Fix: approved write-off -> parts-only state allowing payout, harvest, direct M18 hand-off.
M14-10 Reject/revise after wipe/stock/sale; stock orphaned. action_reject TI/fix_tradein.py:1053-1069; intake verification open states through resale-ready (fix_tradein_capture.py:332,507). BRU-TRF-09 revision at intake only. Fix: intake verification only accepted/collected; refuse reject after wipe or while live stock unit exists, or 'return to seller' path.
M14-11 Payout amount can exceed accepted offer: graded_value writable (P03/controllers/a05/writable.py:642); only below-offer checked (fix_tradein_capture.py:179-197). Fix: cap at accepted offer; increase needs new valuation.
M14-12 Refurb cost typed: step parts_cost/labor_cost free (TI/fix_tradein.py:1951-1956, writable.py:342,346); 'Request Parts' only chatter (2064-2070); workshop labour never read. Fix: parts via M15 issue, labour from M31, computed cost fields.
M14-13 Ad-hoc resale price: TI/fix_tradein.py:1246-1252 max(offer*1.6,1000)*multiplier; typed Listing Price (P03/static/src/a05/m14.js:1006). BRU-TRF-16 H. Fix: price from approved M11 rate card.
M14-14 Typed battery overrides QA: QA battery used only if field absent (fix_tradein_capture.py:869-871) but form always posts it (writable.py:556); screen/cosmetic/functional grades typed. Fix: battery from QA record; grades derived from QA tests; stamp grading-standard version.
M14-15 Counter/marketplace sales never complete: action_list_refurb_resale (d_circular/cd_marketplace/models/fix_marketplace.py:944-988) never reserves/sells; direct action_sell no invoice/VAT/cash. Unit can be sold twice. Fix: counter sale through M20; reserve at M12 listing, sell from marketplace.
M14-16 NEIR result can never be recorded: NEIR action leaves 'unchecked' (fix_tradein_ops.py:675-688); gate refuses unless cd_tradein.allow_neir_unchecked (fix_tradein.py:898-906) — live 0 => every trade-in blocked at Accept. Fix: provenance-officer action to record manual NEIR result with evidence (T-03). Code says NEIR relaunches 1 Jan 2027; spec says enforced since 16 Dec 2025. OWNER Q-02.
M14-17 Bulk buy-back reconciliation trivial: asset reconciled once any intake exists (fix_bulk_buyback.py:322-330); lot price unused (54-56,134-139); payouts need person NID + BDT 100,000 cap/30 days (fix_tradein.py:1555-1589). Fix: reconcile on collected+certified units or documented exceptions; allocate/validate lot price; corporate KYC by BIN/TIN via M33.
M14-18 No disclosure report or printable documents (BRU-TRF-15 H, FR-TRF-024, AC-14): offer letter, seller purchase voucher/declaration, warranty card. Fix: generate disclosure from record, required at Resale Ready; 3 documents.
M14-19 E-waste item paid twice: e-waste consumer opens trade-in for collection's customer (fix_tradein.py:1784-1837); action_pay never checks ewaste_collection_id; M18 may pay incentive (cd_ewaste fix_ewaste_compliance.py kind/collection_id). Fix: refuse payout if incentive approved, or company stock with no seller payout.

## P2
M14-20 Harvested parts enter M15 at typed unit_value (fix_tradein_ops.py:1101,1120-1145) as purchase receipt (fix_inventory_ops.py:777-786); not capped by unit cost; unit cost not relieved. Fix: allocate carrying cost, write off residue.
M14-21 Approved write-off posts nothing (fix_tradein_capture.py:1381-1410); gates never read it — written-off unit still stockable/sellable. Fix: post write-off (e.g. Dr 500905), block resale.
M14-22 Cash settlement registered as bank-paid for TDS (fix_tradein.py:566-568,1623,1626; cash added fix_tradein_capture.py:107-117) skipping M51 non-bank rule (fix_tax_compliance.py:329-330). Fix: paid_by_bank from settlement method.
M14-23 OU falls back to whoever presses button (fix_tradein.py:793-803), never stored; consignment, TDS line, payment on different OUs; stock unit no OU. Fix: OU required at intake and frozen.
M14-24 Reports (P03/controllers/a05/m14.py): all 8 packs ignore date_from/date_to; 'Sold' = seller paid (:340); stock value/ageing include sold+scrapped (:263,:609,:618); margin on VAT-inclusive list price, no channel cost/warranty (:166,:479); 'Payout Paid' only queued (:489).
M14-25 No NRV test / markdown (FR-TRF-029, BRU-TRF-18, AC-16); report 90/180-day 10%/20% hard-coded invented.
M14-26 Offers never expire (BRU-TRF-08 H, AUT-TRF-04): no valid_until.
M14-27 Not built: auto M06 wipe request at purchase (AUT-TRF-08); segregated unsanitised location (BRU-TRF-04); exchange/store-credit settlement (FR-TRF-008); rental-retirement intake from M13 (AUT-TRF-21, AC-19); M17 asset identity; grading audit sample/override report (FR-TRF-037); reseller channel; gate-compliance + provenance-rejection reports; refurbished-return decision.
M14-28 OWNER seller paid only after wipe/refurb/QA/grading; spec settles at purchase (§8.1).
M14-29 OWNER resale VAT standard on full price; margin scheme undecided (Q-01).
M14-30 Every M14 model rw for all internal users (cost, margin, NID visible); price grid no company isolation rule.

## P3
M14-31 Dead duplicate _approval_on_rejected (fix_tradein.py:1420-1429) writes guarded field without token.
M14-32 Warranties never reach 'expired'; hold-release flag never read by gate.
M14-33 OWNER seeded figures: margin floor 15% (spec KPI >22%), battery 85/80/75/70, warranty 6 months, KYC cap 100,000, hold 7 days, return window 7 days.
M14-34 OWNER TDS off by default, clerk ticks it; ITA 2023 s.89 applicability for individual sellers = M51 decision.

## Checked correct
M06 wipe gate (serial-bound verified cert, log unchanged, failed erasure => physical destruction; in state change; fail-closed; re-checked at harvest). Guarded fields freeze by stage. Payout approval routed M63 DOFA pins payee/NID/value/net/TDS/PSR/e-TIN/settlement/bank; change voids; payment re-checks; four-eyes; M50 request pinned+idempotent; bank account must belong to seller. Provenance hard stop; clearing by non-creator officer with evidence. Valuation governed grid four-eyes; override second manager; offer = applied valuation. Intake verification downward revision evidence + different person + re-accept. QA verdict from per-test results by independent inspector; grade override supervisor. Hold period, NEIR re-confirm at listing. 3 event consumers registered, superuser, idempotent. KPIs fenced by company. TDS 5% x 1.5^2 = 11.25% matches M51.

## M18 E-waste — auditor findings (P0 1, P1 12, P2 11, P3 7, OWNER 2)
Probes: probe1.py/.out, probe2.py/.out, probe3.py (fix_real_a05, rolled back; fix_real has 0 M18 rows so probes built data with cd_ewaste test fixture, non-admin roles, real M63 approval).
Paths: EW = addons/domain/d_circular/cd_ewaste/models/ ; CP = addons/domain/g_finance/cd_cash_position/models/ ; CTL = addons/platform/cd_p03_portal/controllers/a05/
3 Nov headlines FIXED: ESG computed only (0.5+1.2 kg certified -> co2 2.55 = 1.7x1.5, factor M18-PROVISIONAL-1.5); DoE mass balance real (0.007 t collected, 0.002 t recycled). Certificate guard OK except hazmat (M18-07).

M18-01 P0 Incentive/recycler-fee payouts Dr 100102 Bank Suspense / Cr Bank; no expense/AP (CP/fix_a05_settlement_consumer.py:69-94; CP/fix_cash_position.py:1236-1252). Fix: _fix_request_payment with debit_account_id = owner expense per kind (or accrue Dr expense/Cr AP at approval); recycler fees via vendor bill (VDS/TDS). (=FIN-06)
M18-02 P1 Approved payout not pinned: consumer :77-88 direct create; pin rules fix_cash_position.py:105, 577-586; correct API :612-740. Fix _fix_request_payment(..., approved_by, operating_unit_id, debit_account_id). (=FIN-05)
M18-03 P1 Recovery income credits 400100 with VAT forced 0 (consumer :96-126). 400109 exists. _fix_ar_invoice_from_source(credit_account=, operating_unit=) (cd_billing_engine fix_billing_engine.py:815-860) unused. Fix: use it with income account + owner VAT treatment.
M18-04 P1 All M18 money on company first OU (consumer :80,106,133-134; OU optional EW/fix_ewaste.py:128, fix_ewaste_ops.py:278; settlement has no OU). Fix: OU on settlement derived from batch/collection; pass to AR + treasury; refuse empty. (=FIN-11)
M18-05 P1 Recovery income raised twice / amount retyped after raise_income: EW/fix_ewaste_compliance.py:543-570; EW/fix_m18_capture.py:1604-1638, 1648-1657; CTL/writable.py:259-269; ir.model.access.csv:22 CRU all users. Probe: amount 150 -> 99,999 accepted; manual 5,000 recovery_income on same batch accepted, skips SoD (no recovery_ids). Fix: one live income settlement per batch; amount computed+locked from recovery_ids; recovery lines required; restrict create.
M18-06 P1 Payee unvalidated when recycler has no contact (fix_ewaste_compliance.py:565-570 `if contact and`); approval doesn't require contact (fix_ewaste_ops.py:1001-1028). Probe 25,000 fee to unrelated payee accepted. Fix: fail closed; contact required to approve recycler.
M18-07 P1 Hazmat 'disposed' with no certificate; corporate assets reconcile on it. fix_ewaste.py:355-361 disposed gate only checks battery processed; fix_ewaste_ops.py:595-612 action_process closes collections; :1198-1202, 1282 cert scope only collection_ids in 'recycled'; fix_m18_capture.py:70 _RECONCILED includes 'disposed'. Fix: hazmat in cert scope; 'disposed' only when cert issued.
M18-08 P1 No certificate-due clock / partner suspension (no cron in data/ewaste_cron.xml; exceptions only in action_issue fix_ewaste_ops.py:1325-1327; storage clock skips batched fix_ewaste.py:711-719). Fix: due-days param, cron raising overdue exceptions + notify QM, suspend on 2nd overdue batch.
M18-09 P1 Diversion rate excludes recycling, 3 definitions (CTL/m18.py:160-162, 436-437, 519/538; EW/fix_ewaste.py:849-851). Probe KPI 29.9% vs GRI ~55%; denominator includes untriaged. Fix: one GRI 306-4 state-based definition shown verbatim.
M18-10 P1 All 6 packs ignore date_from/date_to (CTL/m18.py:201,244,291,343,394,450); screens period:true (m18.js:275-281); exports print scope (p03_generic_api.py:674-677). Fix: filter each pack by date field, Dhaka-day bounds.
M18-11 P2 DoE recovery % mixes cohorts and from rounded tonnes (fix_ewaste_ops.py:1576-1604, :1489-1494). Probe 28.57% vs 25.37% true; 57.14% after prior-month item processed; can exceed 100%. Fix: compute in kg; period mass balance (opening+in-out=closing; treated/recovered/disposed).
M18-12 P1 Hazmat accepted at point not designated for class (fix_m18_capture.py:457-469 point linked only if has ceiling for class; :571-604 and fix_ewaste_ops.py:762-782 check only rows with point/location). Probe 900 kg lithium at CRT-only point: no error. Fix: hazmat takes collection's point; refuse + alert HSE when no ceiling for class or breach.
M18-13 P2 Unit M14 rejects doesn't return to original record (fix_ewaste.py:41-52 'routed' terminal; :600-655 new 0 kg collection keyed on trade-in; fix_tradein.py:1785-1835 ewaste_collection_id never read). Fix: re-open original collection with superseding triage.
M18-14 P1 Hand-offs 0 kg; M49/M13 lose device + material; M13 reaches M18 only by manual tick. fix_ewaste.py:630-649 (M14), :680-695 (M15) no weight; cd_fixed_asset_ext fix_asset_lifecycle.py:625-631 ewaste_route default off, :919-930 material 'other' no device/weight; fix_rental_fleet.py:361-395 retirement never sets ewaste_route; weight_kg not required (fix_ewaste.py:150), receipt check doesn't test it (fix_m18_capture.py:402-432). Fix: weight>0 required; carry device/material/weight; route M13 retirement automatically.
M18-15 P2 Basel PIC qty per batch not cumulative (fix_ewaste_ops.py:493-509). Fix: sum non-draft batches under PIC.
M18-16 P2 T-05 not before transfer doc; tolerances stack (fix_ewaste_ops.py:377-385, :511-525, manifest :565, :1304-1310). Fix: outbound gross/tare/net reconciled before manifest; cert vs item sum.
M18-17 P2 Regulatory next_review freely editable (fix_m18_capture.py:1828, 1861; writable.py:197). BRU-ESG-16. Fix: guard or cap +92 days.
M18-18 P2 No printable documents: Form-1 manifest + hazmat declaration, disposal certificate (batch + client asset), DoE Form-3, evidence pack.
M18-19 P2 Spec integrations absent: M03 custody, M24 retention, M60/M59 events, M10 incentives, M42 feed; spec events never published (gate_blocked, cleared, batched, transferred, disposal_certified, certificate_exception, partner_suspended, hazmat_ceiling_breach, custody_gap, metrics_published, return_filed).
M18-20 P2 Corporate disposal never billed (fix_m18_capture.py:608-727; no charge kind).
M18-21 P2 SoD triage assessor != transfer authoriser not enforced (fix_ewaste_ops.py:464-509; fix_m18_capture.py:1315-1332).
M18-22 P2 Any user creates hazmat/partner/downstream/settlement (ir.model.access.csv:9-10,22,29-30); downstream withdraw no role check (fix_m18_capture.py:1272-1275). Orphan battery record can be inspected/loaded (fix_ewaste_ops.py:535-544)/processed -> 'recycled' tonnage with no intake.
M18-23 P2 'Material Recovery' report = processed/collected, not recovered material (m18.py:291-340); fix.ewaste.material.recovery never reported; no GRI 306 pack.
M18-24 P2 DoE return no EPR target/achievement, no treated/recovered/disposed (fix_ewaste_ops.py:1426-1434; epr_target_pct fix_ewaste_compliance.py:390 unused). OWNER EPR base Q-03.
M18-25 P3 UTC dates: m18.py:362, 510-511 datetime.date.today(); crons context_today of user with no tz (ewaste_common.py:122-123).
M18-26 P3 ESG metrics stale: revoke publishes nothing (fix_ewaste_ops.py:1348-1377); cron refreshes only this + last month (fix_ewaste.py:923-931).
M18-27 P3 Storage clock false-flags hazmat whose cells already left (fix_ewaste.py:711-719).
M18-28 P3 Quick triage buttons always fail once criteria in force (fix_ewaste.py:413-419 vs fix_m18_capture.py:963-970); no 'donated' status label (m18.js:289); destruction/recycle actions no role check (fix_ewaste.py:488-532).
M18-29 P3 Licence expiry warning once at 30 days; spec T-60/T-30/T-7 (fix_ewaste_ops.py:1078-1093).
M18-30 P3 Settlement amounts/rates readable by all internal users.
M18-31 P3 Incentive no policy amount; can pay company itself on internal hand-offs (fix_ewaste_compliance.py:545-561; fix_ewaste.py:638, 688). OWNER Q-08.
M18-OWN-1 OWNER VAT on recovered-material sales; VDS/TDS on recycler fees; contracted rates typed (fix_m18_capture.py:1516).
M18-OWN-2 OWNER accounts: recovery income (400109 exists), incentive expense, recycler fee expense/AP.

Checked correct: M06 gate in write() for recycled/certified/harvest/donated, re-checked at dispatch, one cert one item, serial-bound. Disposal certificate only for processed batch (receipt within 5% + evidence), recycler match, number+scan, stated weight within tolerance, guarded state, revoke terminal, exception close SoD. Recycler partner routed M63 approval, licence + evidence re-checked at dispatch, expiry cron, downstream vendor verified 365 days by different user. Basel PIC four-eyes. DoE registration four-eyes; return requires active registration. Triage write-once. Batteries HSE inspection. DoE return non-zero, nil needs reason, one per authority/period/form, frozen after submit, acceptance needs ack + different CFO user. Settlement M63 approval pins amount/payee/kind/source; consumer relay-only, idempotent. Consumers active (ids 89-92, 94, 150, 155, 188). KPIs fenced. Corporate disposal can't close with unreconciled asset. Factor set four-eyes. m18.js 0 phantom cols.

## FIN — A05 accounting/money auditor findings (26: P0 7, P1 10, P2 7, P3 2)
Probes (fix_real_a05, rolled back): p00_chart, p01_rental, p02_payouts, p03_rental_more (.py + .out) in this folder.
fix_real copy: 1 company, 58 OUs, 73 branches; first OU "Main Operating Unit"; no A05 transactions; no cd_rental_asset.account_code.* params. Paths relative to 1000_fix_codebase/addons/.

FIN-01 P0 Rental deposit accounts 212000/450000 not in chart (rental_gl.py:25-30, refuse :55-74; failed movement fix_rental_fleet.py:811-824; close/cancel blocked fix_rental_asset.py:753-770). p01 A DEP/2026/00185 failed. Do NOT use 212000 (M20 deferred revenue default fix_ar_engine.py:54). Fix: OWNER names liability + recovery income; deploy seed params; go-live check. (=M13-05)
FIN-02 P0 Trade-in payout Dr 100102 Bank Suspense / Cr Bank, never cleared; device never in inventory (fix_tradein.py:1709-1728 no debit_account_id; fix_cash_position.py:1239-1241). Fix: owner purchase-clearing account as debit_account_id; Dr Refurb Inventory / Cr clearing at resale-ready (or M15 receipt). (=M14-01)
FIN-03 P0 Trade-in TDS never a ledger liability (fix_tradein.py:1591-1630 register only; payout net :1700; challan fix_tax_compliance.py:1045-1100 Dr TDS payable). Fix: at payout request post Dr purchase clearing gross / Cr TDS payable / Cr payout clearing net. (=M14-03)
FIN-04 P0 No COGS for refurbished units (fix_graded_stock.py:197-215; only consumer fix_tradein.py:1841 warranty). Fix: Dr COGS / Cr Refurb Inventory at inventory_valuation. (=M14-02)
FIN-05 P0 Approved e-waste payouts changeable in treasury: cd_cash_position/models/fix_a05_settlement_consumer.py:77-88 Execution.create not _fix_request_payment -> pin check fix_cash_position.py:579-587 never applies. p02 PEX/2026/00061 source_pinned False approver False. Fix: _fix_request_payment(..., rec.approved_by_id, operating_unit_id=hub OU, debit_account_id=expense).
FIN-06 P0 E-waste incentives/recycler fees via Bank Suspense, never expensed (same lines; p02 100102 Dr 800). Fix: owner expense account per kind or M52 vendor bill for recycler fees.
FIN-07 P0 Rental revenue leakage: invoice once from reserved (fix_rental_asset.py:1372-1387); extension bills nothing (fix_rental_capture.py:454-503); close no invoice check (fix_rental_asset.py:1028-1083); late fee default invoice mode (rental_policy.py:63-65). p01 D 5000->9000 refused re-issue; E late fee 1500 never billed; F RENT/2026/00025 closed no invoice. Fix: cumulative billing (rental+late+waiver - invoiced), supplementary invoice on extension/return, refuse close while billable > invoiced. (=M13-02/03/04)
FIN-08 P1 Cancel leaves issued invoice open (fix_rental_asset.py:1372-1383, :1085-1119). p03 H INV/2026/00001 3,450 issued, deposit refunded. Fix: credit note on cancel or refuse; no invoice before delivered. (=M13-10)
FIN-09 P1 Rental OU precedence + first-OU fallbacks: rental_gl.py:115-120 reservation OU wins over branch OU; m13.js:284-285 OU/branch independent; first-OU fallbacks fix_rental_fleet.py:855-860, fix_rental_asset.py:1128-1134, :1460-1466. p01 B2 "Branch Shewrapara HQ does not belong to OU Main" -> stuck. Fix: OU derived from branch; branch required.
FIN-10 P1 M50 confirmations ignore OU/branch: fix_cash_position.py:1242-1252 post_treasury_move no branch; treasury_common.py:177-188; cd_gl_ext fix_gl_ext.py:1349-1353 first OU fallback. Deposit Cr branch OU, Dr Main OU. Fix: pass payment OU + source branch. Cross M50.
FIN-11 P1 E-waste consumer first OU, no branch: fix_a05_settlement_consumer.py:80, :106, :133-134. Recovery income 100201/400100 OU Main. Fix: collection/batch OU + hub branch.
FIN-12 P1 Cash payouts/refunds never confirmable: cash default deposit tender (rental_gl.py:42-48); trade-in cash at counter (fix_tradein_capture.py:107-112); M50 confirms only from imported bank statement (fix_cash_position.py:1159-1216, :1432-1437, :1601); release needs cash journal for cash (:879); refund prefilled first bank journal (fix_rental_fleet.py:839-841). p01 E PEX/2026/00056 method cash journal PBLM. Fix: M50 cash-voucher confirmation (or counter refund via cash shift); prefill cash journal. Cross M50/M04.
FIN-13 P1 Cash trade-in payouts under-withhold TDS (fix_tradein.py:554-575, :1626 paid_by_bank True). (=M14-22)
FIN-14 P1 No revenue deferral / lease classification (fix_billing_engine.py:433-437; lease_income_per_day unused fix_rental_asset.py:366-379; no >=12 month flag). (=M13-17)
FIN-15 P1 Fleet units never capitalised; book value stale (fix_rental_fleet.py:107-113 optional asset link never created; :222-240 stored, from today, no cron; retirement/loss post nothing :361-395, fix_rental_capture.py:1120-1129). p01 book value 98,082.19 static. Fix: require/create M49 asset; book value from M49 or computed on read.
FIN-16 P1 Refurb cost typed (fix_tradein.py:449-467, :541-546, :2064-2070). (=M14-12)
FIN-17 P2 Rental/damage/e-waste income to 400100 (fix_billing_engine.py:435-446; callers fix_rental_asset.py:1455, :1135, fix_a05_settlement_consumer.py:103). 400108 Rental Service Income exists. (=M13-08)
FIN-18 P2 VAT decided in code: settlement consumer :119-121 VAT 0; late fee from deposit fix_rental_asset.py:1055-1061 and cancel fee :1109-1112 no VAT. p03 J 4,500 late fee to 400109. Fix: route through fix.vat.treatment. OWNER/DEFECT.
FIN-19 P2 No warranty provision at resale (fix_tradein.py:1841-1904). OWNER failure rates.
FIN-20 P2 Harvested parts / write-offs no cost basis (fix_tradein_ops.py:1095-1145; fix_tradein_capture.py:1381-1410).
FIN-21 P2 E-waste incentive bank transfer, not M10 reward; no reversal (fix_a05_settlement_consumer.py:69-94; fix_ewaste_compliance.py:619-625). FR-ESG-002, BRU-ESG-13.
FIN-22 P2 Bulk lot price ignored (fix_bulk_buyback.py:44-80, :189-250).
FIN-23 P2 Hard-coded resale price formula fix_tradein.py:1251. OWNER.
FIN-24 P2 Rental revenue reports count uninvoiced (controllers/a05/m13.py:315-372; fix_rental_fleet.py:242-259 cumulative_revenue includes drafts).
FIN-25 P3 Card deposit refunds become bank transfers (rental_gl.py:42-48); arbitrary first bank journal PBLM (fix_rental_fleet.py:839-841).
FIN-26 P3 Zero-value VAT line 200902 at 0.00 on 0%-VAT invoices. Cross M20.

Checked correct: deposit liability never revenue; postings via M19 posting service; each deposit movement posts once, failed saved with reason and repostable; close/cancel refused while collection unposted; rental invoice VAT from M51 (750 on 5,000); trade-in payout pinned to payee/net/TDS, requested once; e-waste consumer registered+active (id 150), idempotent; relay + A05 crons active.

## XC — A05 cross-cutting auditor findings (P0 2, P1 8, P2 16, P3 1)
Scripts/probes in this folder (dump_js.mjs -> js_dump.json, check_screens.py, check_freg.py, probe_*.py, fields.psv, acl.psv, rules.psv). fix_real_a05 has no A05 business rows.
Mechanical screen check: 0 defects — 60 lists/464 cols, 69 forms/985 fields, 6 grids, 133 buttons, 13 saveActions, writable.py 52 models/469 fields matches forms exactly (0 guarded/readonly/compute), FORM_CHIPS/REPORT_ROUTES/freg + New valid (M13 p9 Analytics no + New by design).
Paths: P03 = addons/platform/cd_p03_portal; RA/TI/EW = d_circular cd_rental_asset/cd_tradein/cd_ewaste models.

XC-01 P0 Exposure limit writable by any user: RA/fix_rental_capture.py:85-184 no group check; ACL fix.rental.exposure base user 1110; writable.py has exposure_limit/risk_tier/basis/partner_id. Probe plain user set limit 999999999, stamped reviewed_by. Fix: Finance-only create/write/unlink, base read; increase = routed M63/DOFA request; mask limit+tier for non-Finance.
XC-02 P0 Exposure override approved by any non-requester: _decide fix_rental_capture.py:286-319; surface whitelists action_approve. Fix: routed fix.dofa.mixin approval tiered on excess, CSH group; pin reservation/customer/excess; remove approve/reject from surface.
XC-03 P1 Retirement/loss write-off no approval at NBV 0; never joint CSH+CFO: fix_rental_fleet.py:66-91, :361-395; cd_entity_config fix_dofa.py:123-125 amount<=0 -> tier_0, :202-205 tier_0 continue; NBV fix_rental_fleet.py:223-240; loss uses asset._dofa_assert_approved (fix_rental_capture.py:1097); DEFAULT_RULE policy 'any'. Fix: always approval (min tier at 0); seed matrix row fix.rental.asset policy 'all' CSH+CFO groups; pin route + reason.
XC-04 P1 Loss valuation forfeited+invoiced without approval; write-off reuses retirement stamp (fix_rental_capture.py:1089-1146; valuation editable while open, lock 977-983). Fix: route loss charge like damage (fix.rental.charge.approval); pin valuation/customer/claim decision; own approval domain.
XC-05 P1 E-waste settlement consumer: first OU, bank_transfer no account, VAT 0 (cd_cash_position fix_a05_settlement_consumer.py:79-134). Fix: OU from collection/batch, refuse missing; settlement method + bank account on fix.ewaste.settlement pinned by approval; M51 determination.
XC-06 P1 All 6 M18 packs ignore date_from/date_to (m18.py:201,244,291,343,394,450; period:true in m18.js; report_pdf.py:306, report_bytes.py:40 print Period). Probe Oct window returned Jan rows.
XC-07 P1 Waiver plans: any user CRUD (ACL 1111), any second user publishes (fix_rental_capture.py:519-641; action_retire no check). Probe published 50% fee plan. Fix: Finance group create/publish; base read; owner bounds on fee/excess.
XC-08 P1 M13 no security groups; no A05 field-level restrictions (only agreement_otp_digest has groups=; 0 fix_field_rule A05 rows; M13 p9 shows net_book_value/cumulative_revenue; M14 unit_economics/tradein_margin packs show cost+margin to all). Fix: per-role groups+ACLs, mask cost/WDV/margin/risk tier, verify in lists+exports.
XC-09 P1 Graded-stock costs typed by anyone (fix_graded_stock.py:15-25 STOCK_GUARDED={'state'}; ACL 1110; a04 writable.py:523-537). Fix: guard costs + tradein_id; remove from writable; restrict create. (=M14-04)
XC-10 P1 No A05 printable documents (p03_commercial_docs.py:262-297 maps no A05 model; 0 ir.actions.report); no M14 buyer disclosure report (BRU-TRF-15 zero-target). Fix: documents in print_url; gate listing on disclosure.
XC-11 P2 'today' = UTC date (m13.py:159, m14.py:108, m18.py:362, :510 datetime.date.today(); Odoo forces TZ=UTC vendor/odoo/odoo/_monkeypatches/__init__.py:57-59; m14 create_date.date()). Fix: context_today / shared dhaka_today().
XC-12 P2 M14 no period on any of 10 report screens / 8 packs (period:false; m14.py:126-600). Filter on paid_at/listed_on/graded_on/harvested_on.
XC-13 P2 M14 Margin % is mark-up on cost (m14.py:157-159, :551-553 margin/inventory_valuation). Fix margin/resale_value.
XC-14 P2 M14 stock value/ageing include sold+scrapped (m14.py:609-617, :262-276). value = in_stock+reserved; ageing = in_stock.
XC-15 P2 M18 diversion excludes recycling (m18.py:162 _DIVERTED; KPI :515-538; note :436; untriaged in denominator). GRI 306-4, KPI-083.
XC-16 P2 M13 utilisation counts reserved + planned dates; retired units as capacity (m13.py:207-227, :620-640). KPI-075 days on rent / days available; delivered->actual return; exclude retired/lost.
XC-17 P2 M13 Rental P&L not spec (m13.py:278-345): by SKU not category; contracted charge; net = charge+late-damage cost, recovered not added; no depreciation/direct cost/loss.
XC-18 P2 Spec KPIs/reports missing: M13 KPI-076 recovered/assessed, on-time return, loss rate, financial utilisation, turnaround, swap SLA, deposit release window, overdue/recovery report, loss register; M14 KPI-077 yield, KPI-078 units sold, acceptance, cycle time, return rate, ageing>90, override rate, funnel, gate compliance; M18 KPI-084 certs on file, cert reconciliation, custody gaps, hazmat breaches, recovery income, partner certification; zero-target controls report.
XC-19 P2 Events missing: M13 rental.agreement_signed, rental.overdue, rental.deposit_release_instructed, rental.retirement_recommended, rental.asset_retired; M14 tradein.provenance_rejected, refurb.grade_overridden, refurb.*, parts.harvested; M18 ewaste.certificate_exception, ewaste.hazmat_ceiling_breach, transferred, custody_gap, esg.metrics_published, esg.statutory_return_filed. No consumers for rental.*; tradein.* only harvested->M18.
XC-20 P2 No M27 customer notifications (reservation confirmation, return T-48/T-24h, overdue 1/3/7, offer issued/lapsed, payout); overdue cron RA/fix_rental_asset.py:1169-1201 chatter+to-do only.
XC-21 P2 M06 gate pull-only: no fix.data.case request auto-created from RA/TI (cert attached manually TI/fix_tradein.py:431,964,1144; RA/fix_rental_fleet.py:1053); no wipe.* events.
XC-22 P2 Deposit release no SoD vs collector (fix_rental_asset.py:788-840 collect; 1028-1083 refund; fix_rental_fleet.py:853 'no person approves').
XC-23 P2 M13/M14 packs read sudo bypassing OU rules (m13.py:177-195, m14.py:123-127); /p03/circular/kpis no _gate (a05/__init__.py:42-46 only _require_internal).
XC-24 P2 No amount tiers: valuation override TI/fix_tradein_ops.py:353; refurb write-off TI/fix_tradein_capture.py:1381; e-waste settlement EW/fix_ewaste_compliance.py:572; exposure override.
XC-25 P2 OWNER hard-coded figures: markdown 10/20% at 90/180 (m14.py:268-273); retirement triggers battery<60, grade D, age>=48 (m13.py:534-541) vs spec repair cost vs WDV / utilisation floor (Q-08); late fee 1.5x rental_policy.py:10; DOFA ladders 50k/250k/1M.
XC-26 P2 Dead DoA domains rental_damage_waiver / rental_asset_retirement (RA/fix_rental_approval.py:113-126) vs models' rental_loss_waiver / rental_asset_writeoff; _match keys on _approval_domain (fix_approval_engine.py:298-307).
XC-27 P3 late-fee note says 1.5x (m13.py:404); _held counts posted collections but subtracts unposted refunds (m13.py:198-203); margin_pipeline includes sold (m14.py:611-622); _grade_label duplicate key.

Correct: trade-in payout approval; damage-charge + loss-waiver approvals; M18 donation/factor/criteria/settlement approvals; company rules on all 75 company models; 8 A05 consumers active; 9 A05 crons active; company fence + div-by-zero guards in every pack; M13 period packs; export bar on all 28 report screens.
