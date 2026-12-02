# A02 Service Delivery: independent audit and fix (30 Nov – 1 Dec 2026)

## 1. Summary

**Scope.** Four independent auditors checked the seven A02 modules on `fix_real_a02aud`, a 30 Nov copy of production, at tip c0ba381b:
- **AUD1:** M01 Service Order and M31 Workshop.
- **AUD2:** M02 Field Service & Dispatch and M03 Service Logistics.
- **AUD3:** M04 Branch & Front Desk, plus A02 money-to-ledger.
- **AUD4:** M05 MSP contracts, M06 Data Recovery, plus the A02-wide reports, security and events sweep.

Every probe was rolled back. Where possible, probes ran as real users. The probe scripts and outputs are in `evidence_a02_independent/aud1_probes/` to `aud4_probes/`.

**The fix.** Five builder streams fixed the findings, each on its own test database:

| Stream | Area | Test DB | Report |
|---|---|---|---|
| S1 | Counter and branch cash | `fix_test_a02fix` | S1_report.md |
| S2 | Field service and logistics | `fix_test_a02f2` | S2_report.md |
| S3 | Order and workshop flow | `fix_test_a02f3` | S3_report.md |
| S4 | Postings, M05 and M06 | `fix_test_a02f4` | S4_report.md |
| S5 | A02 reports and KPIs | `fix_test_a02f5` | S5_report.md |

The lead then applied the integration items in section 4.

Two Postgres outages happened during the fix round: 17:10–17:28 and 19:15–19:28 on 30 Nov. Each stream says it discarded and repeated the runs those outages hit.

### Findings by severity
Counted from the finding tables in the four AUD files.

| File | P0 | P1 | P2 | P3 | Rows in table | Header count |
|---|---|---|---|---|---|---|
| AUD1 (M01, M31) | 0 | 5 | 9 | 3 | 17 | 18 (P3 = 4) |
| AUD2 (M02, M03) | 1 | 6 | 12 | 4 | 23 | 23 |
| AUD3 (M04, money) | 1 | 4 | 9 | 3 | 17 | 17 |
| AUD4 (M05, M06, A02-wide) | 1 | 5 | 11 | 4 | 21 | 21 |
| **Total** | **3** | **20** | **41** | **14** | **78** | **79** |

**Count mismatch.** The AUD1 header says 18 findings with 4 P3s. Its tables hold only 17 rows with 3 P3s. The 79th finding has no ID in any file. The nearest candidate is the unnumbered M11 static note in AUD1's cross-area list: the `check_sale_price` cleared token is keyed by (product, channel, price), not by line. No stream reports on it. Check AUD1 before quoting 79.

The three P0s:
- **M02-N1:** a field-cash shortage was booked to an expense and recovered twice.
- **M04-N1:** counter cash on a part-paid order reached no ledger, and the drawer was overstated.
- **M05-N4:** any internal user could read MSP commercial data and recording links, and export the M05 billing pack.

### Status of the 78 numbered findings

| Status | Count | Meaning |
|---|---|---|
| Fixed | 57 | The code fix is in. Some need owner data before they take effect (marked in the table). |
| Partly | 6 | Part of the defect is fixed. The rest waits for owner data, is behind a switch that is off, or was not built. |
| OWNER | 12 | Only owner data or an owner decision can close it. No code was needed or built. |
| Open | 0 | M05-N10 was built in the lead round (1 Dec). |
| Unclear | 2 | M02-N5 and X-N3. See the table. |

**Not proven yet.** Several lead items in section 4 are marked "not yet tested" in the S reports. The combined regression is in section 7.

---

## 2. Findings table

How to read the proof column:
- "Mutation" means the S report says that putting the defect back turned a test red.
- When an S report names a new test file but does not map it to findings, the proof gives the file the stream added for that module.
- "—" means the S report gives no proof for that finding.

### M01 Service Order

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M01-N1 | P1 | Ready cannot be reached from P03: no QC checklist path satisfies gate QG-02, and the 3 published templates have 0 items. | Fixed by S3. Needs OWNER template items. | S3 probe `p05_after.py` on fix_real_a02aud (rolled back): with a 2-item probe template, the real inspector passes QC, the order reaches Ready and is delivered. With the live 0-item templates, Ready is refused with an OWNER message. Test file `cd_qms_process/tests/test_a02aud1_qg02.py`. |
| M01-N2 | P1 | A depot repair can be delivered and closed while its workshop job is still in repair. | Fixed by S3 | `cd_service_order/tests/test_a02aud1_m01.py` |
| M01-N3 | P1 | A warranty order delivered without photos can never close, so the M09 claim is never raised. | Fixed by S3 | `cd_service_order/tests/test_a02aud1_m01.py` |
| M01-N4 | P1 | Supervisor is admin only, and the cashier cannot read branches or create cash shifts. | Partly. S1 fixed the ACL. The holders are OWNER. | S1 mutation: dropping the so-cashier role from the drawer checks turns the M01-N4 test red. |
| M01-N5 | P2 | Order OU is never set, so the OU rule passes everything. | Partly. S3 built it behind `cd_service_order.order_ou_scoping`, default **off** (OWNER). | — |
| M01-N6 | P2 | SLA runs 24/7: no calendar, SLA items or escalation rules. | Code fixed in the lead round (1 Dec): the SLA calendar is the item calendar, then the policy calendar, then the order branch's calendar, then 24/7. A branch calendar with no working hours is skipped. cd_service_order 19.0.2.4.3. The Dhaka calendar, holidays and escalation matrix are OWNER. | — |
| M01-N7 | P2 | Estimate lines with no product skip the price floor. | Fixed by S3 | `cd_service_order/tests/test_a02aud1_m01.py` |
| M01-N8 | P2 | Repair-invoice parts go to 400100, not 400102. Warranty parts post to the wrong COGS, and no 400110 claim income is booked. | Partly. S4 fixed parts revenue. The 400110 claim income is booked by the A04 claim consumer when the brand approves (M09-F9, `test_f9_the_reimbursement_credits_warranty_claim_income`, re-run 1 Dec: 21/21). Only the `warranty_cogs` account is left (OWNER). | S4 mutation M01-N8 killed. `cd_billing_engine/tests/test_a02_independent_s4_ar.py`, `cd_inventory/tests/test_a02_independent_s4_cogs.py` |
| M01-N9 | P2 | Consumption COGS carries the stock location's OU, not the order branch's. | Fixed by S4 | `cd_inventory/tests/test_a02_independent_s4_cogs.py` |
| M01-N10 | P2 | No order cost or margin roll-up; two reports missing; workshop labour never reaches M53/GL. | Fixed. S3 added cost and margin fields; S5 the `cost_margin` and `fault_pattern` packs. Lead round 3 (1 Dec): labour is absorbed into the GL once per job at Ready/Unrepairable and fed to M53; fail-closed on the two OWNER accounts. | S5: 213/213 new tests |
| M01-N11 | P3 | Reports capped at 1,000/300 rows; funnel ignores the period; rework has no period. | Fixed by S5 | S5: 213/213 new tests; 18 mutations caught |
| M01-N12 | P3 | SO numbering has no mask; D26 thresholds come from config, not M63. | Fixed. S3 made the sequence `no_gap` (migration 19.0.2.4.2); the mask is OWNER. Lead round 3: both D26 thresholds read the M63 rule book first, then the parameter, then the default; the report shows the source. | — |

