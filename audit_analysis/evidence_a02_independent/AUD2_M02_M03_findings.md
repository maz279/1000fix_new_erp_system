# A02-AUD2: M02 Field Service & Dispatch + M03 Service Logistics (30 Nov 2026)

**Counts:** 23 findings: P0 1, P1 6, P2 12, P3 4.

Scope of the evidence:
- Probes ran rolled back on fix_real_a02aud as real users; scripts and outputs are in `aud2_probes/` (p1..p5, run.cmd).
- Paths below are relative to `1000_fix_codebase/addons/`.

## M02
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M02-N1 | P0 | F | **A confirmed field-cash shortage is booked wrong and recovered twice.** A count of 0 against 1,725 held posts Dr 2001821 Payable-Salary / Cr 500902 Cash Shortage (an expense credited). The customer's AR is untouched, so the customer still looks unpaid. A later hand-in books another receipt while the payroll deduction stays. The orders stay "pending hand-over", so D20 blocks the technician for good. | p1 B; `fix_field_capture.py:1292-1322`; `cd_front_desk_finance/models/fix_cash_movement_posting.py:320-410` | Book Dr 100203 (employee) / Cr AR through a receipt on the orders. Mark the orders "short - staff receivable" so a later hand-in clears 100203 and raises no new receipt. Files: `_fix_book_shortage`, `_cdff_book_field_shortage_gl`, `action_accept_field_cash`, `_fix_overdue_cash_orders`. |
| M02-N2 | P1 (latent P0) | F/E | The FR-TRE-017 tie-out is inverted: it compares cash still held with receipts already in the drawer. It finds receipts through `fix.service.order.technician_id`, which field dispatch never sets, so today it never runs. When that field is set, an honest technician gets a false shortfall: Dr 100203 / Cr 100108. | p4 TRE; `cd_cash_position/models/fix_field_cash_recon_treasury.py:183-245,353-431` | Reconcile counted + accepted against collected. Find receipts through the field order (`cash_settlement_ref`). |
| M02-N3 | P1 | D | Field cash cannot be accepted at 40 of 73 branches (no cashier or branch manager on those OUs). | p5 | OWNER data. |
| M02-N4 | P1 | D | fix_real has 0 certifications, so every dispatch needs a waiver. There is no M63 matrix row for `hr_certification` and 0 override approvers, so every waiver routes to admin. | p1/p4/p3 | OWNER: approval matrix row + approvers, or load M22. |
| M02-N5 | P2 | A/D | The suggestion engine takes all 140 field users company-wide and ignores zone/skill. There are 0 roster slots and 0 van locations. Load counts all active jobs. All scores come out 0. | p4; `fix_field_order.py:2156-2304` | Restrict candidates to the order's branch/zone. Count load per Dhaka day. Add competency and van stock. |
| M02-N6 | P2 | D | `action_dispatch` is public, so an RPC call dispatches with no `fix.dispatch.decision` (BRU-FSM-04). | p4b; `fix_field_order.py:986`; `fix_field_order_certification.py:166` | Write the decision inside dispatch, or make it private. |
| M02-N7 | P2 | G | D20: no overdue alert for technicians (riders have `_cron_alert_overdue_cod`). AUT-FSM-10 is missing. | `cd_field_service/data/ir_cron.xml` | Add a cron over `_fix_overdue_cash_orders`. |
| M02-N8 | P2 | G | M17 listens for `field_order.completed`, but the event is published as `field.order.completed`. `field.workshop_transfer_requested` has no M31 consumer. | `cd_device_registry/data/fix_device_erp_data.xml:99`; `fix_field_capture.py:1035` | Fix the name; add an M31 consumer. |
| M02-N9 | P2 | H | Utilisation, dispatch performance, travel time and jobs per technician ignore the date range. The utilisation formula is wrong (KPI-012). Declines are read from the last reason, not the log. The cash reconciliation report filters on create_date. | `controllers/a02/m02.py:258,391,610,663,996` | Period scope; fix the formulas. |
| M02-N10 | P2 | F | A count above the outstanding cash (overage) is booked nowhere. A daily reconciliation is not enforced (BRU-FSM-07). | `fix_field_capture.py:1246-1322` | Book overage to 400303; alert or block on unreconciled days. |
| M02-N12 | P2 | A | States and entities missing: Proposed, Paused, Customer-Sign, Closed and Cannot-Complete states; auto-assign; emergency insertion; crews; rota; field expenses; panic-alert entity; van par levels. | [STATIC] | OWNER scope. |
| M02-N11 | P3 | B | The page 11 domain omits rocket and upay. | `static/src/a02/m02.js:98` | Add them. |
| M02-N13 | P3 | E | An unmapped product is fitted with no stock move, and its cost can be typed. `m15_issue_required` is unset. | `fix_field_order_part_m15.py:78` | Set the parameter; guard `unit_cost`. |
| M02-N14 | P3 | D | An on-site corporate_credit collection has no M33 credit check and is not booked. | `fix_field_order.py:1486-1551` | Refuse unless the customer has a credit account. |

