# S5: A02 reports and KPIs (30 Nov 2026). VERIFIED

DB fix_test_a02f5. Every run below was outside both outages.

## Results
| Run | Tests | Passed | Failed | Skipped |
|---|---|---|---|---|
| New S5 tests, after fixes | 213 | 213 | 0 | 0 |
| Owned suites, baseline (tip, swapped in memory) | 831 | 736 | 7 | 88 |
| Owned suites, after S5 | 831 | 736 | 7 | 88 |

- The 7 failures are the same tests before and after, and belong to other streams: S1 m01_11; A09 export M22; S2 m02_11 and m03 f10; S3 three cd_service_order tests.
- The 88 skips are "no workflow-controlled fields", not "database unavailable".
- Mutation check: 18 re-introduced defects, all caught (31 tests went red, each for the intended reason).

## Built
- **New `controllers/a02/_scope.py`:** Dhaka period and company scope, `period_domain`, `scoped`, `scoped_count`.
- **Every A02 module** declares HISTORY_REPORTS, SNAPSHOT_REPORTS and NO_RECORD_REPORTS, and reads through `_scope`.

## Findings fixed
- **X-N1, X-N2:** Dhaka day bounds; every history pack honours the period, every snapshot pack is company-scoped.
- **M01-N11:** caps removed; the funnel counts orders; rework is period-bound and attributed.
- **M01-N10:** new packs `cost_margin` (gated to `group_stock_cost_viewer`) and `fault_pattern`.
- **M02-N9:** utilisation is on-site minutes ÷ calendar working minutes; declines come from the log; cash reconciliation uses `recon_date`.
- **M03-N8:** the COD report covers riders + couriers + outstanding; the COD KPI includes couriers; claims are period-bound.
- **M04-N16:** takings are dated by `confirmed_at`, exclude COD, and use the Dhaka today.
- **M05-N4 (pack part):** M05 packs are role-gated, and the export and email routes refuse before building (`pack_refusal`). The M06 pack is gated.
- **M05-N5, M06-N6, M31-N5:** periods and KPI formulas fixed.

## Needs from others
- **m01.js (S3):** screens `M01-rpt-costmargin` and `M01-rpt-faults` plus chips; `period:true` on M01-types, M01-sla-rep, M01-events.
- **`period:true` on the history screens:**
  - m02.js / m03.js (S2);
  - m04.js except M04-books (S1);
  - m31.js (S3);
  - m05.js / m06.js (lead): M05-sla, M05-rpt-patch, M05-rpt-security, M06-rpt-success, M06-rpt-cycle, M06-rpt-destruction.
- **Lead:** cd_p03_portal changed in controllers and tests only, so no `-u` is needed.

## Owner
- who holds Stock Cost Viewer;
- the Dhaka work calendar (shared with M01-N6);
- whether the M05 KPI money tiles should be gated;
- the M06 cohort basis is `received_at`.
