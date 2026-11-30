# A02-AUD4: M05, M06 and the A02-wide reports / security / events sweep (30 Nov 2026)

**Counts:** 21 findings: P0 1, P1 5, P2 11, P3 4.

Scope of the evidence:
- Probes ran rolled back on fix_real_a02aud; scripts and outputs are in `aud4_probes/` (p1..p8).
- Paths below are relative to `1000_fix_codebase/addons/`.

## M05
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M05-N4 | P0 | I | Any internal user can read M05 commercial data, including MSP fees and `fix.remote.session.recording_url`. That bypasses BRU-RMS-12, which requires the link to be shown and logged. The same user can download the M05 billing-reconciliation pack and email it, because the M05 packs are sudo + company fence only and the M29 gate returns None for M05/M06. | p5; `cd_msp_contract/security/ir.model.access.csv`; `controllers/a02/m05.py:334-941`; `p03_generic_api.py:265-277` | Drop the `base.group_user` read on contract, SLA credit, remote session, amendment and service report, or put `groups=` on `recording_url`. Add a role gate to the M05 packs, like `_require_data_operator` in `m06.py:289`. |
| M05-N1 | P1 | F/A | An MSP contract can sit on a C10 walker (`amc`) contract and go `in_service` with 0 subscriptions. The walker then bills 23,000/period against M05 terms of 10,000/month, and the reconciliation report misses the walker invoices. D8 is checked only in the optional onboarding go-live. | p1; `fix_msp_a02r2.py:557-576`; `fix_a04_r2_subscription.py:565-568` | Constrain `contract_id` to `billing_engine='subscription'`. Require one live subscription before `in_service`. Reconciliation reads C10 invoices. |
| M05-N2 | P1 | F | The auto-created M39 subscription bills the contract's annual value / 12 (20,000) instead of the M05 fee (10,000), with no sync. | p1; `cd_subscription/models/fix_a04_r2_subscription.py:509-557` | Take `recurring_amount` from `fix.msp.contract.monthly_value`. Go-live refuses a mismatch. |
| M05-N9 | P1 | D | CAB member 0, change manager 0, engineer admin only. | p1 | OWNER role data. |
| M05-N3 | P2 | D | A suspended M39 subscription leaves M05 entitled: alert ticketing, sessions and consent continue. | p2; `fix_msp_lifecycle.py:89-119` | `_msp_entitlement_denial` reads `fix.subscription.service_gate`. |
| M05-N5 | P2 | H | `sla_by_client`, `patch_compliance` and `security_posture` ignore the period. The period helper uses the user's timezone. | p5; `m05.py:334,496,763,221-233` | Shared scope (X-N2). |
| M05-N6 | P2 | G | `msp.service_report_published` has consumers in M05 (id 210) and M27 (id 205), so the client gets 2 emails. The M05 email says "ask for the PDF". | p6; `cd_msp_contract/data/fix_event_consumers.xml:33-40`; `cd_contact_centre/models/fix_a02r2_notifications.py:198` | Deactivate one. |
| M05-N8 | P2 | F | The overage invoice is dated the 1st of the service month (2026-10-01), which may fall in a closed VAT period. Amount correct. | p6; `cd_settlement_ext/models/fix_a02_handback.py:740-771` | Date it at issue or period end. |
| M05-N10 | P2 | G (M39) | An uplift prorates to 0 when no charge covers the date. `cd_subscription.auto_billing` is unset on fix_real, so `next_invoice_date` never moves. | p6; `cd_subscription/models/fix_subscription_ops.py:461-489` | Prorate against the cycle derived from `next_invoice_date`. OWNER: decide the auto_billing switch. |
| M05-N7 | P3 | D | The SLA credit approver can also apply it. | p2; `fix_msp_engines.py:1194-1224` | `require_no_overlap(approved_by_id)` in `action_apply`. |
| M05-N11 | P3 | A | M22 engineer certification is missing. `msp.usage_reported` is never published, yet M39 consumer 287 waits for it. | grep | Build the gate, or retire the consumer. |

