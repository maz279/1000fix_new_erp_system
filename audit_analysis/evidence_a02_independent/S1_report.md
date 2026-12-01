# S1: counter and branch cash (30 Nov 2026). VERIFIED hand-back

DB `fix_test_a02fix`, upgraded 17:25 local after the Postgres recovery (EXIT 0). Every counted run started after an outage ended.

## Result
- Fixed in code: M04-N1 (P0), N2, N3, N4, N5, N8, N9, N10, N13, N15, M03-N3, and the code part of M01-N4.
- After-run (cd_front_desk + cd_front_desk_finance + cd_cash_position): **526 passed, 1 failed**.
  - The failure, `test_a02_declined_repair_fee::test_only_a_decline_charges_the_fee` (unapplied 0.0 vs 300.0), fails the same way on the original code. It is pre-existing.
- Baseline on the original code: 393 passed, 23 failed, 3 errors.
  - 15 failures were the new tests, each red with its defect (N1 "1150 == 650", N15 "1 >= 2", others "DID NOT RAISE").
  - 2 were capture tests reacting to the already-edited m04.js.
  - 1 was the declined-fee test.
  - 5 were other streams' un-upgraded columns.
  - The 3 errors were node setup errors.
  - 107 `cd_cash_position` tests fell in the 17:11 outage, so they are not counted; all of them pass in the after-run.
- Mutations, each red and then restored:
  - drop the counter-balance hand-in branch: both N1 tests red;
  - set the retry waits to `()`: N15 red;
  - drop the so-cashier role from the drawer checks: M01-N4 red.

## M04-N1 (P0) root cause and fix
**Cause:** the drawer and receipt hooks measured "what this call took" as settled-after minus *verified*-before. An unverified 500 field part therefore put 1,500 into the drawer against a 1,000 balance, and the receipt waited for the whole order to be verified, so it was never raised.

**Fix:**
- The hooks now book exactly the amount of the call, and counter money raises its M20 receipt at once.
- A later field hand-in on a counter-settled order is booked as a settlement receipt, not an advance.
- `_fd_check_verifier_scope` refuses to verify field cash that is not in a drawer.

**Proof:** field part 500, counter balance 650, then the hand-in.
- The drawer GL is 1,150, the same as the drawer's takings. The count of 6,150 has 0 variance.
- Receipts: Dr drawer 650 / Cr AR 650, and Dr drawer 500 / Cr AR 500, on the branch OU.
- The real M02 screens walk passes too: 700 + 300, no advance, field order `settled`.

## Other fixes
| Item | What changed |
|---|---|
| N2 | A wallet TrxID is unique across counter sales and order settlements. Lines in one basket may share it. |
| N3 | A cash voucher on the drawer account posts `cash_refunds` on the branch's open drawer. It stores `fix.payment.execution.cash_shift_id` and is refused with no open drawer. |
| N4 | No cash-out or refund above the drawer's expected cash. Counts cannot be negative. |
| N5 | Counter cash refunds are capped by `cd_billing_engine.refund_cash_max`, default 10,000 (OWNER). |
| N8 | The NID threshold is tested on cumulative cash per order. |
| N9 | New `*_shown` and `count_is_blind` fields keep the count blind. m04.js uses them. |
| N10 | `_fd_print_document(variant)`, `action_print_invoice(thermal)` and `action_print_money_receipt()`, with entries in the m01.js and M04 print menus. The controller snippet is still needed. |
| N13 | Cron `ir_cron_no_open_shift_alert` (15 min). It reads the branch calendar in Dhaka time; the grace is `cd_front_desk.no_shift_alert_grace_minutes` = 15 (OWNER). |
| N15 | A counter posting refused by a lock is retried after 0.2, 0.5 and 1.0 s. |
| M03-N3 | A rider COD "cash to branch" settlement posts on the receiving branch's open drawer (`fix.cod.settlement.cash_shift_id`). It is refused with no drawer. |
| M01-N4 | `group_so_cashier` ACL on shift, movement and branch, and it may close and count the drawer. The holders are OWNER. |

## Manifests
- `cd_front_desk` 19.0.2.1.2.
- `cd_cash_position` 19.0.1.7.2.
- `cd_front_desk_finance` changed code only.
- No change to `writable.py`.

## Lead to-do from S1
1. **N10:** in `controllers/p03_commercial_docs.py` `doc_print_url`, before the `SERVICE_ORDER_DOCUMENTS` lookup, handle `fix.service.order` with variants `invoice`, `invoice_80` and `money_receipt`. Call `order._fd_print_document(variant)` and return `/report/pdf/<name>/<ids>`; on a UserError return `{"url": "", "error": ...}`.
2. **N9 leftover:** `controllers/a02/m04.py` `_daily_cash_report` must return `None` for expected, sales, settlements, field, refunds, cash_outs and variance when `s._fd_count_is_blind()`.
3. **Sent to S3:** a counter payment on an order "settled" with an *unverified* claim overwrites that claim in `_fix_record_settlement`.

## Known limits
- The movements screen still lists individual amounts.
- The raw `expected_closing` field can still be read through the API.

## OWNER
- The N13 grace minutes.
- `refund_cash_max`.
- A route to refund counter cash above the cap.
- The role holders (M04-N6, M01-N4).

## Lead status (30 Nov)
- N10 controller snippet: APPLIED in `p03_commercial_docs.py`, with an explicit `check_access`; it returns an empty URL when there is no document. Not yet tested.
- N9 report leftover: APPLIED in `controllers/a02/m04.py` `_daily_cash_report`; figures are hidden while `_fd_count_is_blind()`. Not yet tested.
- The cross-stream settlement-overwrite defect was forwarded to S3.
