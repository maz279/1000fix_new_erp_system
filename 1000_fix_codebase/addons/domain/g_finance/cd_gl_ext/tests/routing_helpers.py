"""Shared test helpers for the routed finance approvals (ERP readiness wave,
30 Nov 2026, owner decision 4: every approve button goes through the M63
approval engine).

ROUTED lists, per module, every finance approve method that is now decided
only from the approver's inbox. The per-module suites call the real method
directly as a role holder and expect the engine's refusal, then take a real
record through the inbox."""

import pytest
from odoo import SUPERUSER_ID
from odoo.exceptions import AccessError, UserError

ACC_USER = "account.group_account_user"
ACC_MGR = "account.group_account_manager"
TAX_CFO = "cd_tax_engine_bd.group_tax_filing_approver"
DOFA_T4 = "cd_entity_config.group_dofa_tier_4"
CFO_BAND_PARAM = "cd_gl_ext.routed_approval_cfo_band"

ROUTED = {
    "cd_gl_ext": [
        ("fix.currency.rate.entry", "action_approve"),
        ("fix.gl.posting.rule", "action_approve"),
    ],
    "cd_fpa": [("fix.activity.rate", "action_approve")],
    "cd_ap_ext": [
        ("fix.ap.consignment.settlement", "action_approve"),
        ("fix.ap.match.tolerance", "action_approve"),
        ("fix.ap.vendor.statement", "action_sign_off"),
        ("fix.employee.advance", "action_approve"),
        ("fix.expense.card.transaction", "action_approve"),
        ("fix.expense.claim", "action_approve"),
        ("fix.expense.claim", "action_manager_approve"),
        ("fix.payment.run", "action_approve"),
        ("fix.vendor.note", "action_approve"),
    ],
    "cd_billing_engine": [
        ("fix.ar.ecl.rate", "action_approve"),
        ("fix.ar.refund", "action_authorise"),
        ("fix.claim.writeoff", "action_approve"),
        ("fix.credit.limit.change", "action_approve"),
    ],
    "cd_cash_position": [
        ("fix.bank.mandate", "action_approve"),
        ("fix.bank.matching.rule", "action_approve"),
        ("fix.cod.settlement", "action_approve_shortage"),
        ("fix.facility.amendment", "action_approve"),
        ("fix.facility.covenant", "action_approve"),
        ("fix.fx.conversion", "action_approve"),
        ("fix.imprest.topup", "action_approve"),
        ("fix.imprest.voucher", "action_approve"),
        ("fix.settlement.exception", "action_approve"),
    ],
    "cd_fixed_asset_ext": [
        ("fix.asset.depreciation.change", "action_approve"),
        ("fix.asset.verification.variance", "action_approve"),
        ("fix.capex.budget", "action_approve"),
        ("fix.capital.project", "action_approve"),
    ],
    "cd_settlement_ext": [("fix.revenue.presentation", "action_approve")],
    "cd_tax_engine_bd": [
        ("fix.marketplace.tax.model", "action_cfo_signoff"),
        ("fix.statutory.due.rule", "action_cfo_signoff"),
        ("fix.tax.parameter", "action_cfo_signoff"),
        ("fix.tax.rate", "action_cfo_signoff"),
        ("fix.vat.treatment", "action_cfo_signoff"),
        ("fix.tax.rate", "action_activate"),
        ("fix.mushak.correction", "action_approve"),
        ("fix.vat.return.amendment", "action_approve"),
        ("fix.withholding.line", "action_approve_correction"),
    ],
}


def role_user(env, login, groups=(), ou=None):
    """An internal user holding exactly these groups, in the company and the
    given operating unit (default: the company's first)."""
    ou = ou or env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    vals = {
        "name": login,
        "login": login,
        "group_ids": [(6, 0, [env.ref("base.group_user").id] + [env.ref(g).id for g in groups])],
        "company_ids": [(6, 0, env.company.ids)],
        "company_id": env.company.id,
    }
    if ou and "assigned_operating_unit_ids" in env["res.users"]._fields:
        vals["assigned_operating_unit_ids"] = [(6, 0, ou.ids)]
        vals["default_operating_unit_id"] = ou.id
    return env["res.users"].with_context(no_reset_password=True).create(vals)


def assert_routed_models(env, module):
    """Every listed model carries the routed mixin and refuses a direct call
    of its approve method by a role holder (no inbox task)."""
    holder = role_user(env, "routing_%s_holder" % module, [ACC_USER, ACC_MGR, TAX_CFO])
    for model, method in ROUTED[module]:
        Model = env[model]
        assert issubclass(type(Model), env.registry["fix.finance.routed.mixin"]), model
        assert Model._approval_routed, model
        assert Model._approval_domain, model
        assert "approval_request_id" in Model._fields, model
        record = Model.sudo().search([], limit=1) or Model.browse(0)
        with pytest.raises(UserError, match="approver's inbox"):
            getattr(record.with_user(holder), method)()


def inbox_task(record, user):
    return record.approval_request_id.task_ids.filtered(
        lambda t: t.state == "pending" and t.assigned_user_id == user
    )


def assigned(record):
    return record.approval_request_id.task_ids.mapped("assigned_user_id")


def request(record, requester, justification=None):
    """Raise the M63 request (unless one is already pending)."""
    if record.approval_state != "pending":
        if requester.id == SUPERUSER_ID:
            # a record the suite set up as the system: the system requests
            record.sudo().action_request_approval(justification=justification)
        else:
            record.with_user(requester).action_request_approval(justification=justification)


def approve_routed(record, approver, requester=None, justification=None):
    """Request as `requester` (default: the record's creator) and decide it
    from `approver`'s inbox; the record's own approve method runs there.
    Returns the deciding task."""
    request(record, requester or record.create_uid, justification)
    task = inbox_task(record, approver)
    assert task, "%s received no inbox task for %s (routed to %s)" % (
        approver.name,
        record.display_name,
        ", ".join(assigned(record).mapped("name")),
    )
    task.with_user(approver).action_approve()
    return task


def assert_maker_refused(record, maker, requester=None):
    """The maker is never routed the request, and even holding a task (a
    forged context) is refused by segregation of duties. When the maker is
    the only holder of the deciding role, the request itself is refused
    (nobody else can decide): the maker is still never asked."""
    try:
        with record.env.cr.savepoint():
            request(record, requester or record.create_uid)
    except UserError as exc:
        assert "No one can approve" in str(exc), exc
        assert maker in record.sudo()._fin_makers() | (requester or record.create_uid)
        return
    assert maker not in assigned(record), "%s (a maker) received %s" % (
        maker.name,
        record.display_name,
    )
    task = record.approval_request_id.task_ids[:1]
    with pytest.raises(UserError, match="Segregation"):
        record.with_user(maker).with_context(fix_approval_task=task)._fin_check_routed_decision()


def assert_cannot_approve(record, user, requester=None):
    """`user` cannot approve `record`: no request can be raised for it (it does
    not await a decision), or the request is not routed to them, or their
    decision from the inbox is refused."""
    try:
        with record.env.cr.savepoint():
            request(record, requester or record.create_uid)
    except UserError:
        return
    task = inbox_task(record, user)
    if not task:
        return
    with pytest.raises((UserError, AccessError)), record.env.cr.savepoint():
        task.with_user(user).action_approve()


def assert_not_routed_to(record, user, requester=None):
    """A user without the deciding role gets no task."""
    request(record, requester or record.create_uid)
    assert user not in assigned(record), "%s received %s" % (user.name, record.display_name)