## M03
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M03-N1 | P1 | D | Riders (2) and the hub operator (1) hold only Main OU, so 57 of 73 branches cannot work legs. | p3/p5 | OWNER data. |
| M03-N2 | P1 | D | Damage Claim Approver has 0 holders. | p3 | OWNER data. |
| M03-N3 | P1 | F/G | A rider COD "cash to branch" settlement posts Dr 100108 1,050 + Dr 100203 100 / Cr 100204 1,150 but touches no drawer or shift, and posts even with no open shift. | p3; `cd_cash_position/models/cod_settlement.py:810-860` | Post into the receiving branch's open shift, or allow only bank/MFS. |
| M03-N4 | P2 | F | D22 is not met: non-COD courier freight never reaches AP. Netted charges go to Dr 500033 with no input VAT or AIT. `charged_amount` is unused. | `courier_remittance.py:589-625` | Batch courier bills into M19 AP. |
| M03-N5 | P2 | D/E | The claim "cap" is only a tier escalation (Tier 4 approved 50,000 on a leg declared at 1,000). Claims are accepted on a draft leg. | p3 DMC/0005-6; `fix_damage_claim.py:236-249,436-468` | Hard cap at `_claim_ceiling` unless a CFO override; require custody to have started. |
| M03-N6 | P2 | G | `damage.claim.rider_recovery_requested`, `consignment.cod_collected` and `logistics.charge_calculated` have no consumer. Rider damage recovery books no receivable. | `fix_damage_claim.py:546` | Book the rider receivable (100203) via the handback. |
| M03-N7 | P2 | A | branch_transfer and return_to_vendor move no M15 stock and raise no RMA or vendor credit. No recycling + M06 gate. No manifest, zone rate card, courier status ingestion, rider shift or AUT-LOG-08. | [STATIC] | OWNER scope. |
| M03-N8 | P2 | H | The COD report lists rider settlements only (no outstanding COD, no courier remittances). The COD KPI omits couriers. The damage-claims report ignores the period. | `controllers/a02/m03.py:119-190,423,536` | Add both; add the period. |
| M03-N9 | P3 | G | Courier COD past `cod_cycle_days` is not monitored. | `fix_consignment_release.py:479` | Extend the cron. |

## Claims re-verified
**Hold:**
- Field cash acceptance raises an M20 receipt: Dr 100108 / Cr 100201.
- COD POD posts Dr 100204 / Cr AR, and the hand-back pays the invoice.
- The rider shortage is booked to 100203.
- D1: COD = the amount due.
- BRU-LOG-12 holds.
- The M22 dispatch gate requires a waiver.
- The GPS position is recorded at arrival.
- D19 gates are in place.
- Screen columns: 793 checked, none dropped.
- Parameters O1/O9/O10/D21 are as stated.

**Do not hold:**
- D20 shortage booking (M02-N1).
- D20 alerts (M02-N7).
- The workshop transfer reaching M31 (M02-N8).
- The claim cap (M03-N5).
- D22 AP bill (M03-N4).
- Dispatch is always logged (M02-N6).

## Cross-area
- **M04/M50:** rider COD bypasses the drawer (M03-N3); 100112 is missing.
- **M17:** wrong event name (M02-N8).
- **M31:** no transfer consumer (M02-N8).
- **M63/M22:** no waiver matrix row (M02-N4).
- **M50:** the FR-TRE-017 tie-out (M02-N2).
- **M16/M15:** return to vendor (M03-N7).
- **QMS:** QG-02 blocks Ready without the 'Final Cosmetic & Function Check' template.

## Measured facts
- 8 zones (division level); 61/152 branches have a zone.
- 0 geofences, rosters, certifications and van locations.
- 16,178 spare parts, all mapped.
- 0 field orders, consignments, COD settlements and claims.
- 0 logistics tariff rows.
- 3 couriers, each with an insurance cap of 100,000.

**Real holders (admin excluded):**

| Group | Holders |
|---|---|
| Dispatcher | 1 (58 OUs) |
| Field technician | 142 (98 on Main OU) |
| Rider | 2 (Main OU) |
| Hub operator | 1 (Main OU) |
| Logistics manager | 1 |
| Damage-claim approver | 0 |
| Cashier | 1 (Main OU) |
| Branch manager | 42 |
| Finance manager | 3 |
| Waiver approver | 0 |

**Parameters:**
- acceptance timeout 15 min;
- hand-in deadline 1 business day;
- D19 limits: 6 jobs, 8/10 h;
- `m15_issue_required` unset;
- `rider_shortage` and `cheque_returned` both → 100203.
