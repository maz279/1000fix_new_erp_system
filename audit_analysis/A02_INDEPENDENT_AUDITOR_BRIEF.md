# A02 independent ERP audit: auditor brief (read all of it before starting)

You are one of four READ-ONLY auditors doing an INDEPENDENT audit of the A02 "Service Delivery &
Operations" area of 1000 FiX Services Ltd's Odoo 19 ERP (after-sales repair, Bangladesh; BDT;
VAT 15%; business day Asia/Dhaka, UTC+6).

**Modules:** M01 Service Request & Order, M02 Field Service & Dispatch, M03 Service Logistics &
Reverse Logistics, M04 Branch & Front Desk, M05 Remote Support & Managed Services, M06 Data
Services, M31 Workshop & Depot Repair.

**History you must not take on trust.** A02 has already had:
- an ERP audit (19-20 Nov, about 105 findings fixed);
- a second review;
- a "pass 2" of about 100 more defects, with 26 owner decisions;
- follow-ups, all reported live.

The owner wants an independent check that A02 now works as a top-class ERP:
- data capture forms;
- functions and business flows;
- approvals, business rules and calculations;
- accounting;
- dashboards, KPIs and professional exports;
- every cross-relation with other modules, both in A02 and in other areas.

Verify the earlier claims in BOTH directions:
- a claimed fix must hold when you probe it;
- an "OWNER" or "deferred" item must still be absent.

Then find what nobody found.

## Where
- **Worktree (code at shared tip c0ba381b):** `C:\software_project\software_project_14\1000 fix\a02aud-wt`
  - code root: `...\a02aud-wt\1000_fix_codebase` (CODE below);
  - A02 specs: `...\a02aud-wt\1000fix_ERP_Module\03_Modules\A_Service_Delivery_and_Operations\M*.md`
    and `_CATEGORY_OVERVIEW.md`;
  - other areas' specs: `...\1000fix_ERP_Module\03_Modules\<B..K>_*\`.
