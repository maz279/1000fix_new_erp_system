# R3-2: A04 round 3, items 2, 3 and 4 (M38). VERIFIED
DB `fix_test_a04r32`. All counts come from runs after the 19:28 recovery.

## Results
- **New tests:** 26/26 pass (21 cd_storefront, 3 cd_storefront_finance, 2 cd_rate_card with two real connections).
- **Mutations:** 16/16 red, patched in memory; no source changes.
- **Existing suites** (cd_storefront, cd_storefront_finance, cd_rate_card; 317 tests):
  - before (original code): 316 pass / 1 skip / 0 fail;
  - after: 316 / 1 / 0.

## Item 2: promotion budget and use count
`cd_rate_card` `fix_pricing_ops.py`:
- `_fix_lock_budget` (FOR UPDATE);
- `consume` locks before it reads;
- `release` is capped at what was spent, and reopens a promotion only if its budget or cap was spent and its window is still open;
- `discount_on` shares the remaining budget across a line's units.

Storefront:
- placement consumes each M11 promotion and the voucher once, under the lock;
- a cancel releases everything;
- a refund releases the returned share (guarded flag);
- ledger `fix.storefront.promotion.use`, written by the server only.

The two-connection concurrency tests prove the lock and that the budget cannot be overspent.

## Item 3: per-line legacy RMA
- A return line belongs to exactly one return or one RMA (SQL CHECK).
- Units and the refund cap (net of voucher) are shared across both models, and an order is returned by line or whole.
- An RMA's graded-stock override uses A05's own actions.
- Money goes through the existing generic `line_ids` path, e.g. Dr revenue 4,347.83 / Dr VAT 652.17 / Cr AR 5,000.

## Item 4 (M38 consumers)
- **book_activated, promotion_activated, price_changed:** re-price open and checkout carts. A line that can no longer be priced gets `price_issue`.
- **item_activated:** sets `storefront_ready` / `storefront_gaps` and raises a task.
- Relay-only, savepoint per record, idempotent. Tested end to end through `cron_relay`.

## Deploy
- `-u cd_storefront` (19.0.0.2.5).
- cd_rate_card changed in Python only, so it needs a restart.

## Lead needs
1. **m38.py surfaces:**
   - `fix.storefront.return.line` order `return_id, rma_id, id`;
   - add `fix.storefront.promotion.use`;
   - `M38-form-rma` `line_ids` grid;
   - run `form_fields --a04`.
2. **NEW DEFECT (cd_billing_engine):** `fix.credit.note._vat_split` (`fix_billing_engine.py` ~2958) rounds each part up separately. Half of 5,000 with VAT 652.17 posts Dr 2,500.01 / Cr 2,500, so the entry is "not balanced". Fix: round the VAT part, and revenue = amount − vat.
3. **Cross gap:** M36 quotations and M01 service orders never call `fix.promotion.consume` or `release`.

## OWNER
- AUT-CAT-02: auto-publish, or "ready" plus a publisher task (built the latter; BRU-CAT-05).
- Confirm that a release reopens a promotion whose budget or cap was spent while its window is still open.