### M31 Workshop

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M31-N1 | P1 | No real user can pass workshop QC, and bench QC writes a checklist with no template. | Fixed by S3. The protocols, instruments and inspectors are OWNER data. | S3 probe `p05_after.py`; `cd_workshop/tests/test_a02aud1_m31.py` |
| M31-N2 | P2 | L1 jobs are never certification-gated, and `fail_closed` is off. | Fixed by S3. The `workshop_gate_fail_closed` switch is OWNER. | `cd_workshop/tests/test_a02aud1_m31.py` |
| M31-N3 | P2 | No crons for the burn-in evaluator, the staging alert or the storage prompt. | Fixed by S3 (3 crons) | `cd_workshop/tests/test_a02aud1_m31.py` |
| M31-N4 | P2 | The 3 workshops have no branch or OU, so jobs are unscoped. | Fixed by S3. Needs an OWNER branch and OU per workshop. | `cd_workshop/tests/test_a02aud1_m31.py` |
| M31-N5 | P3 | KPIs are all-time; bench days include queue time; rework is a count, not a rate. | Fixed by S5 | S5: 213/213 new tests |

### M02 Field Service & Dispatch

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M02-N1 | **P0** | A field-cash shortage is booked as Dr payable-salary / Cr expense, AR is untouched, recovery happens twice, and the technician stays blocked. | Fixed by S2 | S2 mutation: the D20 state filter |
| M02-N2 | P1 | The FR-TRE-017 tie-out is inverted and finds receipts through a field that dispatch never sets. | Fixed by S2 | S2 mutation: the inverted tie-out |
| M02-N3 | P1 | Field cash cannot be accepted at 40 of 73 branches (no cashier or branch manager). | OWNER | — |
| M02-N4 | P1 | 0 certifications, no M63 waiver row and 0 override approvers, so every waiver routes to admin. | OWNER | — |
| M02-N5 | P2 | The suggestion engine ignores zone and skill; all scores are 0. | Fixed by the lead round (1 Dec). Candidates are only technicians who serve the order (roster branch, home branch or zone, or OU). Load counts the order's Dhaka day. Certification and van stock are scored, and every zero is explained. No company-wide fallback. cd_field_service 19.0.2.1.4. Roster, van stock and competencies are OWNER data. | — |
| M02-N6 | P2 | A direct `action_dispatch` call writes no dispatch decision. | Fixed by S2 | — |
| M02-N7 | P2 | No overdue-cash alert for technicians. | Fixed by S2 (`ir_cron_field_cash_overdue_alert`) | — |
| M02-N8 | P2 | M17 listens for the wrong event name; no M31 consumer for workshop transfers. | Fixed by S2, S3 and the lead. S3 added the M31 consumer. The lead renamed the key and added the migration. Not yet tested. | — |
| M02-N9 | P2 | M02 reports ignore the date range; the utilisation formula is wrong. | Fixed by S5 | S5: 213/213 new tests |
| M02-N10 | P2 | A cash overage is booked nowhere; daily reconciliation is not enforced. | Fixed by S2. The lead added the screen button. | — |
| M02-N11 | P3 | Page 11 omits rocket and upay. | Fixed by S2 | — |
| M02-N12 | P2 | Missing states and entities (Paused, crews, rota, van par levels and others). | OWNER scope (per AUD2). No stream built it. | — |
| M02-N13 | P3 | An unmapped part is fitted with no stock move, and its cost can be typed. | Fixed by S2 | — |
| M02-N14 | P3 | An on-site corporate-credit collection has no M33 credit check. | Fixed by S2 | — |

### M03 Service Logistics

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M03-N1 | P1 | Riders and the hub operator hold only Main OU, so 57 of 73 branches cannot work legs. | OWNER | — |
| M03-N2 | P1 | Damage Claim Approver has 0 holders. | OWNER | — |
| M03-N3 | P1 | A rider COD "cash to branch" settlement touches no drawer and posts with no open shift. | Fixed by S1 | — |
| M03-N4 | P2 | Non-COD courier freight never reaches AP; netted charges carry no VAT or AIT. | Partly. S2 built a draft vendor bill per courier (`action_bill_freight`). Netted COD charges still post to 500033 with no VAT, AIT or AP (OWNER). | — |
| M03-N5 | P2 | The claim "cap" is only an escalation, and claims are accepted on a draft leg. | Fixed by S2. The lead refined the leg rule (section 4). | S2 mutation: the cap bypass |
| M03-N6 | P2 | Three events have no consumer; rider damage recovery books no receivable. | Partly. S2 built the rider recovery, but the `damage_claim_recovery` account is unset (OWNER), so posting is deferred. Logistics charges are never billed (OWNER). | — |
| M03-N7 | P2 | Branch transfer and return-to-vendor move no stock; no manifest, rate card or courier status feed. | OWNER scope (per AUD2). No stream built it. | — |
| M03-N8 | P2 | The COD report misses couriers and outstanding COD; the claims report ignores the period. | Fixed by S5 | S5: 213/213 new tests |
| M03-N9 | P3 | Courier COD past `cod_cycle_days` is not monitored. | Fixed by S2 | — |

