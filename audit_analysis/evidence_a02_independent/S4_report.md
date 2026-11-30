# S4: postings, M05 and M06 (30 Nov – 1 Dec 2026). VERIFIED (see the verification section at the end)

**Status:** nothing here is proven yet. The live/test Postgres on 5433 went into crash recovery after Docker's engine stopped at 09:11:50 UTC (17:11 local), during S4's slot.
- The baseline was invalid: 1,270 of 1,388 tests were skipped because the database was unavailable.
- `-u` exited with code 1, and the after-run was invalid too.
- To rerun: `%TEMP%\a02aud\S4\cycle.ps1 -baseline -upgrade -tag after2`. The baseline uses a `git archive` of c0ba381b in `%TEMP%\a02aud\S4\base`.

## Built (paths under addons/)
- **M05-N4 (P0)**
  - `cd_msp_contract` ACL: base users lose read on contract, remote session, SLA credit, service report and amendment. CAB, change manager, credit approver, engineer and contract manager get read.
  - `recording_url` is restricted to `groups=base.group_system`. The logged `action_open_recording` reads it as sudo after `check_access`, and so does `action_end`.
- **M05-N1/N3** (`fix_msp_a02_independent.py`)
  - An MSP layer may sit only on a contract with `billing_engine=subscription`, and a fix.contract constraint stops that contract leaving M39.
  - Entitlement is refused when the contract has no live subscription, more than one (D8), or a closed service gate.
  - New switch `cd_msp_contract.subscription_required`, default 1. Legacy fixtures set it to 0.
- **M05-N2:** `cd_subscription` `consume_contract_activated` bills the MSP `monthly_value`, and go-live refuses a mismatch. No manifest bump.
- **M05-N6:** a single client e-mail carrying the month's figures; the M27 consumer stands down.
- **M05-N7:** the approver cannot also apply the SLA credit.
- **M05-N8:** the overage invoice is dated on the Dhaka day it is raised.
- **M05-N10:** proration derives the cycle from `next_invoice_date`; credits are DOFA-routed.
- **M05-N11:** `specialist_competency_code` plus an M22 certification gate on starting a remote session. Fail-closed; an empty code means no gate.
- **M06-N1 (D18)** (`fix_data_case_a02_independent.py`)
  - A partial recovery under NDNF bills the donor fee only until the fee is decided, and hand-over is blocked until then.
  - New `action_confirm_target_data`.
  - New M63-routed `fix.data.fee.reduction`: the approver enters the reduced figure, with segregation of duties.
  - Publishes `data_case.fee_decided`, consumed by `cd_settlement_ext`.
  - Manifests: cd_data_case 19.0.2.1.3, cd_settlement_ext 19.0.0.4.3.
- **M06-N2:** the case gets `branch_id` and its OU from the branch. Billing refuses a case with no OU and passes the branch.
- **M06-N3:** the wipe-log attachment of a verified certificate cannot be rewritten or deleted.
- **M06-N5:** backup plan/run/test are read-only for base users. Wipe requests stay open to other desks by design.
- **M06-N7:** the quote SMS states the fee, donor fee, VAT (M51) and total.
- **M01-N8 / M04-N12**
  - AR role `parts_revenue`, falling back to `cd_front_desk_finance.account_code.parts_revenue` (400102). `_revenue_split` is pro rata and mirrored on cancel and credit note.
  - `cd_inventory` role `warranty_cogs`, no default (recommend 500229).
- **M01-N9:** the COGS line takes the order branch's OU and branch.
- **M04-N11:** cancelling settles unapplied advances per `cd_billing_engine.cancel_advance_policy` (JSON).
- **M04-N14:** `date_due` equals `invoice_date` when the invoice is paid in full. New `_fix_print_payment_rows()`.
- **X-N3:** retire consumers 287/288 to avoid double-billing the overage. The two unconsumed events are audit-only.

## New tests (not run)
- `cd_msp_contract/tests/test_a02_independent_s4_m05.py`
- `cd_data_case/tests/test_a02_independent_s4_m06.py`
- `cd_settlement_ext/tests/test_a02_independent_s4_settlement.py`
- `cd_billing_engine/tests/test_a02_independent_s4_ar.py`
- `cd_inventory/tests/test_a02_independent_s4_cogs.py`

## Needs from the lead
1. `cd_p03_portal` `test_m08_submodule_capture` (`sla_credit_reports_name_the_amc`): set `billing_engine="subscription"` before creating the MSP.
2. M06 P03:
   - the case action `action_confirm_target_data`;
   - a `fix.data.fee.reduction` surface with request, recall and `action_set_reduced_fee` (kwarg `amount`);
   - writable `case_id` and `reason`.
3. `m05.js`: drop the `recording_url` form field.
4. `cd_doc_suite` `fix_doc_print._fix_print_payload`: append the `_fix_print_payment_rows()` rows after "Paid".
5. Deactivate `cd_subscription.consumer_r2_usage_msp` and `consumer_r2_usage_data` (noupdate records).

## OWNER
- the `cancel_advance_policy` defaults;
- the `warranty_cogs` account;
- `subscription_required`;
- the competency codes;
- the company state "CA";
- the M05/M06 role holders;
- whether M05/M06 usage should ever bill through M39.


---
# Verification (1 Dec, DB fix_test_a02f4)
Every counted run started after the 19:28 recovery, with `pg_isready` checked first; there are no "database unavailable" skips. The 89–90 skips are design skips. `-u cd_msp_contract,cd_data_case,cd_settlement_ext` exited 0.

**Baseline caveat:** the baseline is tip code run on a DB that already carries S4's ACL and data rows.

## Counts
| Run | Pass / fail / skip |
|---|---|
| Baseline (tip) | 1288 / 11 / 89 |
| after3 (with the new tests) | 1312 / 16 / 90 |
| Final new S4 tests | 28 / 0 / 1 (the N11 skip needs an M22 row) |
| Repo `tests/` touching these modules | 19 / 0 |

Fixes after after3 were re-run in after5, after6 and after7, all green.

## Reds
**Already red at tip:**
- `test_back_office_reads_any_seller`
- `test_a_suspension_is_not_back_billed_on_resume`
- two `test_a06_erp_ledger` transfer tests

**Lead fixes needed (cd_p03_portal):**
- `test_p03_attachments`: the fixture clerk needs `cd_data_case.group_data_recovery_operator`.
- `test_m08_submodule_capture` SLA test: set `billing_engine="subscription"` before the MSP layer is created.

**Raised by S2's custody rule:** `cd_settlement_ext` `test_a02_p1p2::test_a_forged_claim_event_is_refused` (lead).

## Mutations: 6 of 6 killed
M05-N4 ACL, M05-N4 `recording_url`, M05-N1, M06-N1, M04-N11, M01-N8.

## Changes since the unverified report
- **D18 defect fixed:** `fix.data.fee.reduction.create` now returns the records without the guard token. The test asserts that a decided reduction refuses a write.
- **M05-N10 BACKED OUT, open again:** proration on an unbilled cycle re-routed approvals and broke the A04 f16 tests and the M53 price-change test. `fix_subscription_ops.py` is back to tip. OWNER decides auto_billing first, then A04 decides the routing.
- **Legacy fixtures updated:**
  - N7: an applier other than the approver;
  - N4: `recording_url` read via sudo;
  - N2: the onboarding fee;
  - N3: the W5 assertion.
