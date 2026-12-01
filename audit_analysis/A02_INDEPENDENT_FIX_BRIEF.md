# A02 independent audit, fix round (30 Nov 2026): builder brief (read all of it first)

You are one of five builder streams (S1..S5) fixing the findings of the independent A02 audit of
1000 FiX Services Ltd's Odoo 19 estate (after-sales repair, Bangladesh; BDT; VAT 15%; business day
Asia/Dhaka). The lead integrates, commits and deploys.

## Findings
The findings are in `audit_analysis/evidence_a02_independent/`:
- `AUD1_M01_M31_findings.md`
- `AUD2_M02_M03_findings.md`
- `AUD3_M04_money_findings.md`
- `AUD4_M05_M06_cross_findings.md`

Each file's probe folder (`audN_probes/`) holds the exact rolled-back probe scripts that proved each
finding. Reuse them to reproduce the finding before you fix it, and to prove the fix after.

Your prompt lists your finding ids. Re-verify each one in code before fixing, because auditors are
sometimes wrong. A finding that does not hold up is NOT-A-DEFECT, with evidence.

## Where
- **Worktree** (shared by all five streams and the lead):
  `C:\software_project\software_project_14\1000 fix\a02aud-wt`
  - code root (CODE): `...\a02aud-wt\1000_fix_codebase`;
  - specs: `...\a02aud-wt\1000fix_ERP_Module\03_Modules\A_Service_Delivery_and_Operations\M*.md`.
- **Your test DB** is named in your prompt. It is a test template at the shared tip c0ba381b,
  with all modules upgraded and the outbox backlog already relayed. It may still be in preparation
  when you start: wait for the line `<your DB> ready` in `C:\Users\DELL\AppData\Local\Temp\a04erp\mk_a02dbs.log`
  before your first pytest or `-u`, and read and write code meanwhile. Check every few minutes; do not poll in a tight loop.
- **fix_real reference:** `fix_real_a02aud` is a 30 Nov copy of production: the real chart, AR 100201,
  73 branches each with an OU, and real users. READ-ONLY probes only, each ending in `env.cr.rollback()`.
  Never `-u` it.
