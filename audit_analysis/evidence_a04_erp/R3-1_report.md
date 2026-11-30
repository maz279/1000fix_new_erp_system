# R3-1: A04 round 3, items 1 and 4 (M39 late usage; M36/M12/M25 consumers). VERIFIED
DB `fix_test_a04r31`. All runs started after the 19:28 recovery, with no "database unavailable" skips.

## Results
- **New tests:** 16/16 pass.
- **Full suites** (cd_subscription, cd_quotation, cd_marketplace, cd_bi_reporting): 705 tests, 703 pass, 2 fail.
  - The baseline was 689 / 687 / 2. The difference is exactly the 16 new tests, and no existing test changed outcome.
  - The 2 failures are pre-existing: cd_marketplace `test_seller_api_behaviour` dashboard and disputes (payload mismatches).
- **Mutations:** 12 of 13 caught. B3 survived because it is a redundant second state guard: the consumer's search domain already limits to editable states. B3b, removing both layers, is caught.
- `git diff --stat` matches the file list (10 modified, 12 new).

## Item 1: FR-SUB-025 late usage (cd_subscription 19.0.1.4.4)
**Defect:** late usage went into the next charge unexplained and was rated alone, so the allowance was given twice: 100 + 30 on a 50 allowance billed 50 instead of 80. A reading with no next cycle stayed open for ever.

**Fix** (`fix_a04_r3_late_usage.py`):
- A reading is late when a billed charge covered its period, or when the M19 Global Lock Date covers it.
- It is rated incrementally (`late_base_qty`) into the next open period, with a line note on the charge. The closed charge is never touched.
- With no open period it goes to the FR-SUB-030 exception queue, and `action_rerate` picks it up after a renewal.

## Item 4: consumers
- **M36** (cd_quotation 19.0.1.6.1): book_activated, price_changed and item_activated flag open quotations (`reprice_required`/`reprice_reason`). Readiness blocks submit, approve and issue; new `action_reprice` and `action_recheck_prices`. Issued quotes keep their locked price. Refactor: `_fix_price_result()`.
- **M12** (cd_marketplace 19.0.0.4.4): the same events plus promotion_activated. A listing below the M11 floor is marked `below_floor` and paused if active; resume and submit are gated.
- **M25** (cd_bi_reporting 19.0.0.4.2, now depends on cd_event_outbox): the append-only `fix.bi.pricing.fact`, plus the KPIs `price_books_activated_mtd` and `promotions_activated_mtd`.

## Deploy
`-u cd_subscription,cd_quotation,cd_marketplace,cd_bi_reporting`. Other test DBs need the same `-u`.

## Lead P03 needs
- **m39:** usage `late`, `late_closed_charge_id`, `rated_period_start`, `rated_period_end`, `late_note`, read-only.
- **m36:** actions `action_reprice` and `action_recheck_prices`; `reprice_required` and `reprice_reason` read-only.
- **m12:** listings `price_check_state` and `price_check_note`, read-only.
- **a11/m25:** surface `"fix.bi.pricing.fact": {"order": "fact_date desc, id desc", "limit": 200, "actions": set()}`.

## Not built
T-05 correction and rerating events (outside FR-SUB-025).