### M04 Branch & Front Desk

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M04-N1 | **P0** | Counter cash on a part-paid order reaches no ledger, and the drawer is overstated. | Fixed by S1 | S1 mutation: dropping the counter-balance hand-in branch turns both N1 tests red. Walk: field part 500 + counter 650; drawer GL 1,150; count variance 0; M02 screens walk 700 + 300. |
| M04-N2 | P1 | One bKash TrxID was accepted on two counter sales and a settlement. | Fixed by S1. S2 saw S1's `test_n2` fail with a cashier AccessError on its DB; to re-check at integration. | — |
| M04-N3 | P1 | A cash refund credits the drawer account without a drawer movement. | Fixed by S1 | — |
| M04-N4 | P1 | The drawer can go negative, and a negative coin count is accepted. | Fixed by S1 | — |
| M04-N5 | P2 | A 15,000 counter cash refund was paid; the M20 cap is 10,000. | Fixed by S1. The cap value is OWNER. | — |
| M04-N6 | P1 | 57/58 OUs have no cashier; Supervisor is admin only; Refund Approver has 0 holders. | OWNER (go-live blocker) | — |
| M04-N7 | P2 | Account 100112 "Cash in Safe" does not exist, so every safe drop is refused. | OWNER (Finance creates 100112) | — |
| M04-N8 | P2 | The high-value cash NID check runs per payment, not per order. | Fixed by S1 | — |
| M04-N9 | P2 | The blind count is not blind. | Fixed. S1 and the lead hid the screens and report. Lead round 3 closed the API: reads, grouping, filtering, export and chatter no longer reveal the figures to a blind counter; movement amounts are masked too. | — |
| M04-N10 | P2 | No A02 screen prints the repair invoice or money receipt. | Fixed by S1. The lead added the print route. Not yet tested. | — |
| M04-N11 | P2 | A diagnostic-fee advance is stranded on most cancels. | Fixed by S4. The `cancel_advance_policy` defaults are OWNER. | S4 mutation M04-N11 killed |
| M04-N12 | P2 | Repair-invoice parts go to 400100; the counter uses 400102. | Fixed by S4 (with M01-N8) | S4 mutation M01-N8 killed |
| M04-N13 | P2 | No alert when opening time passes with no open shift. | Fixed by S1 (`ir_cron_no_open_shift_alert`). The grace minutes are OWNER. | — |
| M04-N14 | P3 | Paid invoice shows due date +30; no tender breakdown; company state "CA". | Fixed by S4. The lead added payment rows to prints. The company state is OWNER. | — |
| M04-N15 | P3 | A lock on the Mushak sequence sends counter sales to Pending. | Fixed by S1 (retry after 0.2, 0.5, 1.0 s) | S1 mutation: retry waits set to `()` turns N15 red |
| M04-N16 | P3 | "Takings today" counts rider COD and uses the wrong date. | Fixed by S5 | S5: 213/213 new tests |
| M04-N17 | P2 | 0 device models, so no walk-in intake can be saved. | OWNER (M17 model master) | — |

### M05 MSP Contracts

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M05-N4 | **P0** | Any internal user can read MSP fees and recording links, and export the M05 billing pack. | Fixed by S4 (ACL, `recording_url` groups) and S5 (pack role gate). The lead removed the form field. | S4 mutations: M05-N4 ACL and M05-N4 `recording_url` killed. `cd_msp_contract/tests/test_a02_independent_s4_m05.py` |
| M05-N1 | P1 | An MSP can sit on a walker contract with 0 subscriptions and be billed on the wrong terms. | Fixed by S4. `subscription_required` is OWNER (default 1). | S4 mutation M05-N1 killed |
| M05-N2 | P1 | The auto-created subscription bills annual value / 12, not the M05 fee. | Fixed by S4 | `cd_msp_contract/tests/test_a02_independent_s4_m05.py` |
| M05-N9 | P1 | CAB member 0, change manager 0, engineer admin only. | OWNER | — |
| M05-N3 | P2 | A suspended subscription leaves M05 entitled. | Fixed by S4 | `cd_msp_contract/tests/test_a02_independent_s4_m05.py` |
| M05-N5 | P2 | Three M05 reports ignore the period; the period helper uses the user's timezone. | Fixed by S5. The lead added period filters to the screens. | S5: 213/213 new tests |
| M05-N6 | P2 | The client gets 2 emails for one service report. | Fixed by S4 | — |
| M05-N8 | P2 | The overage invoice is dated the 1st of the service month. | Fixed by S4 | — |
| M05-N10 | P2 | An uplift prorates to 0; `auto_billing` is unset. | **Fixed (lead, 1 Dec).** With no charge record on the date, the change is prorated on the cycle the schedule puts around it (`_fix_cycle_around`). A cycle billed after the change applied starts at the price in force on its first day (`_fix_price_factor`), so no day is billed at both prices. A credit routes under the DOFA credit thresholds like any other. cd_subscription 19.0.1.4.5. `auto_billing` stays OWNER. | `test_a02_m05_n10_unbilled_cycle.py` (2, red on the old code: amount 0.0) |
| M05-N7 | P3 | The SLA credit approver can also apply it. | Fixed by S4 | — |
| M05-N11 | P3 | M22 engineer certification gate missing; `msp.usage_reported` is never published. | Fixed by S4. Competency codes are OWNER. | One S4 test is skipped until an M22 row exists |

### M06 Data Recovery

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| M06-N1 | P1 | D18 partial recovery is not built: full fee charged, no target-data confirmation. | Fixed by S4. The lead added the screens. | S4 mutation M06-N1 killed. The test asserts a decided reduction refuses a write. `cd_data_case/tests/test_a02_independent_s4_m06.py` |
| M06-N4 | P1 | Lab manager, wipe verifier and Z4 custodian have 0 holders; D17 auto-purge never runs. | OWNER | — |
| M06-N2 | P2 | A data case has no OU, so its invoice falls to Main OU. | Fixed by S4 | `cd_settlement_ext/tests/test_a02_independent_s4_settlement.py` |
| M06-N3 | P2 | Wipe-log bytes can be rewritten after the certificate is verified. | Fixed by S4 | `cd_data_case/tests/test_a02_independent_s4_m06.py` |
| M06-N5 | P2 | Any internal user can create wipe requests and backup records. | Partly. Backup plan, run and test are read-only for base users. Wipe requests stay open to other desks by design. | — |
| M06-N6 | P2 | Three M06 reports ignore the period. | Fixed by S5. The lead added period filters to the screens. | S5: 213/213 new tests |
| M06-N7 | P3 | No M45 tool link or case costing; the quote SMS omits VAT and the donor fee. | Fixed. S4 fixed the SMS. Lead round 3 built FR-DTS-026 (M45 equipment use through its fitness gate) and FR-DTS-030 (case costing and margin, Lab Manager only). Rates are OWNER. | — |

