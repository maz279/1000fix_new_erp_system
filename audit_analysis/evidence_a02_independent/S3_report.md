# S3: order and workshop flow (30 Nov – 1 Dec 2026). VERIFIED hand-back (with caveats)
DB `fix_test_a02f3`. The end-to-end probe was rolled back on fix_real_a02aud (`%TEMP%\a02aud\S3\p05_after.py` and `.out.txt`).

## Headline (M01-N1 / M31-N1)
P03 and bench QC now write a checklist that QG-02 accepts.
- **With the live templates (0 items):** Ready is refused with an OWNER message that names the Quality Manager's next step.
- **After a probe v2.0 with 2 items:**
  - QC Pending opens the inspection with the items;
  - the real inspector (adnan.mahmood) completes it and the order goes to Ready;
  - the agent takes payment and the OTP and delivers it.
- **Decision:** an item-less published template **blocks**. FR-QMS-011 already refuses to publish one, and fix_real has 0 orders.

## Suites
- **The baseline is not usable:** the swap to HEAD failed silently (`bash` resolved to WSL), and one run was cut by the outage.
- **What stands in for it:**
  - The 6 failures that remain after the changes also fail on HEAD, run separately:
    - `test_work_order_technician_is_a_dispatchers`;
    - two `test_an_extra_part_*`;
    - `test_f20_first_pass_yield…`;
    - two `test_l2_*` certification tests.
  - The 25 new tests run on HEAD code: 22 red. The other 3 are 2 regression guards and N12, whose DB sequence was already migrated.
- **After:** 678 tests, 8 failures: the 6 above, plus 2 of S3's own, both fixed.
- **Final** (cd_qms_process + cd_service_order + the new M31 file + the p03 whitelist): 481 tests, 1 fail (`test_work_order_technician_is_a_dispatchers`, pre-existing), 1 skip.
- The full cd_workshop suite has **not** been re-run after the final fixes; it is covered by the lead's full regression.

## Fixed
| Finding | What changed |
|---|---|
| M01-N1 / M31-N1 | Resolver, template stamping, the gate following the newest published version, locked items, the full-items rule, the inspection opened at QC Pending, the bench path through `_m31_record_order_qc`. P03 gets an m01.js item grid, `item_ids` in writable.py, and an m31 note. |
| M01-N2 | Ready is refused while a live workshop job is open. The delivered consumer gives the manager a to-do. |
| M01-N3 | Warranty photos are required at delivery. The OEM claim is raised at delivery, and at close idempotently. |
| M01-N5 | Built behind the OWNER switch `cd_service_order.order_ou_scoping`, default **off**. 0 of the 126 QC inspectors hold the Shewrapara OU, so switching it on would wedge Ready. A backfill and the depot rules are ready. |
| M01-N7 | A service-order estimate's stock lines must name their product. |
| M01-N10 | Cost and margin fields, visible to supervisors and approvers only. Labour reaching M53/GL is **not built**. |
| M01-N12 | The SO sequence is `no_gap`; migration 19.0.2.4.2 keeps the next number. The mask is OWNER. |
| M31-N2 | L1 is gated where a competency covers the device. The switch `cd_competency.workshop_gate_fail_closed` (OWNER) applies to all levels. |
| M31-N3 | 3 crons: the burn-in escalation (60 min), the staging alert (24 h) and the storage prompt. |
| M31-N4 | A job takes its workshop's OU, else the workshop branch's OU. |
| M02-N8 | `consume_field_workshop_transfer` consumer. |
| S1 cross-finding | `_fix_record_settlement` refuses a payment while an unverified settled claim exists, except the M20 receipt with the same reference. |
| S5 request | M01-rpt-costmargin and M01-rpt-faults screens; `period: true` on the requested M01 and M31 screens. |

## New tests
- `cd_qms_process/tests/test_a02aud1_qg02.py`
- `cd_workshop/tests/test_a02aud1_m31.py`
- `cd_service_order/tests/test_a02aud1_m01.py`
- 5 existing test files updated.

## Deploy
- `-u cd_service_order,cd_workshop,cd_qms_process`.
- cd_service_order 19.0.2.4.2 (migration) and cd_workshop 19.0.2.2.4. cd_qms_process is not bumped (no fields).
- cd_p03_portal must be bumped by the lead.

## OWNER
- M23 template items: new versions of "Final Cosmetic & Function Check" and "QC Bench Check v2".
- Branch OUs for staff, then `order_ou_scoping` and the backfill.
- A branch and OU for each workshop.
- M22 certifications and `workshop_gate_fail_closed`.
- The burn-in and staging thresholds.
- The SO number mask.
