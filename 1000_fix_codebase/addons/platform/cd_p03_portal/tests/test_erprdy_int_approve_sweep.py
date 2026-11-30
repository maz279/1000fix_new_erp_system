# ERP readiness integration (30 Nov 2026), item 4: approve buttons on routed
# models. Owner decision 4 routes every approve method through the M63 engine;
# a model's routed approve method (its `_approval_apply_method`) refuses a press
# outside an inbox task, so a workspace button calling it is dead. The area
# controllers (the /p03/model/action whitelist, read from the live SURFACES)
# now offer Request / Recall for these instead.
#
# The sweep invariant: no surface whitelists the routed apply method of a model
# that inherits the engine with `_approval_routed`, except
#   * SCREEN_DECIDE: the approve method itself decides the caller's OWN pending
#     inbox task (platform M30 and the A09 people models: _platform_screen_decide
#     / _people_screen_decide), so the button is a real inbox decision;
#   * REFUSAL_KEPT: finance models with no screen button left, whose endpoint
#     refusal ("approved from the approver's inbox") the fin suites assert.
import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as g

SCREEN_DECIDE = {
    ("fix.org.change", "action_approve"),
    ("fix.dr.drill", "action_sign_off"),
    ("fix.hr.additional.assignment", "action_approve"),
    ("fix.hse.emergency.plan", "action_approve"),
    ("fix.hse.procedure", "action_approve"),
    ("fix.kpi.definition", "action_approve"),
    ("fix.payroll.gratuity.opening", "action_approve"),
    ("fix.pf.member", "action_approve"),
    ("fix.talent.referral", "action_approve_reward"),
    ("fix.training.plan", "action_approve"),
    ("fix.hse.permit", "action_authorise"),
    ("fix.ojt.record", "action_sign_off"),
}
REFUSAL_KEPT = {
    ("fix.activity.rate", "action_approve"),
    ("fix.ap.consignment.settlement", "action_approve"),
    ("fix.ap.match.tolerance", "action_approve"),
    ("fix.ar.ecl.rate", "action_approve"),
    ("fix.asset.depreciation.change", "action_approve"),
    ("fix.asset.verification.variance", "action_approve"),
    ("fix.bank.mandate", "action_approve"),
    ("fix.bank.matching.rule", "action_approve"),
    ("fix.capex.budget", "action_approve"),
    ("fix.capital.project", "action_approve"),
    ("fix.cod.settlement", "action_approve_shortage"),
    ("fix.currency.rate.entry", "action_approve"),
    ("fix.employee.advance", "action_approve"),
    ("fix.estimate", "action_dofa_approve"),
    ("fix.expense.card.transaction", "action_approve"),
    ("fix.expense.claim", "action_approve"),
    ("fix.facility.amendment", "action_approve"),
    ("fix.facility.covenant", "action_approve"),
    ("fix.fx.conversion", "action_approve"),
    ("fix.gl.posting.rule", "action_approve"),
    ("fix.imprest.topup", "action_approve"),
    ("fix.imprest.voucher", "action_approve"),
    ("fix.mdf.claim", "action_approve"),
    ("fix.mushak.correction", "action_approve"),
    ("fix.partner.audit", "action_approve"),
    ("fix.partner.deal", "action_approve"),
    ("fix.payment.run", "action_approve"),
    ("fix.revenue.presentation", "action_approve"),
    ("fix.settlement.exception", "action_approve"),
    ("fix.vat.return.amendment", "action_approve"),
    ("fix.vendor.note", "action_approve"),
    ("fix.withholding.line", "action_approve_correction"),
    ("fix.ap.vendor.statement", "action_sign_off"),
    ("fix.ar.refund", "action_authorise"),
    ("fix.marketplace.tax.model", "action_cfo_signoff"),
    ("fix.statutory.due.rule", "action_cfo_signoff"),
    ("fix.tax.parameter", "action_cfo_signoff"),
    ("fix.tax.rate", "action_cfo_signoff"),
    ("fix.vat.treatment", "action_cfo_signoff"),
}

# what this integration changed: (model, the dead approve method, must offer)
CHANGED = [
    ("fix.data.recovery.case", "action_approve_credit", {"action_request_approval"}),
    ("fix.data.retention.hold", "action_approve", {"action_request_approval"}),
    ("fix.warranty.transfer", "action_approve", {"action_request_approval"}),
    ("fix.claim.writeoff", "action_approve", {"action_request_approval"}),
    ("fix.ssp", "action_approve", {"action_submit"}),
    ("fix.contract.modification", "action_approve", {"action_submit"}),
    ("fix.subscription", "action_approve_contract_value", {"action_request_contract_value"}),
    ("fix.credit.limit.change", "action_approve", {"action_request_approval"}),
    ("fix.device.population.change", "action_approve", {"action_request_approval"}),
    ("fix.device.eol.decision", "action_approve", {"action_request"}),
    ("fix.disposal.batch", "action_approve", {"action_submit"}),
    ("fix.document.template", "action_approve", {"action_request_approval"}),
    ("fix.iot.maintenance.window", "action_approve", {"action_request"}),
    ("fix.sod.mitigation", "action_approve", {"action_request_approval"}),
]


@pytest.mark.parametrize("model,method,asks", CHANGED, ids=[c[0] for c in CHANGED])
def test_a_routed_approve_is_requested_and_recalled_not_pressed(odoo_env, model, method, asks):
    cls = type(odoo_env[model])
    assert cls._approval_routed, "%s is not routed through the engine" % model
    actions = g.SURFACES[model]["actions"]
    assert method not in actions
    assert asks <= actions
    assert "action_recall_approval" in actions


def test_m30_drills_and_org_changes_can_be_requested_and_recalled(odoo_env):
    for model in ("fix.dr.drill", "fix.org.change"):
        assert {"action_request_approval", "action_recall_approval"} <= g.SURFACES[model]["actions"]


def test_no_surface_offers_a_dead_routed_approve(odoo_env):
    offending = []
    for model, conf in g.SURFACES.items():
        if model not in odoo_env:
            continue
        cls = type(odoo_env[model])
        if not getattr(cls, "_approval_routed", False):
            continue
        apply = getattr(cls, "_approval_apply_method", None)
        offered = apply and apply in (conf.get("actions") or set())
        if offered and (model, apply) not in SCREEN_DECIDE | REFUSAL_KEPT:
            offending.append((model, apply))
    assert not offending, offending