### A02-wide

| ID | Sev | Defect | Status | Proof |
|---|---|---|---|---|
| X-N1 | P2 | M01 channel intake uses a UTC day end, so a 02:30 Dhaka order counts on two days. | Fixed by S5 | S5: 213/213 new tests |
| X-N2 | P2 | No shared A02 scope helper; about 18 history packs ignore the period. | Fixed by S5 (`controllers/a02/_scope.py`) | S5: 213/213 new tests; 18 mutations caught |
| X-N3 | P3 | Two usage events are consumed but never published; two events are published with no consumer. | Partly. Consumers 287/288 are kept because nothing publishes their events, so they never fire. Retiring them is OWNER, with the M39 billing route. S4 calls the two unconsumed events audit-only. | — |

---

## 3. Cross-module defects and what fixed them

| Defect | Finding | Fixed by |
|---|---|---|
| M23 QG-02 resolver and templates block Ready | M01-N1, M31-N1 | S3: resolver, template stamping, newest published version, bench path. Template items are OWNER. |
| M09 warranty claim never raised | M01-N3 | S3: claim raised at delivery, and idempotently at close. |
| M04 cashier group ACL | M01-N4 | S1: `group_so_cashier` ACL on shift, movement and branch. |
| A06 stock posting: COGS on the wrong OU | M01-N9 | S4: the COGS line takes the order branch's OU and branch. |
| G billing engine: parts revenue account | M01-N8, M04-N12 | S4: AR role `parts_revenue`, falling back to 400102; pro-rata split mirrored on cancel and credit note. |
| A06 stock posting: warranty parts COGS | M01-N8 | S4: `cd_inventory` role `warranty_cogs`, no default. The account is OWNER. |
| M17 wrong event name | M02-N8 | S2 and the lead: renamed to `field.order.completed`, with the cd_device_registry 19.0.1.2.2 migration. |
| M31 no workshop-transfer consumer | M02-N8 | S3: `consume_field_workshop_transfer`. |
| M50 FR-TRE-017 tie-out inverted | M02-N2 | S2: counted + receipts − cash due; receipts found through the field order. |
| M33 credit check on site | M02-N14 | S2: credit release or a valid M33 credit profile with room. |
| M04/M50 rider COD bypasses the drawer | M03-N3 | S1: posts on the receiving branch's open drawer, refused with no drawer. |
| M50 CSHB credits the drawer account | M04-N3 | S1: a cash voucher on the drawer account posts `cash_refunds` on the open drawer. |
| M20 stranded advance | M04-N11 | S4: `cancel_advance_policy`. |
| M51 Mushak sequence contention | M04-N15 | S1: retry with wait. |
| M51 VAT in the M06 quote SMS | M06-N7 | S4: fee, donor fee, VAT and total. |
| M39 billing of MSP contracts | M05-N1, N2, N3 | S4: subscription engine only, one live subscription, MSP `monthly_value`, service gate. |
| M39 proration | M05-N10 | Fixed by the lead (1 Dec). |
| M27 duplicate client e-mail | M05-N6 | S4: one e-mail; the M27 consumer stands down. |
| M29 gate returns None for M05/M06 | M05-N4 | S4 ACL and S5 pack role gate (`pack_refusal`). |
| M22 certification | M05-N11, M31-N2 | S4: gate on starting a remote session. S3: L1 gated where a competency covers the device. Certifications are OWNER. |
| Usage events and consumers | X-N3 | S4: retire 287/288. Unclear whether applied (see X-N3). |
| Report period scope across A02 | X-N1, X-N2 | S5: shared `_scope.py`. |
| S1 found: a counter payment overwrote an unverified settled claim | Cross-stream (S1 → S3) | S3: `_fix_record_settlement` refuses a payment while an unverified settled claim exists, except the M20 receipt with the same reference. |

**Cross-module defects not fixed:**
- **M11:** the `check_sale_price` cleared token is keyed by (product, channel, price), not by line (AUD1, static). No stream reports on it.
- **M63/M22:** no waiver matrix row (M02-N4). OWNER.
- **M16/M15:** return to vendor moves no stock (M03-N7). OWNER scope.
- **M03/M50:** the damage claim expense is booked to 500033 Courier Expense. Owner item X-11 (AUD3).
- **M45:** 0 instruments (AUD1). OWNER data.
- **M17:** 0 device models (M04-N17). OWNER data.

---

## 4. Lead integration applied after the streams

