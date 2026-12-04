"""ERP readiness round 6 (PLAT4-4, P1 role holder; closes D4): a form's
many2one picker read the related register in the caller's own rights and
did not catch AccessError, so the WHOLE form failed - on a blank New form
(the picker's options) and on an existing record (its current value).

Confirmed on fix_real as real role holders, re-created here with their
exact group sets (plat4/user_groups.txt): the cashier on New Trade-in and
the e-waste collection (fix.data.wipe.certificate), the branch manager on
the rental retirement (the wipe certificate) and the HSE permit
(fix.hse.jsa), the payroll release holder on New payslip
(fix.statutory.pack), the recruiting administrator on New job requisition
and candidate (fix.org.position, fix.job.posting), and branch managers,
DOFA holders and the training officer opening an existing employee
(version_id).

Now a register the caller may not read gives an empty picker marked
restricted, an existing value shows its name only (read sudo, name only),
and the form never fails.
"""

import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

_SEQ = itertools.count(1)

CASHIER = (
    "base.group_partner_manager cd_front_desk.group_fd_cashier cd_front_desk.group_fd_queue_agent "
    "cd_quotation.group_quotation_user cd_rbac_ext.group_ws_front_desk "
    "cd_service_order.group_so_cashier"
)
BRANCH_MANAGER = (
    "cd_entity_config.group_dofa_tier_1 cd_entity_config.group_dofa_tier_2 "
    "cd_facility.group_branch_operations_lead cd_facility.group_facility_manager "
    "cd_front_desk.group_fd_branch_manager cd_party_master.group_party_registration_lm "
    "cd_quotation.group_bid_coordinator cd_quotation.group_quotation_manager "
    "cd_quotation.group_quotation_user cd_wms_structure.group_inventory_approver_branch "
    "cd_wms_structure.group_stock_cost_viewer hr_holidays.group_hr_holidays_responsible"
)
PAYROLL_RELEASE = (
    "account.group_account_invoice account.group_account_manager "
    "cd_entity_config.group_dofa_tier_3 cd_front_desk.group_fd_branch_manager "
    "cd_payroll_bd.group_payroll_release cd_rental_asset.group_rental_officer "
    "cd_service_order.group_so_commercial_approver"
)
RECRUITING_ADMIN = (
    "cd_entity_config.group_dofa_tier_5 cd_facility.group_operations_director "
    "cd_itsm.group_itsm_agent cd_rbac_ext.group_fix_sod_exception_approver "
    "cd_rbac_ext.group_ws_administration hr_holidays.group_hr_holidays_responsible"
)
DOFA = (
    "cd_entity_config.group_dofa_tier_3 cd_facility.group_facility_manager "
    "cd_grc.group_grc_risk_owner cd_rental_asset.group_rental_csh "
    "hr_holidays.group_hr_holidays_responsible"
)
TRAINING = "cd_competency.group_training cd_knowledge.group_knowledge_author"

NEW_FORM_CASES = [
    ("cashier", CASHIER, "fix.tradein.request", "fix.data.wipe.certificate"),
    ("cashier", CASHIER, "fix.ewaste.collection", "fix.data.wipe.certificate"),
    ("branch_manager", BRANCH_MANAGER, "fix.rental.retirement", "fix.data.wipe.certificate"),
    ("branch_manager", BRANCH_MANAGER, "fix.hse.permit", "fix.hse.jsa"),
    ("payroll_release", PAYROLL_RELEASE, "fix.payslip", "fix.statutory.pack"),
    ("recruiting_admin", RECRUITING_ADMIN, "fix.job.requisition", "fix.org.position"),
    ("recruiting_admin", RECRUITING_ADMIN, "fix.candidate", "fix.job.posting"),
]


class FakeRequest:
    def __init__(self, env):
        self.env = env


def _form(env, **kw):
    with mock.patch.object(api, "request", FakeRequest(env)):
        fn = api.P03GenericApiController.model_form
        fn = getattr(fn, "original_endpoint", None) or fn
        return fn(api.P03GenericApiController(), **kw)


def _holder(env, label, groups):
    ids = [env.ref("base.group_user").id]
    for xmlid in groups.split():
        group = env.ref(xmlid, raise_if_not_found=False)
        if group:
            ids.append(group.id)
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 %s %d" % (label, n),
                "login": "r6.picker.%s.%d@r6.test" % (label, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def _links(env, model, comodel):
    return [
        {"name": name}
        for name, field in env[model]._fields.items()
        if field.type in ("many2one", "many2many") and field.comodel_name == comodel
    ]


@pytest.mark.parametrize(("label", "groups", "model", "comodel"), NEW_FORM_CASES)
def test_a_blank_new_form_opens_with_a_restricted_picker(odoo_env, label, groups, model, comodel):
    env = odoo_env
    if model not in env or comodel not in env or model not in api.SURFACES:
        pytest.skip("%s / %s is not installed" % (model, comodel))
    fields = _links(env, model, comodel)
    assert fields, "%s has no link to %s" % (model, comodel)
    user = _holder(env, label, groups)
    assert not env[comodel].with_user(user).has_access("read"), "the case needs a non-reader"
    result = _form(env(user=user.id), model=model, fields=fields)
    assert "error" not in result, result.get("error")
    entries = {f["name"]: f for f in result["fields"]}
    for spec in fields:
        assert entries[spec["name"]]["choices"] == []
        assert entries[spec["name"]].get("restricted")


@pytest.mark.parametrize(
    ("label", "groups"),
    [("branch_manager", BRANCH_MANAGER), ("dofa", DOFA), ("training", TRAINING)],
)
def test_an_existing_employee_opens_for_a_non_hr_holder(odoo_env, label, groups):
    env = odoo_env
    employee = env["hr.employee"].create({"name": "R6 Picker Employee %d" % next(_SEQ)})
    user = _holder(env, label, groups)
    spec = [{"name": "name"}, {"name": "version_id"}, {"name": "job_title"}]
    spec = [s for s in spec if s["name"] in env["hr.employee"]._fields]
    result = _form(env(user=user.id), model="hr.employee", fields=spec, record_id=employee.id)
    if result.get("error") and "not available" in result["error"]:
        pytest.skip("this role does not open the employee form: %s" % result["error"])
    assert "error" not in result, result.get("error")
    record = result["record"]
    assert record["name"] == employee.name
    if "version_id" in record and employee.version_id:
        assert record["version_id"]["id"] == employee.version_id.id