- **Earlier A02 work to check against:**
  - `...\a02aud-wt\audit_analysis\A02_ERP_AUDIT_REPORT_2026-11-20.md`;
  - `A02_ERP_AUDIT_LEDGER_2026-11-19.md`;
  - `A02_ERP_PASS2_DECISIONS_2026-11-20.md` (the owner's D1-D26);
  - `evidence_a02_erp\`.
- **P03 workspace:**
  - `CODE\addons\platform\cd_p03_portal\static\src\a02\m0*.js` and `m31.js`;
  - controllers `CODE\addons\platform\cd_p03_portal\controllers\a02\*.py`, including `writable.py`;
  - engine `static/src/p03_workspace.js`;
  - report packs and KPIs in `controllers/a02/m*.py`, plus the report_delivery code.
- **Main A02 addons:** cd_service_order (M01), cd_field_service (M02), cd_consignment (M03), cd_front_desk and
  cd_front_desk_finance (M04), cd_msp_contract (M05), cd_data_case (M06), cd_workshop (M31).
  Money bridges live in g_finance (cd_billing_engine `fix_order_settlement.py`, cd_cash_position,
  cd_gl_ext, cd_settlement_ext `fix_a02_handback.py`). Grep for more.
- **Databases** (Postgres 127.0.0.1:5433 in docker `compose-postgres-1`):
  - `fix_real_a02aud` is a fresh copy (30 Nov) of production fix_real: the real 376-account chart (AR 100201),
    73 branches each with its own operating unit, real users and roles. Use it for configuration facts and money probes.
  - `fix_test_a04b2` is a test template at a recent tip; pytest may use it.
  - Before your first probe, check that `fix_real_a02aud` answers:
    `docker exec compose-postgres-1 sh -c 'psql -U "$POSTGRES_USER" -d fix_real_a02aud -Atc "select count(*) from res_users"'`.
    It may still be restoring; read the specs and code meanwhile.

## How to probe
Use PowerShell; Git Bash breaks PYTHONPATH for odoo-bin.
```
$W = "C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase"; Set-Location $W
$env:PYTHONPATH = $W; $env:TZ = "UTC"
Get-Content <probe.py> | .\.venv\Scripts\python.exe vendor/odoo/odoo-bin shell -c infra/odoo-conf/local.resolved.conf -d fix_real_a02aud --no-http --log-level=warn
```
- **Probe hygiene:**
  - every probe script ENDS with `env.cr.rollback()` and never commits;
  - wrap risky steps in `with env.cr.savepoint():`;
  - test access as real non-superusers (`.with_user(u)`, plus a fresh env).
- **Your folder:** put scripts and outputs ONLY in `C:\Users\DELL\AppData\Local\Temp\a02aud\<your id>\`.
- **The slot rule (MANDATORY):** the shared Postgres has crashed under load before. Wrap EVERY pytest and every
  odoo-bin shell probe that runs longer than a minute in the slot helper (2 slots shared by all agents):
  `$slot = & python "$env:TEMP\a04erp\slot.py" acquire <your id>; try { ... } finally { & python "$env:TEMP\a04erp\slot.py" release $slot }`
- **Never** run two pytest processes on one DB at once. Never create or drop DBs. Never kill a process you did not start.

## Hard rules
1. READ-ONLY on code: edit nothing under any checkout. Never run git commit, stash, checkout or push.
2. Never touch ports 8069/8089/8090, the DBs fix_real or fix_dev, or the `live-release` / `live-supervisor`
   folders. Never `-u` or `-i` any DB.
3. **Evidence standard:** a finding needs file:line AND executable proof wherever possible (a probe output or a
   failing test). Mark source-only findings [STATIC]. Re-check live-data claims with a direct query.
4. Report broken cross-relations with the side that is wrong (A02 vs M15 stock, M20 AR, M50/M53 treasury,
   M51 tax, M33 party, M27 notifications, M63 approvals, M08/M09/M11 A04, M22 competency, M45 equipment, etc.).

## Check every module in your scope for
- **A. Spec coverage:** FR / BRU / AUT, entities, KPIs and reports → BUILT / PARTIAL / MISSING / WRONG, with file:line.
- **B. Data capture:**
  - every spec record is capturable from a P03 screen;
  - required fields are enforced;
  - no guarded field is editable;
  - every `cols` exists (the endpoint drops unknown columns silently);
  - picker domains are sane.
- **C. Flows and states:**
  - every state is reachable through a real action;
  - no dead ends;
  - no skipping a transition by direct write;
  - cancel and reversal undo their side effects.
- **D. Rules and approvals:**
  - DOFA tiers and SoD;
  - approver groups with real holders on fix_real_a02aud (count them);
  - context-flag bypasses and sudo misuse;
  - portal and share users cannot set commercial fields.
- **E. Calculations:** prices, fees, VAT, rounding, SLA clocks (Dhaka business calendar), COD, claim caps,
  labour and parts costing. Run them with real numbers.
- **F. Accounting:** every money event (counter settlement, diagnostic fee, advance, invoice, refund, COD,
  field cash, damage claim, MSP billing and SLA credits, data recovery billing, workshop parts and labour cost) must reach:
  - M20/M19 and the GL;
  - with the right account on the fix_real chart, sign, branch/OU dimension and tax line;
  - and reverse on cancel.

  Run an end-to-end money probe on fix_real_a02aud (rolled back) and show the journal lines.
- **G. Cross-module links:** each integration fires (event consumer + ir.cron or caller), and the consumer
  does the right thing.
- **H. Dashboards, KPIs and reports:**
  - formulas are correct;
  - company-scoped and date-range honoured;
  - CSV/Excel/PDF/Email export exists;
  - the numbers match the ORM.
- **I. Security:** ACL rows, company rules, portal access.

## Output
Subagents cannot write report files; the harness refuses. Return your findings as TEXT in your final message:
- one table per module: id (e.g. M01-N7), severity (P0 money/legal/security, P1 core flow broken, P2
  rule/calc/report, P3 polish), category (A-I), finding, evidence (file:line + probe output path), proposed fix
  (file / method), and files a fixer would touch;
- a "claims re-verified" section: which earlier fixes you confirmed hold, and which do not;
- a "cross-area" section;
- a "measured facts on fix_real_a02aud" section;
- counts by severity at the top.

Keep it under ~2,500 words. Your probe scripts and outputs stay in your temp folder.
