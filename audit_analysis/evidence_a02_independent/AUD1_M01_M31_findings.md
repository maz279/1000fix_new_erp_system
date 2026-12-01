# A02-AUD1: M01 Service Order + M31 Workshop (30 Nov 2026, tip c0ba381b)

**Counts:** 18 findings: P0 0, P1 5, P2 9, P3 4.

**Headline:** on fix_real_a02aud, no service order reaches Ready from a P03 screen, and a depot repair cannot pass workshop QC. The 22 Nov 18/18 walks no longer hold.

Scope of the evidence:
- Probes ran rolled back, as real users where possible; scripts and outputs are in `aud1_probes/` (p01..p09).
- Paths below are relative to `1000_fix_codebase/addons/`.

## M01
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M01-N1 | P1 | C/G | **Ready is unreachable from P03.** M23 gate QG-02 needs a passed checklist on template "Final Cosmetic & Function Check", and no P03 path makes one: (1) the P03 QC checklist never gets a `template_id`, and `template_id` is not in `writable.py`; (2) an empty checklist resolves QG-01's template first; (3) all 3 published templates have 0 items, so "at least one item" fails. Only an ORM call with an explicit `template_id` and items passes. | p05; `cd_qms_process/models/fix_qms_qc_chain.py:149-163,216-236,258-283` | The resolver prefers the GATE_QC gate's template for release checklists, and a stage checklist adopts it. Seed the template items (OWNER/M23 data, or a minimal seed). The M31 bridge stamps the template. Files: `fix_qms_qc_chain.py`, `cd_service_order/models/fix_qc_checklist.py`, `writable.py`. Cross-area: M23 (A10, 22 Nov). |
| M01-N2 | P1 | C | A depot repair can be delivered and closed while its workshop job is still `in_repair`; workshop QC, burn-in and release are skipped. `consume_service_order_delivered` closes only ready/released jobs, so the bench stays occupied. | p06; `cd_workshop/models/fix_workshop_a02r2.py:385-387` | The cd_workshop bridge extends `_check_qc_gate` / ready: refuse while a live job is not ready/released/delivered/cancelled/unrepairable. The consumer alerts on jobs it cannot close. |
| M01-N3 | P1 | C/G | A warranty order delivered without photos can never close (the photos are in `_FROZEN_WHEN_DONE`), so the M09 claim is never raised. The claim is raised only at close (AUT-SRM-07 says at delivery). | p07; `fix_service_order.py:167-181,1368-1395,2428-2433` | Require the warranty photos in `_check_delivery_evidence`. Raise the claim at delivery. |
| M01-N4 | P1 | D | `group_so_supervisor` = admin only; `so_cashier` = 1 real user. The cashier cannot read `fix.branch` or create `fix.cash.shift`. | p01/p05/p06 | OWNER holders. Code: give the cashier group read on `fix.branch` and create on `fix.cash.shift` (cd_front_desk security). |
| M01-N5 | P2 | I | `fix.service.order.operating_unit_id` is never set, so the OU rule passes everything. A Main-OU technician edited a Shewrapara order. Estimates and jobs behave the same. | p03/p05 | Set the OU from `branch_id.operating_unit_id` at create and transfer, and backfill. Same for estimate and job. |
| M01-N6 | P2 | E | SLA runs 24/7: the default policy has no calendar, and there are 0 working calendars, 0 SLA items and 0 escalation rules. | p03; `fix_sla_instance.py:290-300,398-402` | OWNER data (Dhaka calendar, holidays, 50/75/90/100 matrix). Code: `_effective_calendar` falls back to the branch calendar. |
| M01-N7 | P2 | E | Estimate lines with no product skip the floor (a part at BDT 1 accepted). | p03; `fix_estimate.py:1139-1176` | Require `product_id` on part/accessory/finished-goods lines, or route them through a below-floor approval. |
| M01-N8 | P2 | F | Parts on the delivery invoice go to 400100, not 400102. Warranty-job parts post 600002 instead of 500229, and no 400110 claim income is booked. | p06/p07 | Billing engine: invoice line account by `line_type`. Stock posting role by warranty status (X5-13 still owner-pending). |
| M01-N9 | P2 | F | Consumption COGS carries the stock location's OU (Main/HO); revenue carries the order branch. Branch margins are wrong. | p04/p06 | `fix_stock_posting._fix_dims` uses the job's order-branch OU. |
| M01-N10 | P2 | A | No order cost or margin roll-up (FR-SRM-033/078). Reports "Service order cost & margin" and "Fault pattern" are missing. Workshop labour cost never reaches M53/GL. | p06; `m01.py:855-866` | Computed `total_cost`/`margin`; add the reports; emit repair cost. |
| M01-N11 | P3 | H | Reports still capped: SLA 1,000 (`m01.py:526,545`), TAT 1,000 (`:664`), uncollected 300 (`:705`). The funnel ignores the period and counts superseded versions. Rework has no period or attribution. | [STATIC] | Period + `read_group`. |
| M01-N12 | P3 | A | `SO` numbering is a plain standard sequence with no mask (FR-SRM-002). On Hold/Invoiced/... are flags. D26 thresholds come from config, not M63. | p01 | `no_gap` sequence + mask; read the thresholds from M63. |