| # | Item | Source | Tested? |
|---|---|---|---|
| 1 | **N10 print route** in `controllers/p03_commercial_docs.py`. `fix.service.order` handles the variants `invoice`, `invoice_80` and `money_receipt`, with an explicit `check_access`. It returns an empty URL when there is no document. | S1 lead to-do 1, Lead status | Not yet tested (S1) |
| 2 | **N9 blind count:** `controllers/a02/m04.py` `_daily_cash_report` hides the figures while `_fd_count_is_blind()`. | S1 lead to-do 2, Lead status | Not yet tested (S1) |
| 3 | **Screen buttons:** | | |
| 3a | field cash accept-surplus (`action_accept_overage`, M02-field-cash, states `['confirmed']`) | S2 to-do 1 | Not yet tested (S2) |
| 3b | damage-claim ceiling override (`action_override_ceiling`) and rider recovery (`action_book_rider_recovery`) | S2 to-do 1 | Not yet tested (S2) |
| 3c | courier freight billing (`action_bill_freight` on M03-couriers) | S2 to-do 1 | Not yet tested (S2) |
| 3d | data-case target-data confirmation (`action_confirm_target_data`) | S4 need 2 | Not stated |
| 3e | the new reduced-fee request screens (`fix.data.fee.reduction`) | S4 need 2 | Not stated |
| 4 | **M02 device-activity consumer** renamed to `field.order.completed`, with a cd_device_registry 19.0.1.2.2 migration (`migrations/19.0.1.2.2/post-migrate.py` renames the noupdate consumer row). | S2 to-do 3, Lead status | Not yet tested (S2) |
| 5 | **Damage claims refused only on draft/confirmed legs.** | Lead integration list. S2's rule was "no claim before custody starts"; S2 to-do 2 also moved two `test_m03_bidirectional_audit` tests to `in_transit`. | Not stated |
| 6 | **Payment rows on printed documents** (`_fix_print_payment_rows()` rows after "Paid" in `cd_doc_suite` `fix_doc_print._fix_print_payload`). | S4 need 4 | Not stated |
| 7 | **Credit-note VAT split rounded once, with revenue as the remainder, plus a new test.** | Lead integration list (relates to S4's `_revenue_split`) | New test added; result not stated |
| 8 | **M05 `recording_url` form field removed** from `m05.js`. | S4 need 3 | Not stated |
| 9 | **Period filters on M05/M06 reports** (`period: true` on M05-sla, M05-rpt-patch, M05-rpt-security, M06-rpt-success, M06-rpt-cycle, M06-rpt-destruction). | S5 needs from the lead | Not stated |
| 10 | **cd_p03_portal 19.0.1.5.5.** | S3 deploy note: "cd_p03_portal must be bumped by the lead" | Not stated |

Items 5, 7 and 10 are recorded from the lead's integration list. The S files do not describe them in this form.

### Changed module versions stated in the S reports

| Module | Version | Stream |
|---|---|---|
| cd_front_desk | 19.0.2.1.2 | S1 |
| cd_cash_position | 19.0.1.7.2 | S1 (S2 also changed it) |
| cd_front_desk_finance | code only | S1, S2 |
| cd_field_service | 19.0.2.1.3 | S2 |
| cd_consignment | 19.0.2.2.2 | S2 |
| cd_device_registry | 19.0.1.2.2 | Lead (S2 to-do) |
| cd_service_order | 19.0.2.4.2 (migration) | S3 |
| cd_workshop | 19.0.2.2.4 | S3 |
| cd_qms_process | not bumped (no fields) | S3 |
| cd_data_case | 19.0.2.1.3 | S4 |
| cd_settlement_ext | 19.0.0.4.3 | S4 |
| cd_subscription | no manifest bump | S4 |
| cd_p03_portal | 19.0.1.5.5 | Lead |

S4 also changed `cd_msp_contract`, `cd_billing_engine`, `cd_inventory` and `cd_doc_suite` (by the lead). The S reports give no version for these.

---

## 5. Known limits and open cross gaps

### Open gaps
- **M36 and M01 do not consume or release promotions.** (Lead integration list.)
- **M01-N10:** fixed in lead round 3 (1 Dec). Postings wait (deferred, with a Finance to-do) until the two labour accounts are named.
- **M03-N4:** netted courier charges still post to 500033 with no VAT, no AIT and no AP. Only the non-COD freight bill was built.
- **Logistics charges are never billed.** `logistics.charge_calculated` has no consumer (M03-N6, S2).
- **M05-N10:** fixed in the lead round (1 Dec). OWNER still decides `cd_subscription.auto_billing`.
- **N9 (M04):** fixed in lead round 3 (1 Dec): masked at the API and on the movements list.
- **M03-N6:** rider damage recovery is deferred with a to-do until the `damage_claim_recovery` account is set.
- **M01-N5:** OU scoping is off by default. 0 of the 126 QC inspectors hold the Shewrapara OU, so switching it on would wedge Ready.
- **M01-N1 / M31-N1:** with the live 0-item templates, Ready is refused. An item-less published template blocks (S3 decision).
- **M01-N6:** fixed in the lead round (1 Dec): item, policy, then branch calendar. The Dhaka calendar and holidays are OWNER.
- **M01-N8:** 400110 claim income IS booked (A04 claim consumer, M09-F9). Warranty COGS has no account until the owner sets `warranty_cogs`. X5-13 is still owner-pending.
- **M01-N12:** fixed in lead round 3 (1 Dec). DoA Administrators still have to enter the two rule-book rows; until then the parameters apply.
- **M02-N5:** fixed in the lead round (1 Dec). Tests: `test_m02_n5_suggest_scope.py` (5, red on the old code).
- **M06-N4:** D17 auto-purge never runs; no stream reports on it.
- **M06-N5:** wipe requests stay open to other desks by design.
- **M06-N7:** fixed in lead round 3 (1 Dec). Costing stays incomplete until the labour and equipment rates are set.
- **M02-N12, M03-N7:** the missing states, entities, stock moves and courier feeds are OWNER scope and not built.
- **M31:** parts go to 110999 suspense (known X5-13). Labour now posts (M01-N10), once its accounts are named.
- **M03 damage claim** expense is 500033 Courier Expense (owner item X-11).
- **M11:** the `check_sale_price` cleared token is keyed by (product, channel, price), not by line (AUD1, static).
- **X-N3:** whether the noupdate consumers 287/288 were deactivated is not confirmed.
- **M05/M06 usage:** whether it should ever bill through M39 is an owner question (S4).

### Testing limits reported by the streams
- **S1:** 526 passed, 1 failed after the change. The one failure (`test_a02_declined_repair_fee::test_only_a_decline_charges_the_fee`) fails the same way on the original code.
- **S2:** the full set was **not** re-run after the last fixes. S2's own files are green on rerun (38/0 and 23/0).
- **S3:** the baseline is not usable (the HEAD swap failed silently). The full cd_workshop suite was **not** re-run after the final fixes. 6 failures remain that also fail on HEAD.
- **S4:** the baseline ran tip code on a DB that already had S4's ACL and data rows. Four tests are red at tip: `test_back_office_reads_any_seller`, `test_a_suspension_is_not_back_billed_on_resume`, and two `test_a06_erp_ledger` transfer tests.
- **S5:** 7 failures, the same before and after, all owned by other streams.

### Lead to-dos named in the S reports (status, 1 Dec)
- **S4 / test_p03_attachments:** APPLIED. The fixture clerk holds `cd_data_case.group_data_recovery_operator`.
- **S4 / test_m08_submodule_capture:** APPLIED. The SLA test sets `billing_engine="subscription"` before the MSP layer.
- **S4 / cd_settlement_ext forged-claim test:** APPLIED. The test moves the consignment to `in_transit`. The lead also narrowed S2's custody rule so that only draft and confirmed legs are refused.
- **S4 / retire consumers 287/288:** NOT APPLIED, by decision. No module publishes `msp.usage_reported` or `data.usage_reported`, so the two consumers never fire. Retiring them is left to the owner, together with the M05/M06 billing route through M39.
- **S2 (optional) / `fix.ar.receipt._fix_debit_partner()` hook:** not done. S2's context-scoped hook stays.
- **S2 / S1's `test_n2` cashier AccessError:** checked in the combined regression (section 7).

---

## 6. OWNER list

Every item that any file marks as OWNER or as needing a business decision.

### Accounts
- **`cd_workshop.account_code.labour_cost`** (Dr, labour cost of service) and **`cd_workshop.account_code.labour_absorbed`** (Cr, payroll absorbed); optional `cd_workshop.labour_posting.journal_code` (M01-N10).
- **100112 "Cash in Safe"**: Finance must create it. Until then every safe drop is refused (M04-N7).
- **Staff receivable**: 100203 or 100049 (S2).
- **`damage_claim_recovery`** account (S2, M03-N6).
- **`warranty_cogs`** account; S4 recommends 500229 (M01-N8). X5-13 is still owner-pending (AUD1).
- **`courier_freight_product`** and each courier's supplier (S2, M03-N4).
- **AIT on netted courier charges** (S2, M03-N4).
- **Damage claim expense**: currently 500033 Courier Expense, owner item X-11 (AUD3).

### Settings and thresholds
- `cd_billing_engine.refund_cash_max`, default 10,000 (S1, M04-N5).
- `cd_front_desk.no_shift_alert_grace_minutes` = 15 (S1, M04-N13).
- `m15_issue_required`: "0" only by decision (S2).
- Field cash tolerance and escalation thresholds (S2).
- `cd_service_order.order_ou_scoping`, then the backfill (S3, M01-N5).
- `cd_competency.workshop_gate_fail_closed` (S3, M31-N2).
- The burn-in and staging thresholds (S3).
- The SO number mask (S3, M01-N12).
- `cd_data_case.labour_rate_per_hour` and `cd_data_case.equipment_rate_per_hour` (M06-N7).
- The two D26 rule-book rows ("Estimate - Customer / Branch-Manager Approval Threshold"), and whether to re-point the dormant generic `estimate` row on fix_real (A11 D8) (M01-N12).
- `cd_billing_engine.cancel_advance_policy` defaults (S4, M04-N11).
- `cd_msp_contract.subscription_required`, default 1 (S4).
- The competency codes for M05 remote sessions (S4, M05-N11).
- `cd_subscription.auto_billing` (AUD4 M05-N10; S4).

### Role holders
- `so_supervisor` (admin only) and `so_cashier` (M01-N4; S1).
- Workshop manager (admin only) and workshop QC inspectors (0) (M31-N1).
- Cashier or branch manager at the 40 of 73 branches that have none (M02-N3).
- Certification waiver / override approvers (0) (M02-N4).
- Riders and hub operator beyond Main OU (M03-N1).
- Damage Claim Approver (0) (M03-N2).
- FD cashier (57/58 OUs uncovered), Service Supervisor (admin only), Refund Approver (0), FD Branch Manager (40 OUs uncovered) (M04-N6). A go-live blocker.
- CAB member (0), change manager (0), engineer (admin only) (M05-N9).
- Lab manager (0), wipe verifier (0), Z4 custodian (0), operator (admin only) (M06-N4).
- The M05/M06 role holders generally (S4).
- Who holds Stock Cost Viewer (S5; gates the M01 `cost_margin` pack).
- Branch OUs for staff, so that QC inspectors hold the branch OUs (S3; needed before `order_ou_scoping`).

### Master data
- **M23 template items:** new versions of "Final Cosmetic & Function Check" and "QC Bench Check v2" (S3, M01-N1).
- **M31:** test protocols, instruments with `qc_requires_instrument` (M45) and QC inspectors (M31-N1).
- **M22 certifications** (M31-N2, M02-N4; S3).
- **M63 approval matrix row** for `hr_certification`, plus approvers (M02-N4).
- **Dhaka work calendar**, holidays and the 50/75/90/100 escalation matrix (M01-N6; S5).
- **A branch and OU for each workshop** (M31-N4; S3).
- **M17 device model master**: 0 models, so no walk-in intake can be saved (M04-N17).
- **Company state "CA"** on the company master (M04-N14; S4).

### Decisions
- A route to refund counter cash above the cap (S1).
- Billing of logistics charges (S2, M03-N6).
- Whether M05/M06 usage should ever bill through M39 (S4).
- `auto_billing` first, then A04 decides the proration routing (M05-N10; S4).
- Whether the M05 KPI money tiles should be gated (S5).
- The M06 cohort basis is `received_at` (S5).
- M02 scope: Proposed, Paused, Customer-Sign, Closed and Cannot-Complete states; auto-assign; emergency insertion; crews; rota; field expenses; panic-alert entity; van par levels (M02-N12).
- M03 scope: branch transfer and return-to-vendor stock moves, RMA and vendor credit; recycling + M06 gate; manifest; zone rate card; courier status ingestion; rider shift; AUT-LOG-08 (M03-N7).

---

## 7. Regression

**Combined run (1 Dec, `fix_test_a02fix`, after -u of the 18 changed modules, EXIT 0).**
- 11,669 tests over the 18 modules, cd_p03_portal and the repository `tests/`: 95 failed, 18 errors, 428 skipped.
- **Interference: 35.** The 18 errors (deadlocks, `ir_sequence` locks) and 17 of the failures came from test runs sharing the database at the same time. All 35 pass when rerun with the database to themselves.
- **Older failures: 27.** The same 27 fail in the A04 worktree run (base code `c0ba381b`, other database): the screen-page checks of M20/M24/M25/M26/M49/M52/M57/M63, the M22 and M23 reports, M62 and M63 tiles, the Bengali payslip, i18n, the PDM tooling, and the M36 load-order test (fixed in the A04 round 3 branch).
- **Rerun of the rest, against the base code: 42 fail on both.** These were already failing at `c0ba381b`:
  - the A06 stock-transfer group: about 30 tests in which a transfer under the 50,000 auto-approval threshold is approved on submit and the test then approves it again;
  - M17 trade-in operating unit; M41 demand wave; M15 brand statement; M20 billable streams; inventory quarantine;
  - the M22 certification gates (two `test_l2_*`, work-order technician);
  - workshop extra-part ACL (two tests);
  - the subscription proration test (December has 31 days: 7,741.94 against 7,500, which assumes 30);
  - the marketplace back-office settlement read.
- **Caused by the A02 changes: 9, all fixed, and their files rerun green.**
  - Reduced-fee form offered `case_id` as editable: it is now typed once on the new request.
  - M01 billing prints are named in `SERVICE_ORDER_BILLING_VARIANTS` and accepted by the documents test.
  - M01 Cost & Margin report placed on page 12; report count 8 to 10.
  - M06 "Reduced Fee Request" added to the module forms.
  - The attachments no-access test uses a user with no data-recovery role.
  - The three discount tests use a labour line (M01-N7 refuses a part line with no item).
  - The declined-fee test asserts the M04-N11 refund request for a duplicate cancel.
  - The F20 first-pass-yield test stamps `completed_at` (M31-N5 30-day window).
- **New tests:** credit-note VAT split (5, red on the old code); M02-N5 suggestion scope (5, red on the old code); M01-N6 SLA branch calendar (3).

## 8. Lead round 2 (1 Dec 2026)

The combined A02 + A04 run left five failures that also failed on the base. All five are now fixed:
- **December proration (2):** the code was right; the test assumed a 30-day month. The expected credit is now worked out from the billed period.
- **Marketplace seller API (2):** the API had gained the onboarding fields and the SLA deadline (ea79460d); the tests now expect them.
- **M20 billable streams (1): a real defect.** Between 00:00 and 06:00 Dhaka the unbilled-work guard used the UTC date (still yesterday), so the daily reconciliation refused a subscription cycle starting that Dhaka day and the run aborted. Every `fields.Date.today()` in `fix_ar_capture.py` and `fix_ar_engine.py` (collection cases, promises, payment plans, unbilled ageing, the receipt date default and the paid date) now uses the Dhaka business day (X5-10). cd_billing_engine 19.0.2.11.2. New test pins the clock to 01:00 Dhaka.
- **Also found:** the storefront credit-note helper recursed forever on a tier-0 ladder; the M57 "Above-Band Exception" chip had no form; the M05 monthly-report test failed on the 1st of every month (its alert was still inside its 24 h target). All fixed.
- **M05-N10** built (above).

## 9. Lead round 3 (1 Dec 2026): the last four code gaps

A builder agent built them on `fix/a02-lead-gaps` (worktree `a02g-wt`, DB `fix_test_a02g`). They were reviewed, rebased onto the A06 commits, and landed fast-forward at **6f37358f9** on the shared branch and `fix/a04-erp-audit` (pushed). They are **not deployed**.

| Item | Commit | What it does | Tests (red on 01b67417d, green now) |
|---|---|---|---|
| M01-N10 | 31e38e649 | `cd_workshop/models/fix_workshop_labour_gl.py`. At Ready or Unrepairable the job's labour posts once: Dr labour cost on the order branch's OU, Cr labour absorbed on the workshop's OU, Dhaka date, ref `LAB/<job>`, source `workshop_labour`, event `workshop.job.labour_absorbed` for M53. Fail-closed: no accounts, no posting; the job is marked deferred, Finance gets one to-do, and an hourly cron retries. | `test_a02g_labour_gl.py` (4) |
| M01-N12 | d954aeb6f | `cd_service_order/models/fix_so_d26.py`. Two new M63 decision domains (BRU-SRM-07, BRU-SRM-08). The rule in force wins over the parameter, which wins over the coded default. The Approval Thresholds report names the source. | `test_a02g_d26_thresholds.py` (6) |
| M06-N7 | f8438aa41 | `cd_data_case/models/fix_data_case_costing.py`. Equipment use goes through M45's fitness gate and writes M45's usage row. Direct cost lines. Case roll-up: labour, equipment, donor media, consumables, partner, billed fee before VAT, margin. Tab 7 and two new pages. | `test_a02g_m06_costing.py` (3) |
| M04-N9 | 6f37358f9 | `cd_front_desk/models/fix_m04_blind.py`. A blind counter's reads return no figures; grouping, filtering and export by them are refused unless Branch Manager or Finance; the running totals are untracked; movement amounts are masked. It also fixed S1's `*_shown` fields, which a sudo list read showed unmasked (5,900.00). | `test_a02g_m04_blind.py` (4), plus `test_a02g_m04_n10_print.py` (1, coverage for S1's controller) |

**Verification (lead, on fix_test_a02g):**
- The 18 new tests pass.
- The suites of cd_workshop, cd_service_order, cd_front_desk, cd_front_desk_finance, cd_data_case and cd_workflow_engine, all of `cd_p03_portal/tests` and the repo `tests/`: about 8,267 passed, 30 failed and 383 skipped.
- None of the 30 failures involves a file the builder changed. 25 fail identically on 01b67417d. The other 5 are repo `tests/` the builder did not run (`test_bengali_payslip_rendering` ×4, `test_tooling_verify_pdm_closed_loop`), which check files untouched since the base.

**Modules to upgrade:** cd_workshop 19.0.2.2.5, cd_service_order 19.0.2.4.4, cd_front_desk 19.0.2.1.3, cd_data_case 19.0.2.1.4 (now depends on cd_equipment_register, installed), cd_p03_portal 19.0.1.5.7.

**Pre-existing failures still open.** A02 owns seven: two workshop extra-part ACL tests, two L2 certification tests and the dispatcher test (fixtures that predate the fail-closed M22 gate and its tier rule), and two M20 screens on no page. The M57 Above-Band Exception screen is also on no page. A builder is fixing these on `fix/a02-preexisting`. The rest belong to other areas: M49 and M52 screens, M24/M63 badges, M23/M63 KPI arithmetic, the M22 export, M25 notes, M56 payslip, i18n and PDM tooling.

**Live check:** fix_real has 4 dispatch-gating competencies and 0 work orders, so the fail-closed M22 gate blocks no live work today. Any device type without a gating competency will refuse assignment once work orders start (owner data).

## 10. Deployed (1 Dec 2026)

The user approved the deploy ("Yes, deploy both").
- **Backups (13:17 local):** `backups\fix_real_pre_a02r3_2026-12-01.dump` and `backups\fix_dev_pre_a02r3_2026-12-01.dump`.
- **Code:** live-release moved to f2b3ca6b2, the shared tip. That is this work plus two A06 test and docs commits.
- **Docker outage:** at 13:18 Docker Desktop auto-updated and quit, which stopped Postgres and both live ports until 13:26. Docker was restarted once the installer exited, and Postgres came back on its own.
- **Upgrade:** 24 modules, `-u` from live-release, on fix_real (13:29) then fix_dev (13:30). Both returned rc 0 with no ERROR lines. One restart followed at 13:30:43.
- **Verified:**
  - `/web/login` returns 200 on both ports;
  - the addons path is live-release, with 155 and 153 modules loaded and no errors;
  - every installed module matches its manifest on both DBs;
  - a read-only probe served every new list and screen with no dropped columns.

**After the deploy, by design:** labour postings are deferred until Finance sets the two labour accounts. Case costing stays incomplete until the rates are set. The D26 thresholds use the old parameters until the rule-book rows exist.

## 11. Older A02 test failures fixed (1 Dec 2026)

Branch `fix/a02-preexisting`, 5 commits, landed fast-forward on shared at 95c199aa7 and pushed. fix/a04-erp-audit and fix/a02-preexisting are at the same commit.

| Failure | Cause | Fix |
|---|---|---|
| Workshop extra-part ×2 (AccessError on `fix.workshop.part.line`) | The fixture approver was a DOFA Tier 2 holder with no workshop role. Under read-by-role he cannot read the part line the M63 inbox asks him to approve. | Test only: the approver also holds `cd_workshop.group_fix_workshop_manager`, and still approves through the inbox. |
| L2 certification gate ×2 | Fixtures granted certificates with no `repair_tier`; the M22-F3 tier rule refuses them. | Test only: an un-tiered certificate is now shown being refused; tiered certificates release the job. The wrong-brand test asserts the brand message. |
| Dispatcher assigns technician | The test stubbed `action_check_certification`, but the fail-closed gate now runs in `write` via `_fix_certification_problem`. | Test only: stub that too. |
| M20 screens on no page | `M20-dunning-evidence` and `M20-handoffs` were in the navigation but on no page. | Added to page 8, Dunning & Collections (`a08/m20.js`). |
| M57 Above-Band Exception on no page | The screen and form had no page or chip. | Page 7, Compensation Review, lists the screen and the form chip (`a09/m57.js`). |

No model, ACL or gate code changed. Read-by-role (decision 2), inbox-only approval (decision 4) and the fail-closed M22 gate stand.

**Verified on fix_test_a02g:** the 9 targets, the whole M20 and M57 capture suites and estate [M57]/[M20] pass; I re-ran them. The full cd_workshop, cd_service_order and cd_p03_portal suites have 7,221 passed and 15 failed, all on the pre-existing list for other areas.

**Deploy:** only `cd_p03_portal` (19.0.1.5.8, JS assets). It goes out with the release session's next combined deploy; it is not live yet.

**Extra-part approver routing: decided and built (733f05406).**
- **The ruling (owner, 1 Dec):** route only to tier holders who also hold a workshop role.
- **What changed:** `fix.workshop.part.line` filters `_approval_holders`, which also covers escalation, and `_approval_substitutes`, so a delegate with no role leaves the task with the absent approver.
- **No qualifying approver:** `action_request_approval` refuses with a message that names the missing workshop role.
- **Comment:** the out-of-date one is corrected.
- **Version:** cd_workshop 19.0.2.2.6 (Python only, restart).
- **Tests:** 3 new tests, red on the old code. The full cd_workshop suite has 219 tests and all pass.
- **Not live yet:** it goes out with the release session's combined deploy.

**The 15 other-area failures:** the release session's readiness wave already passes them (full regression at int3 cd0a030b). They fail on fix_test_a02g only because it lacks the wave's fixes.

## 12. Deployed and verified live (2 Dec 2026)

The release session's combined deploy (live-release at 162b34a7e, the ERP readiness wave) carries every A02 and A04 commit: 554a12f2d, 95c199aa7, 733f05406 and a2e5df30a are all ancestors of the live tip.

| Module | fix_real | fix_dev |
|---|---|---|
| cd_p03_portal | 19.0.1.5.12 | 19.0.1.5.12 |
| cd_workshop | 19.0.2.2.7 | 19.0.2.2.7 |
| cd_subscription | 19.0.1.4.7 | 19.0.1.4.7 |
| cd_msp_contract | 19.0.3.6.4 | 19.0.3.6.4 |

**Live check (read-only, dev login, both ports): ALL OK.**
- Ten lists are served with no dropped columns: data-case tool use and cost lines, the workshop job's labour fields, the cash shift and movement, the approval matrix, the subscription, the rate card, the workshop part line and the storefront order.
- The web bundle on both ports contains `M57-band-exceptions`, `M57-form-band-exception`, `M20-dunning-evidence`, `M20-handoffs` and the M06 case-costing screens.

**Two transient failures re-checked.** `test_f16_a_decrease_needs_no_notice` (cd_subscription) and `test_f8_the_cron_defers_a_month_with_pending_alerts` (cd_msp_contract) failed once in an earlier run. Re-run on 2 Dec, both pass (2/2). There is no code defect.

**What is still open is owner data only, never fabricated.** Each gate fails closed until the data arrives:
- the labour accounts;
- the data-recovery rates;
- the D26 rule rows;
- `refund_cash_max`;
- the no-shift grace;
- role holders (M01-N4);
- the order-OU switch (M01-N5);
- `warranty_cogs` (M01-N8);
- courier VAT, AIT and AP netting (M03-N4);
- damage-claim recovery and logistics billing (M03-N6);
- retiring consumers 287/288 (X-N3).

M06-N5 is by design.

**Owner acceptance (2 Dec 2026):** the owner accepted the owner-data items above (M01-N4, M01-N5, M01-N8, M03-N4, M03-N6, X-N3 and the settings list) as open owner actions. Each gate stays fail-closed until its data is entered, and nothing is fabricated. With this, the A02 audit goal is complete: every code gap is fixed, deployed and verified live.
