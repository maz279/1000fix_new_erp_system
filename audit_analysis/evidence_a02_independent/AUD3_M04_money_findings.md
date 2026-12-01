# A02-AUD3: M04 Branch & Front Desk + A02 money-to-ledger (30 Nov 2026)

**Counts:** 17 findings: 1 P0, 4 P1, 9 P2, 3 P3.

Scope of the evidence:
- Probes ran rolled back on fix_real_a02aud; scripts and outputs are in `aud3_probes/`.
- Paths below are relative to `1000_fix_codebase/addons/`.

## M04 findings
| id | sev | cat | finding | evidence | proposed fix / files |
|---|---|---|---|---|---|
| M04-N1 | P0 | F,C | **Counter cash on a part-paid order reaches no ledger, and the drawer is overstated.** After an unverified field part payment of 500, the cashier takes the 1,000 balance. The drawer records +1,500, no M20 receipt is raised and the GL gets nothing. Later the count books a false shortage of 500, and the 1,000 is never in the books. | `cd_front_desk/models/fix_service_order_drawer.py:126-139`; `cd_front_desk_finance/models/fix_order_cash_receipt.py:117-139,195-199`; `cd_service_order/models/fix_so_settlement_ext.py:204-219`; p3 L3 and p2 L2 | Book exactly what this call took (pass the amount to the drawer and receipt hooks). Counter money counts as verified, so raise its receipt even while the field part is unverified. |
| M04-N2 | P1 | F,D | The "a TrxID pays once" rule (M04-02) skips counter sales. One bKash TrxID was accepted on two counter sales and again on a service-order settlement. | `cd_front_desk/models/fix_workstation_ext.py:671-684`; `fix_order_cash_receipt.py:48-78`; p1 G | The check must also search `fix.counter.sale` (same company, same method family, other baskets), and counter sale confirm must call it. |
| M04-N3 | P1 | F | A cash refund of a cancelled paid order posts Cr 100108, the drawer's account, through CSHB. No `fix.cash.shift` movement is written, so a till payout later shows a shortage and is booked twice. | `g_finance/cd_cash_position/models/fix_cash_position.py:1600-1620`; `g_finance/cd_settlement_ext/models/fix_a02_handback.py:254-311`; p1 M | Either pay a branch cash refund through the open drawer (`cash_refunds` movement linked to the payment instruction), or point CSHB at another treasury cash account. |
| M04-N4 | P1 | C,E | The drawer can go negative (a petty cash-out of 450 from a float of 100), and a negative coins count is accepted. | `cd_front_desk/models/fix_cash_movement.py:228-255`; `fix_cash_shift.py:782`; p1 K | Refuse a cash-out above the expected cash. Add non-negative constraints on the note counts and coins. |
| M04-N5 | P2 | D | A counter-sale cash refund of 15,000 was paid from the drawer. M20 caps cash refunds at 10,000 (BRU-ARB-11). | `fix_workstation_ext.py:799-860`; p1 F2 | Apply `cd_billing_engine.refund_cash_max` to counter refunds too. |
| M04-N6 | P1 | D | Role coverage: FD cashier is admin plus 1 user, so 57/58 OUs have no cashier. Service Supervisor is admin only. Refund Approver has 0 holders. FD Branch Manager: 40 OUs uncovered. | p4 | OWNER provisioning; go-live blocker. |
| M04-N7 | P2 | F | D2's account 100112 "Cash in Safe" is not on the chart, so every safe drop is refused. | p1 H | OWNER: Finance creates 100112. |
| M04-N8 | P2 | D | High-value cash NID (BRU-FRD-04) is checked per payment, not per order: 40k field + 40k counter asks for no NID. `_hv_is_open` needs an unpaid order, so a part-paid order is a dead end. | `fix_order_cash_receipt.py:105-109,407-413`; p2 I2 | Test the order's cumulative cash. Allow the check on partial/settled orders. |
| M04-N9 | P2 | B | The blind count is not blind: expected_closing and the cash summary are shown to the cashier while the shift is open or being counted. | `cd_p03_portal/static/src/a02/m04.js:101,185` | Mask them until the count is confirmed. |
| M04-N10 | P2 | H | No A02 screen prints the repair invoice or money receipt. M04-receipts lists counter sales only; the M01 print menu has no invoice or receipt. | `m04.js:291-299`; `m01.js:205-208`; `controllers/p03_commercial_docs.py:34-41` | Add Print Invoice (80 mm/A4) and Print Money Receipt on the order. |
| M04-N11 | P2 | F | A diagnostic-fee advance is stranded on a cancel for any reason other than "declined": it stays unapplied, with no refund and no fee invoice. | `cd_service_order/models/fix_service_order.py:2521-2527`; `g_finance/cd_billing_engine/models/fix_order_settlement.py:366-374`; p1 N | On cancel, hand back the advance or invoice the fee, according to a reason policy. |
| M04-N12 | P2 | F | Parts on a repair invoice go to 400100. The same part sold at the counter goes to 400102. | p2 E vs p3 S | Map order invoice lines of type `part` to the parts revenue account. |
| M04-N13 | P2 | A | AUT-FRD-10 is missing: no alert when branch opening time passes with no open shift. [STATIC] | `cd_front_desk/data/fix_front_desk_cron.xml` | Add a cron. |
| M04-N17 | P2 | B | fix_real has 0 `fix.device.model`. `device_model_id` is NOT NULL, so no walk-in intake can be saved. | SQL | OWNER/M17: load the model master. |
| M04-N14 | P3 | H | Invoice print: a paid walk-in shows due date +30 days; no tender, TrxID or advance breakdown; company address shows "Dhaka CA 1216". | `aud3_probes/report_invoice.txt` | Fix the template and the company master. |
| M04-N15 | P3 | F | Under load, the counter-sale Mushak leg hit a lock on ir_sequence_date_range, so the sale went to Pending and a cron retries it. | p1 run 3 | Retry-with-wait. |
| M04-N16 | P3 | H | The "takings today" KPI counts rider COD and filters counter sales on `sale_date`. | `controllers/a02/m04.py:278-288` | Exclude COD; filter on `confirmed_at`. |

