# S2: field service and logistics (30 Nov 2026). VERIFIED hand-back
DB `fix_test_a02f2`. Runs hit by the outages (17:10–17:28 and 19:15–19:28) were discarded and repeated. Logs are in `%TEMP%\a02aud\S2\`.

## Findings
| Finding | Status | What changed |
|---|---|---|
| M02-N1 (P0) | FIXED | A shortage is spread over the technician's cash jobs, oldest first. Each job gets an AR receipt: Dr staff receivable 100203 (technician partner) / Cr AR (customer). Nothing goes to an expense; 500902 and 2001821 stay at 0. A new state `short_staff` takes the job off the D20 block. A late hand-in posts Dr drawer / Cr 100203 with no new receipt. Payroll recovery is Dr payroll / Cr 100203, after which the jobs are marked recovered. A shortage is not counted again the next day. The old expense path raises. |
| M02-N2 | FIXED | The tie-out is counted + receipts − cash due. Receipts are found through the field order reference. The treasury no longer posts its own entry. |
| M02-N6 | FIXED | A direct `action_dispatch` logs a `fix.dispatch.decision`. An override without a reason is recorded as "other" and published, not refused. |
| M02-N7 | FIXED | Daily cron `ir_cron_field_cash_overdue_alert`. |
| M02-N8 | PARTLY FIXED | The consumer `event_type` is now `field.order.completed`. The M31 transfer consumer already existed (S3). The lead must rename the key and add a migration (see Lead to-do). |
| M02-N10 | FIXED | `overage_amount` and `action_accept_overage` (SoD) post Dr drawer / Cr 400303. Days with cash jobs but no confirmed recon are alerted. |
| M02-N11 | FIXED | m02.js page 11 includes rocket and upay. |
| M02-N13 | FIXED | `m15_issue_required` fails closed. `unit_cost` is guarded at the stock cost. |
| M02-N14 | FIXED | An on-site `corporate_credit` collection needs a credit release or a valid M33 credit profile with room. |
| M03-N4 | SMALLEST MECHANISM | `fix.courier.partner.vendor_id` and `action_bill_freight` raise a draft non-PO vendor bill per courier, fail-closed. Netted COD charges still post Dr 500033 with no VAT, AIT or AP (owner decision). |
| M03-N5 | FIXED | No claim before custody starts. A hard cap at `_claim_ceiling`, unless a Tier 4 holder who is not the creator records `action_override_ceiling`. |
| M03-N6 | PARTLY FIXED | A rider-liable settlement posts Dr 100203 / Cr `damage_claim_recovery`. That account is not set (OWNER), so the posting is deferred with a to-do. `logistics.charge_calculated` is a revenue gap: logistics charges are never billed (OWNER). |
| M03-N9 | FIXED | Courier COD past `cod_cycle_days` is alerted. |

## Manifests
- cd_field_service 19.0.2.1.3
- cd_consignment 19.0.2.2.2
- cd_cash_position: changed by S2 as well as S1 (S1 bumped it to 19.0.1.7.2)
- cd_front_desk_finance, cd_device_registry (event name only)
- cd_p03_portal: m02.js and m03.js (`period: true` on all M02 screens and M03 reports), and `writable.py` (`vendor_id`)

## Suites
- **Baseline:** 545 tests, 0 failures, 39 errors. The 39 errors were S2's own temporary m02.js quote typo on disk; every Python test passed.
- **After:** 569 tests, 10 failures. The 6 in S2's modules are fixed and those files are green on rerun (89/1 fixed, then 38/0 and 23/0). The full set has **not** been re-run after the last fixes.
- **Still red, outside S2:**
  - the declined-fee test (pre-existing);
  - S1's `test_n2` (a cashier AccessError on `fix.counter.sale`; likely f2 has no S1 ACL upgrade, to re-check at integration);
  - two `test_m03_bidirectional_audit` tests that claim against a draft leg (fix below).
- **Mutations**, each red: the D20 state filter, the inverted tie-out, the cap bypass.

## Lead to-do from S2
1. **Surfaces and buttons together:**
   - `m02.py` `fix.field.cash.recon` actions get `action_accept_overage`; the M02-field-cash button is states `['confirmed']`.
   - `m03.py` `fix.damage.claim` gets `action_override_ceiling` (ask, kwarg `override`, states `['open']`) and `action_book_rider_recovery` (states `['settled']`).
   - `fix.courier.partner` gets `action_bill_freight`, with a button on M03-couriers.
2. **`test_m03_bidirectional_audit`:** add `rec.write({"state": "in_transit"})` after `rec = leg()` in the two tests.
3. **cd_device_registry:**
   - rename the `_ACTIVITY_EVENTS` key `"field_order.completed"` to `"field.order.completed"` (`fix_device_erp.py` around line 702);
   - add a post-migrate that sets the consumer record `consumer_field_order_completed_device` `event_type` (it is noupdate);
   - bump the manifest.
4. **Optional, S4:** a `fix.ar.receipt._fix_debit_partner()` hook to replace S2's context-scoped `account.move.create` hook.

## OWNER
- 100203 versus 100049 for the staff receivable.
- `damage_claim_recovery` account.
- `courier_freight_product` and each courier's supplier.
- `m15_issue_required` = "0" only by decision.
- Field cash tolerance and escalation thresholds.
- AIT on netted courier charges.
- Billing of logistics charges.

## Lead status (30 Nov)
- **To-do 1: APPLIED.**
  - `m02.py` recon actions include `action_accept_overage`, and the M02-field-cash button was added.
  - `m03.py` claim actions include `action_override_ceiling` and `action_book_rider_recovery`; the courier actions are `{action_bill_freight}`.
  - The m03.js buttons were added, and both JS files pass `node --check`.
- **To-do 2: APPLIED.** `rec.write({"state": "in_transit"})` was added in the two tests.
- **To-do 3: APPLIED.**
  - The `_ACTIVITY_EVENTS` key was renamed.
  - cd_device_registry is now 19.0.1.2.2, with a new `migrations/19.0.1.2.2/post-migrate.py` that renames the noupdate consumer row through `ir_model_data`.
- **Not yet tested:** all of the above waits for the full regression at integration.