- **Your scratch folder:** `C:\Users\DELL\AppData\Local\Temp\a02aud\<stream>\`.

## Hard rules
1. **File ownership.** Edit ONLY the files your prompt says you own. If a fix needs a change elsewhere,
   do not make it: write it under "Needs from others", with the exact snippet.
2. **No git.** Never run `git commit`, stash, checkout, branch or push. The lead commits.
3. **Leave live and other sessions alone.**
   - Never touch ports 8069/8089/8090 or the DBs fix_real and fix_dev.
   - Never touch the `live-release` or `live-supervisor` folders.
   - Never touch any other session's DB or worktree. Another session's builders work in
     `1000 fix\a04erp-wt` (A04 round 3: cd_subscription, cd_quotation, cd_marketplace,
     cd_storefront, cd_storefront_finance, cd_rate_card promotions, cd_bi_reporting). Never edit there.
   - Never stop a process you did not start. Never `-u` a DB other than yours.
4. **Slot rule (MANDATORY).** The shared Postgres has crashed under load. Wrap every pytest and every `-u`:
   `$slot = & python "$env:TEMP\a04erp\slot.py" acquire <stream>; try { ... } finally { & python "$env:TEMP\a04erp\slot.py" release $slot }`
5. **Don't fabricate business data:** statutory rates, account codes not on the chart, approver
   appointments, holiday calendars, QC template contents, device models.
   - If a fix needs a business figure, build the mechanism fail-closed (or safe default) and list it as OWNER.
   - An account choice is an `ir.config_parameter` account role. Its default must be an account
     that EXISTS on fix_real_a02aud's chart, with the right type. Name your recommendation.
   - Role-holder findings (no cashier, supervisor or approver) are OWNER items. Fix only the code
     part, for example a missing ACL that blocks a group even once it has holders.
6. **Tests.** Every fix ships with an executable ORM test (the pytest `odoo_env` fixture, rolled back),
   never a source-text assertion.
   - Test as a real non-superuser where access or roles matter: `.with_user(u)`, plus a fresh env.
   - Show journal lines (account code, debit/credit, OU) for every money fix.
   - Mutation check: re-introduce each defect and confirm a test goes red.
7. **File format.** Write LF line endings. Write test files with the Write tool.
8. **New model, field, or P03 surface.**
   - Bump the module's `__manifest__` version (patch digit). Only the stream that owns a module's
     manifest bumps it; the others ask.
   - Add ACL rows, and a company `ir.rule` if the model has company_id.
   - A P03 field the user types goes in the module's block in
     `addons/platform/cd_p03_portal/controllers/a02/writable.py`. Only the owner of that JS fragment
     edits writable.py, and only its own block. Never put a guarded field there.
   - A model guarding fields inherits `fix.guarded.mixin` and writes via `self._guarded().write(...)`.
9. **Business dates.** Use Asia/Dhaka (`fields.Date.context_today` or a Dhaka conversion), never
   `date.today()` or naive UTC midnights.
10. **Money reaches the ledger the estate's way:**
    - customer documents through M20 (`fix.ar.invoice` / `fix.ar.receipt` / `fix.ar.refund` /
      credit notes in cd_billing_engine);
    - supplier documents through M19 AP;
    - payouts through M50/M53.

    Follow an existing working pattern; never build a parallel ledger. Branch cash must stay
    consistent between the M04 drawer (`fix.cash.shift` movements) and GL 100108.
11. **Events.** A consumer is a `fix.event.consumer` data row with a literal event name. A cron method
    needs an `ir.cron` record. Add a `TestDeployment`-style test asserting the wiring exists.
12. **Module suites.** Run your modules' existing suites before you change anything (baseline) and
    after. Report both.

## How to run things
Use PowerShell. Git Bash breaks PYTHONPATH for odoo-bin.
```
$W = "C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase"; Set-Location $W
$env:PYTHONPATH = $W; $env:TZ = "UTC"
.\.venv\Scripts\python.exe vendor/odoo/odoo-bin -c infra/odoo-conf/local.resolved.conf -d <DB> -u <mods> --stop-after-init --no-http --log-level=warn
$env:FIX_TEST_DB = "<DB>"; .\.venv\Scripts\python.exe -m pytest <paths> -p no:cacheprovider -q --junitxml=<scratch>\junit.xml > <scratch>\pytest.log 2>&1
```
- Never pipe pytest into `head`. Run long suites in the background and read the log.
- **Shared worktree trap:** if your DB's registry fails with "column … does not exist" for another
  stream's module, `-u` that module on YOUR DB.
- **Fixtures:**
  - a `fix.entity` fixture reuses the company's entity;
  - `res.partner` has no `mobile` field;
  - a test that depends on config params sets them itself;
  - QMS gates QG-01/QG-02 may block Ready on a test DB too, so handle them explicitly in fixtures.

## Streams and file ownership
Paths are relative to `CODE\addons\`.

### S1: counter and branch cash
**DB:** `fix_test_a02fix`.

**Owns:**
- `domain/a_service_delivery/cd_front_desk/**`;
- `domain/a_service_delivery/cd_front_desk_finance/**`, EXCEPT `models/fix_cash_movement_posting.py`, which S2 owns;
- in `domain/g_finance/cd_cash_position/`: `models/cod_settlement.py`, `models/fix_cash_position.py`, and the module `__manifest__.py`;
- `platform/cd_p03_portal/static/src/a02/m04.js`;
- the print-menu entries ONLY in `platform/cd_p03_portal/static/src/a02/m01.js`;
- the M04 block of `writable.py`;
- tests under those modules.

**Findings:** M04-N1 (P0), N2, N3, N4, N5, N8, N9, N10, N13, N15; M03-N3; M01-N4 (code part: cashier
group read on `fix.branch` and create on `fix.cash.shift`).

### S2: field service and logistics
**DB:** `fix_test_a02f2`.

**Owns:**
- `domain/a_service_delivery/cd_field_service/**`;
- `domain/e_supply_chain/cd_consignment/**`;
- `domain/a_service_delivery/cd_device_registry/data/fix_device_erp_data.xml` (event name only);
- in `domain/g_finance/cd_cash_position/`: `models/fix_field_cash_recon_treasury.py` and `models/courier_remittance.py`
  (S1 owns that manifest: if you need a version bump or a new data file there, put it under "Needs");
- `domain/a_service_delivery/cd_front_desk_finance/models/fix_cash_movement_posting.py`;
- `platform/cd_p03_portal/static/src/a02/m02.js` and `m03.js`, with their writable.py blocks;
- tests under those modules.

**Findings:** M02-N1 (P0), N2, N6, N7, N8, N10, N11, N13, N14; M03-N4, N5, N6, N9.

M02-N8 needs an M31 consumer: S3 owns cd_workshop, so give S3's lead the consumer snippet under "Needs".

### S3: order and workshop flow
**DB:** `fix_test_a02f3`.

**Owns:**
- `domain/a_service_delivery/cd_service_order/**`;
- `domain/a_service_delivery/cd_workshop/**`;
- `domain/i_governance/cd_qms_process/models/fix_qms_qc_chain.py` and the module manifest and data;
- `domain/a_service_delivery/cd_warranty_claims/**` (only if the M09 claim hand-off needs it);
- `platform/cd_p03_portal/static/src/a02/m31.js` and m01.js, EXCEPT the print-menu entries (S1);
- the M01 and M31 blocks of writable.py;
- tests under those modules.

**Findings:** M01-N1, N2, N3, N5, N7, N10 (cost and margin fields on the order only; S5 builds
the reports), N12 (gap-free sequence only; the number mask is OWNER); M31-N1 (code part), N2, N3, N4;
plus the M31 consumer for `field.workshop_transfer_requested` (M02-N8).

**QG-02:** fix the resolver and checklist stamping so a P03 QC can satisfy the active QC gate.
Do NOT invent the QC template's items. If a template has 0 items, the gate must give a clear,
actionable message (OWNER: M23 loads the items); a code path must not silently wedge. Decide
with evidence whether an item-less published template should block or warn, and explain your choice.

### S4: postings, billing, M05 and M06 models
**DB:** `fix_test_a02f4`.

**Owns:**
- `domain/g_finance/cd_billing_engine/**`;
- `domain/e_supply_chain/cd_inventory/models/fix_stock_posting.py` (and the cd_inventory manifest, if needed);
- `domain/a_service_delivery/cd_msp_contract/**`;
- `domain/d_circular/cd_data_case/**`;
- `domain/g_finance/cd_settlement_ext/**`;
- `domain/b_customer_engagement/cd_contact_centre/models/fix_a02r2_notifications.py` and its data;
- `domain/c_commercial/cd_subscription/models/fix_subscription_ops.py` (proration only) and
  `models/fix_a04_r2_subscription.py` (MSP amount only). The A04 R3-1 builder is changing cd_subscription
  in another worktree, so keep your diff there minimal and local to those functions, and don't bump
  its manifest; say so under "Needs";
- tests under those modules.

**Findings:** M01-N8 / M04-N12 (invoice line revenue account by line type; warranty parts posting
role); M01-N9 (COGS dimension = order branch OU); M04-N11 (stranded diagnostic-fee advance on
cancel, settled by a reason policy on the billing side); M04-N14 (invoice print: due date, tender/TrxID,
advance breakdown; the company address is master data, OWNER); M05-N1, N2, N3, N4 (ACL/field-group
part), N6, N7, N8, N10, N11; M06-N1, N2, N3, N5, N7 (SMS VAT and donor fee); X-N3.

### S5: A02 reports and KPIs
**DB:** `fix_test_a02f5`.

**Owns:**
- `platform/cd_p03_portal/controllers/a02/m01.py`, `m02.py`, `m03.py`, `m04.py`, `m05.py`, `m06.py`, `m31.py`;
- a new `controllers/a02/_scope.py`;
- `platform/cd_p03_portal/controllers/p03_generic_api.py` (only the M29 export gate for the M05/M06 packs);
- new tests under `platform/cd_p03_portal/tests/`.

**Findings:** X-N1, X-N2; M01-N11; M02-N9; M03-N8; M04-N16; M05-N4 (pack role gate and the export/email
gate); M05-N5; M06-N6; M31-N5; M01-N10 reports ("Service order cost & margin", "Fault pattern", computed
from data, so they do not depend on S3's new fields).

Copy A04's pattern: `controllers/a04/_scope.py` and how the A04 packs call `scoped(...)`.

Do not bump the cd_p03_portal manifest; the lead does.
