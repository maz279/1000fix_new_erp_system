"""ERP readiness round 6 (PLAT4-3): a module's whole KPI tile set crashed
when ONE register in it was unreadable for the caller - blank tiles for the
very holders who need them: M63 for the DoA administrator (fix.field.order,
fix.cash.shift), M42 and M44 for the buyer, M23 for the QMS auditor
(fix.qc.checklist), M61 for knowledge authors (fix.service.order), and M15,
M16, M24, M26, M43, M65 for others.

Two layers now: the failing reads give their tile None ("—") and the rest of
the set is served (the round-3 M33 pattern, via read_scope.tile /
search_readable / count_readable); and every module's kpis(env), all areas,
is wrapped once (read_scope.install_resilient_kpis) so an AccessError a
module does not catch withholds that module's tiles with the reason instead
of failing the KPI route.

The sample role holders are re-created with the exact group sets of the
real holders on fix_real (plat4/user_groups.txt).
"""

import importlib
import itertools

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.addons.cd_p03_portal.models.fix_jml_event_permissions import AREAS
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

HOLDERS = {
    "doa_admin": (
        "account.group_account_invoice account.group_account_manager "
        "cd_entity_config.group_dofa_tier_4 cd_grc.group_grc_dofa_admin "
        "cd_workflow_engine.group_doa_administrator cd_tax_engine_bd.group_tax_filing_approver"
    ),
    "buyer": (
        "cd_demand_plan.group_fix_demand_planner cd_entity_config.group_dofa_tier_2 "
        "cd_front_desk.group_fd_branch_manager cd_quotation.group_quotation_manager "
        "cd_requisition.group_fix_procurement_buyer cd_wms_structure.group_inventory_approver_branch"
    ),
    "qms_auditor": (
        "cd_equipment_register.group_calibration_technician "
        "cd_equipment_register.group_equipment_custodian cd_equipment_register.group_quality_manager "
        "cd_qms_process.group_qms_auditor cd_qms_process.group_qms_quality_manager"
    ),
    "field_tech": (
        "cd_field_service.group_fix_field_service_user cd_quotation.group_quotation_user "
        "cd_service_order.group_so_qc_inspector cd_wms_structure.group_van_technician "
        "cd_workshop.group_fix_workshop_user"
    ),
    "knowledge_author": "cd_competency.group_training cd_knowledge.group_knowledge_author",
    "contract_officer": (
        "base.group_partner_manager cd_contract_core.group_contract_officer "
        "cd_quotation.group_quotation_user cd_rbac_ext.group_ws_party_master"
    ),
    "platform_admin": (
        "cd_entity_config.group_platform_admin cd_itsm.group_integration_admin "
        "cd_ml_services.group_ml_data_scientist cd_qms_process.group_qms_quality_manager "
        "cd_rbac_ext.group_access_approver cd_rbac_ext.group_security_officer"
    ),
    "cashier": (
        "cd_front_desk.group_fd_cashier cd_rbac_ext.group_ws_front_desk "
        "cd_service_order.group_so_cashier"
    ),
}


def _holder(env, label):
    ids = [env.ref("base.group_user").id]
    for xmlid in HOLDERS[label].split():
        group = env.ref(xmlid, raise_if_not_found=False)
        if group:
            ids.append(group.id)
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 KPI %s %d" % (label, n),
                "login": "r6.kpi.%s.%d@r6.test" % (label, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def _modules():
    for area in AREAS:
        pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
        for code, mod in sorted(getattr(pkg, "MODULES", {}).items()):
            if callable(getattr(mod, "kpis", None)):
                yield code, mod


def test_every_module_kpis_is_wrapped():
    unwrapped = [
        code for code, mod in _modules() if not getattr(mod.kpis, read_scope._KPI_WRAPPED, False)
    ]
    assert unwrapped == []


@pytest.mark.parametrize("label", sorted(HOLDERS))
def test_every_modules_kpis_serve_a_role_holder_without_an_exception(odoo_env, label):
    env = odoo_env(user=_holder(odoo_env, label).id)
    failed = []
    for code, mod in _modules():
        try:
            payload = mod.kpis(env)
        except AccessError as exc:  # pragma: no cover - the regression
            failed.append((code, str(exc).split("\n")[0]))
            continue
        assert isinstance(payload, dict), code
    assert failed == []


def _tiles(env, area, code):
    pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
    return pkg.MODULES[code].kpis(env)


@pytest.mark.parametrize(
    ("label", "area", "code", "withheld"),
    [
        ("doa_admin", "a11", "M63", "a02_completion_evidence_pct"),
        ("buyer", "a06", "M42", None),
        ("qms_auditor", "a10", "M23", "first_pass_qc"),
        ("knowledge_author", "a10", "M61", "coverage_serviced"),
    ],
)
def test_the_holder_who_needs_the_tiles_gets_them_with_the_unreadable_one_blank(
    odoo_env, label, area, code, withheld
):
    env = odoo_env(user=_holder(odoo_env, label).id)
    tiles = _tiles(env, area, code)
    assert "_withheld" not in tiles, tiles
    assert len(tiles) > 1
    if withheld and withheld in tiles:
        assert tiles[withheld] is None
