# ruff: noqa: F811 - the shared fixture is imported by name
# ERP readiness round 7 (SETUP-4, P3): the setup data set the AP account roles
# cd_ap_ext.account_code.grni_accrual / retention_payable to 990254 / 990255,
# which no chart holds. Nothing said so until a GRNI accrual or a retention
# bill failed at posting. A role is now refused when it is set to a code the
# chart does not hold, and the GRNI accrual checks its account when it is
# computed - before the confirm that posts - with a clear "set the account in
# configuration" message.
import pytest
from odoo import fields
from odoo.addons.cd_ap_ext.models.ap_gl import ap_account
from odoo.exceptions import UserError

from . import test_a08_m52_controls as _base

c = _base.c
issued_po = _base.issued_po

GRNI_PARAM = "cd_ap_ext.account_code.grni_accrual"
RETENTION_PARAM = "cd_ap_ext.account_code.retention_payable"


def test_an_ap_role_cannot_name_a_code_the_chart_does_not_hold(c):
    # the person configuring: a settings administrator (not a system step)
    admin = (
        c.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 AP settings admin",
                "login": "r7.ap.settings@r7.test",
                "group_ids": [(6, 0, [c.env.ref("base.group_system").id])],
            }
        )
    )
    icp = c.env["ir.config_parameter"].with_user(admin)
    assert not c.env["account.account"].search([("code", "=", "990299")])
    for param in (GRNI_PARAM, RETENTION_PARAM):
        with pytest.raises(UserError, match="not in the chart of accounts"), c.env.cr.savepoint():
            icp.set_param(param, "990299")
    # an existing account is accepted, and clearing the role is allowed
    icp.set_param(RETENTION_PARAM, c.a["grni_accrual"].code)
    icp.set_param(RETENTION_PARAM, False)


def test_an_unresolvable_role_says_to_set_it_in_configuration(c):
    icp = c.env["ir.config_parameter"].sudo()
    # a stale value already in the database (written before this guard; the
    # fixture's own chart holds a test 990254, so another missing code)
    assert not c.env["account.account"].search([("code", "=", "990298")])
    c.env.cr.execute(
        "UPDATE ir_config_parameter SET value = '990298' WHERE key = %s", (GRNI_PARAM,)
    )
    c.env.registry.clear_cache()
    assert icp.get_param(GRNI_PARAM) == "990298"
    with pytest.raises(
        UserError, match="'990298' is not in the chart.*set the account in configuration"
    ):
        ap_account(c.env, c.env.company, "grni_accrual")


def test_a_grni_accrual_is_refused_at_compute_not_at_posting(c):
    c.env.cr.execute("DELETE FROM ir_config_parameter WHERE key = %s", (GRNI_PARAM,))
    c.env.registry.clear_cache()
    issued_po(c, qty=5.0, price=200.0, received=5.0)
    today = fields.Date.context_today(c.env.user)
    a = c.env["fix.ap.grni.accrual"].with_user(c.acc1).create({"period_end": today})
    with pytest.raises(UserError, match="set the account in configuration"), c.env.cr.savepoint():
        a.with_user(c.acc1).action_compute()
    assert a.state != "computed" and not a.move_id
    # once finance names the account the accrual computes
    c.env["ir.config_parameter"].sudo().set_param(GRNI_PARAM, c.a["grni_accrual"].code)
    a.with_user(c.acc1).action_compute()
    assert a.state == "computed"