## M31
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M31-N1 | P1 | C | No real user can pass workshop QC: 0 test protocols, 0 instruments with `qc_requires_instrument=True`, 0 QC inspectors, manager admin only. Even as superuser, `_m31_record_order_qc` writes a checklist with no template, so QG-02 blocks Ready. | p03/p04; `fix_workshop_job.py:1261-1373`; `fix_workshop_a02r2.py:412-420` | OWNER data. Code: `_m31_record_order_qc` stamps the QC gate's template. |
| M31-N2 | P2 | D | L1 jobs are never certification-gated, and `fail_closed` is off (BRU-WSR-02). | `fix_workshop_job.py:1207-1250` | Gate every level; `fail_closed` per the owner. |
| M31-N3 | P2 | A/G | No cron for the burn-in evaluator (AUT-WSR-07), the outgoing staging alert (AUT-WSR-10) or the shift-close storage prompt (AUT-WSR-12). | ir_cron | Add the crons. |
| M31-N4 | P2 | I | The 3 workshops have no branch or OU, so jobs are unscoped. | p01/p03 | A workshop OU; the job inherits it plus the order branch. |
| M31-N5 | P3 | H | KPIs are all-time; `avg_bench_days` includes queue time; `internal_rework` is a count, not a rate. | `m31.py:265-314` | Period; stage-log bench time; a rate. |

## Claims re-verified
**Hold:**
- X1: the invoice OU falls back to the branch.
- X2/X-01b: receipts post 100108/100111 → 100201.
- X-03: invoice at delivery, VAT 15%; the estimate VAT equals the invoice VAT.
- BRU-SRM-07 and the preparer SoD hold.
- M11-F1 holds on product lines.
- M31-F12/F14/O11/O6 hold.
- M01-F11: a cancel returns the part and reverses the GL.
- 0 dropped P03 columns (898 refs).
- No guarded field is writable.
- The bench guard holds; the delivery OTP/evidence gate holds.

**Do not hold now:**
- Bench QC → Ready and the 18/18 walk (M01-N1, M31-N1).
- R-W8 SLA business hours: no calendar exists (M01-N6).
- X5-17 no caps.
- D6 post-repair cancel: the supervisor is admin only.

## Cross-area
- **M23:** the QG-02 resolver and templates (M01-N1).
- **A06 stock posting:** the COGS dimension (M01-N9) and warranty parts to COGS (M01-N8).
- **G billing engine:** the parts revenue account (M01-N8).
- **M45:** 0 instruments.
- **M04:** the cashier group ACL (M01-N4).
- **M22:** 0 certifications.
- **M09:** the claim is never raised (M01-N3).
- **M11 [STATIC]:** the `check_sale_price` cleared token is keyed (product, channel, price), not by line (`fix_price_service.py` ~660-675).

## Measured facts
- 342 internal users; 73 branches each with an OU; 0 orders, jobs and AR invoices.
- `SO` next 941 (standard).

**Holders:**

| Group | Holders |
|---|---|
| `so_cashier` | 2 |
| `so_commercial_approver` | 2 |
| `so_qc_inspector` | 126 |
| `so_supervisor` | admin only |
| `workshop_manager` | admin only |
| `workshop_qc_inspector` | 0 |
| `workshop_user` | 142 |
| `dofa_tier_2` | 49 |
| `warranty_claims_officer` | admin only |

**Master data:**
- 3 workshops with no branch/OU; 7 benches.
- 1 SLA policy with no calendar.
- 0 rate cards, 4 price floors, 0 protocols, 0 equipment, 0 certifications, 0 device models.
- QG-01/QG-02 are active and blocking; the 3 templates have 0 items.
- `qc_requires_instrument` = True; `estimate_validity_days` = 15.
