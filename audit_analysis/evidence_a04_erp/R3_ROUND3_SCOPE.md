# A04 round 3: the last buildable items (30 Nov 2026)

Read `audit_analysis/A04_ERP_BUILDER_BRIEF.md` first; every hard rule there applies. Changes for
round 3:
- **Code is LIVE.** Rounds 1 and 2 are deployed on 8069/8090 at shared tip c0ba381b. Do not break
  anything already shipped. Run your modules' existing suites before and after your changes.
- **Peer sessions.** The other session currently working is the A02 independent audit, which is
  read-only. Ownership rule 12 of the brief still stands.
- **Slot rule (MANDATORY).** Wrap every pytest and every `-u`:
  `$slot = & python "$env:TEMP\a04erp\slot.py" acquire <stream>; try { ... } finally { & python "$env:TEMP\a04erp\slot.py" release $slot }`
- **fix_real reference DB:** `fix_real_a02aud` (a 30 Nov copy). Read-only probes only, ending in rollback.
- **The previous stream reports** are in this folder (R2-1..R2-4, B1..B5). Read the one for your
  modules before you start.

## The items (from the report section "Still not built")
1. **FR-SUB-025** (M39, cd_subscription): late usage, meaning usage that arrives after its period
   was billed or closed, is re-rated into the next open period. It must be neither lost nor
   billed twice. Read FR-SUB-025 and the usage BRU/AUT rows in
   `1000fix_ERP_Module/03_Modules/C_Commercial_Pricing_and_Revenue/M39_*.md`.
2. **Promotion budget consumption in the storefront** (M38 + M11). Today, when
   `fix.rate.card.price_for` applies a promotion by itself, the storefront placement does not
   consume the promotion's `budget_used` / use count (`cd_rate_card/models/fix_pricing_ops.py`,
   about line 688). Build:
   - consumption at placement;
   - refusal once the budget or cap is exhausted;
   - release on cancel or refund;
   - concurrency safety, so two orders cannot overspend: use a row lock.

   Follow how the quotation/M01 path consumes the promotion, if it does.
3. **Per-line returns on the legacy `fix.storefront.rma`** (`cd_storefront/models/fix_storefront_ops.py`).
   Today it returns whole orders only. R2-1 built per-line returns on the newer refund path
   (see R2-1_report.md, M38-F8). Make the legacy RMA either:
   - support per-line quantities through the same refund/credit-note path, so there is still
     one money path; or
   - hand off to the new path.

   It must never refund more than was sold or paid.
4. **Event consumers.** M11/M37 emit these events, and the spec lists their consumers:
   - `pricing.book_activated` (fix_pricing_ops.py:369) → M36, M38, M12, M25;
   - `pricing.promotion_activated` (fix_pricing_ops.py:879) → M38, M12, and M25 for reporting;
   - `pricing.price_changed` (fix_price_change.py:216, fix_m11_capture.py:950) → M36, M38, M12;
   - `catalogue.item_activated` (cd_catalogue fix_catalogue_item.py:812) → M36, M38, M12 (M11 and M15 too if trivial).

   Specs: M11 lines 475 and 527-537; M37 lines 485 and 540.

   **Each consumer must do something real**, for example:
   - M36: open quotations whose prices are not yet locked get flagged for re-price, or their
     validity is checked;
   - M38: published-catalogue price cache and visibility refresh; a newly activated item
     becomes eligible to publish if complete;
   - M12: listings re-checked against the new floor or price;
   - M25: an analytics fact row or KPI refresh, through an existing M25 mechanism if one exists.

   Use the estate's `fix.event.consumer` pattern (see for example
   `cd_msp_contract/data/fix_event_consumers.xml` and the dispatcher that runs consumers).
   Each consumer must be idempotent, so a replay changes nothing, and must log failures.

## Streams, databases and file ownership
- **R3-1, DB `fix_test_a04r31`, scratch `%TEMP%\a04erp\r3-1\`:** items 1 and 4 for M36, M12 and M25.
  - Owns: cd_subscription; cd_quotation; cd_marketplace (consumer code only: new files plus
    manifest, __init__ and data); the M25 module (`j_data_analytics/cd_bi_reporting`, or wherever
    M25's KPI facts live); and their tests.
- **R3-2, DB `fix_test_a04r32`, scratch `%TEMP%\a04erp\r3-2\`:** items 2 and 3, plus item 4 for M38.
  - Owns: cd_storefront and cd_storefront_finance, except the A05-owned functions listed in brief
    rule 12; in cd_rate_card, only the promotion model in `fix_pricing_ops.py` (consume/release
    methods); and their tests.
  - If M01/M36 promotion consumption must change, list it under "Needs from others".
- **Neither stream** edits cd_p03_portal. Need a P03 surface or column? Put it in "Needs from
  others" with the exact JS/py snippet; the lead applies it.
- **Upgrading.** Your DB already has every module upgraded to c0ba381b. After you change a
  module's models or data, `-u` only your own modules, on your own DB.