## M06
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| M06-N1 | P1 | E/F | D18 (partial recovery) is not built. A partial attempt invoiced the full 15,000 + 2,000 donor fee, and there is no target-data confirmation. | p3; `cd_data_case/models/fix_data_case_secure.py:664-763` | Target-data confirmation in `action_handover`. A lab-manager reduced fee via M63, which `_data_billable` uses. |
| M06-N4 | P1 | D | Lab manager 0, wipe verifier 0, Z4 custodian 0, operator admin only. D17 auto-purge never runs. | p1 | OWNER role data. |
| M06-N2 | P2 | F | A data case has no OU, so its invoice falls to "Main Operating Unit" and its lines carry no OU. | p3; `cd_settlement_ext/models/fix_a02_data_billing.py:73-80` | Default and require the case OU from the intake branch. |
| M06-N3 | P2 | C/I | The wipe-log attachment bytes can be rewritten after the certificate is verified; only the link is frozen. | p3 | Block `ir.attachment` writes on evidence bound to a verified certificate. |
| M06-N5 | P2 | I | Any internal user can create wipe requests, backup plans, runs and tests. | p5; `cd_data_case/security/ir.model.access.csv` | Restrict to the M06 roles. |
| M06-N6 | P2 | H | `recovery_success_by_specialism`, `case_cycle_time` and `destruction_purge_audit` ignore the period. | `m06.py:311,350,479` | Add the period. |
| M06-N7 | P3 | A | FR-DTS-026 (M45 tool link) and FR-DTS-030 (case costing) are missing. The M27 quote SMS omits VAT and the donor fee. | grep; `fix_a02r2_notifications.py:233-243` | Build or defer. |

## A02-wide
| id | sev | cat | finding | evidence | proposed fix |
|---|---|---|---|---|---|
| X-N1 | P2 | H | M01 channel intake ends the period with `date_to + " 23:59:59"` in UTC, so an order from 02:30 Dhaka is counted on two days. | p5; `controllers/a02/m01.py:389-392` | Use `_period()` (`m01.py:497`). |
| X-N2 | P2 | H | A02 has no `_scope.py`; each controller has its own period helper. About 18 history packs ignore the period: M01 domain_events, estimate_funnel, rework_analysis, type_matrix; M02 dispatch_by_zone, dispatch_performance, travel_time, jobs_per_technician, technician_utilization, lone_worker, panic_alerts; M03 damage_claims; plus M05/M06. All are sudo + company fence. | AST sweep; p4 | Add `a02/_scope.py` (copy of a04) and route the packs through `scoped()`. |
| X-N3 | P3 | G | `msp.usage_reported` and `data.usage_reported` are consumed (287/288) but never published. `data_case.customer_corrected` and `msp.alert_sla_breached` are published with no consumer. | grep | Wire or retire. |

## Claims re-verified
**Hold:**
- M06 relay billing reaches the GL.
- M06 hand-over is refused while unpaid.
- SLA credit terms are pinned; the credit is routed via M63 and creates a draft credit-note hand-back.
- Remote session consent and start gates work.
- M39-F11 holds.
- M05 KPIs compute.
- Wipe self-verify is refused; the log link is frozen.
- An M06 quote freezes once sent; one live quote only.
- Portal users are refused on M05/M06.
- M06 packs are role-gated.
- CSV/XLSX/PDF export works for M01/M05/M06.
- O13 is still absent.

**Do not hold:** X-N1 (Dhaka day), D8 (M05-N1/N2), D18 (M06-N1), period honoured (X-N2).

## Measured facts
- 353 users.
- 0 rows in M05/M06, `fix_contract`, `fix_subscription` and `fix_service_order`.
- `contract_auto_billing=1`; `cd_subscription.auto_billing` unset.
- Outbox: 20,406 events, all relayed; 0 A02 backlog.
- Deliveries: 13,780 done, 0 failed.
- The relay runs every minute; 8 M05/M06 crons and 15 consumers are active.