## Money-to-ledger (fix_real chart; every line carries the branch and its own OU)
| Event | M20 document | Dr / Cr | Tax | Reversal |
|---|---|---|---|---|
| Diagnostic fee, cash 300 | Advance receipt | 100108 / 100201 | none (X5-12) | Applied to the invoice. Declined: fee invoice Dr 100201 500 / Cr 400100 434.78 / Cr 200902 65.22. Other cancels: stranded (N11). |
| Counter settlement, bKash | Receipt | 100111 / 100201 | — | Applied |
| Invoice at delivery 3,335 | INV + Mushak | 100201 / 400100 2,900 / 200902 435 | 15% per line | Paid |
| High-value cash 60,000.10 | Receipt + HVC | 100108 / 100201 | — | — |
| Counter sale, cash 1,150 | Mushak 6.3 | 100108 / 400100 1,000 / 200902 150 | yes | Exact mirror + Mushak 6.7 |
| Counter sale, stocked part | — | 100108 / 400102 / 200902 | yes | No COGS (known X5-13) |
| COD 1,150 | Receipt | 100204 / 100201 | — | Unverified until remitted |
| Petty cash 300 | Movement | 500002 / 100108 | — | — |
| Staff advance 2,000 | Movement | 100029 / 100108 | — | — |
| Safe drop | — | refused (N7) | — | — |
| Shortage 50 | Shift | 500902 / 100108 | — | — |
| Bank deposit 2,250 | Deposit | 100103 / 100108 | — | — |
| Cancelled paid order, cash refund | RFD → PEX on CSHB | 100201 / 100108 | — | drawer not moved (N3) |
| Counter balance after a field part payment | — | nothing posted (N1) | — | — |

Not driven end to end:
- **M05 MSP billing and SLA credit:** not run.
- **M06 recovery invoice:** static review only. The relay raises a draft invoice on the AR/400100/200902 path.
- **M31:** parts go to 110999 suspense (known X5-13); labour cost posts no GL.
- **M03 damage claim:** the expense account is 500033 Courier Expense (owner item X-11).

## Earlier claims re-checked
**Hold:**
- X2/M04-F1: counter settlement raises a receipt.
- F1b/F7: diagnostic fee is an advance and the amount due nets it.
- F8: bKash stays out of the drawer.
- X-03: invoice raised at delivery.
- X1: branch OU on every line.
- D2: cash-out accounts.
- M04-04: variance posts at confirm.
- BRU-FRD-04 for a single payment.
- R-M4/X-06: refund goes through `fix.ar.refund` by tender.
- X-17: the invoice prints in 80 mm/A4 to the standard.
- D1: COD books to 100204.

**Do not hold:**
- M04-02: counter sales escape the TrxID rule (N2).
- M04-11: the blind count still shows the expected figure (N9).
- R-M1: broken on the part-paid path (N1).
- X-06: the drawer is not reconciled with cash refunds (N3).
- D2 safe drop: the account is missing (N7).

## Cross-area
- **M50:** CSHB credits 100108 (N3).
- **M20:** the parts revenue account (N12); the stranded advance (N11).
- **M21/M11:** roles (N6).
- **M17:** 0 device models (N17).
- **M33:** company state "CA".
- **M51:** Mushak sequence contention (N15); X5-12.
- **M03/M50:** damage claim booked to 500033.

## Measured facts
- 353 users; 437 accounts; 152 branches (73 active) on 58 OUs.
- Thresholds: NID 50,000; variance tolerance 100; petty cash approval 500.
- `refund_cash_max` is unset (default 10,000).
- No shifts, counter sales, walk-ins or invoices existed before the probes.
- Accounts: CSHB → 100108; COD 100204; cash in transit 100103; shortage 500902; overage 400303.
- QG-02 checklist is mandatory before Ready.
- Estimates above 25,000 need a customer reference and a manager approval.
