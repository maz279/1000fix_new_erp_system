# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), stream cx:
#   D7  the Party 360 board opens for a seller / contact-centre agent (no
#       finance role) and shows the credit HOLD, never the limit;
#   D9  the customer 360 links (party / service order / AR invoice ->
#       complaints, surveys, conversations, loyalty) and the board's counts;
#   D11 a complaint whose severity no SLA rule covers takes the configured
#       fallback policy, and says so (chatter + readiness) when there is none.
import pytest
from odoo.addons.cd_contact_centre.tests.test_contact_live import (  # noqa: F401
    _conv,
    _customer_with_order,
    env,
)
from odoo.addons.cd_cx_feedback.models.fix_complaint_sla_fallback import PARAM_FALLBACK_SLA_CODE
from odoo.addons.cd_p03_portal.controllers.a03.m33 import party_360


def _user(env, login, *groups):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ERPRDY %s" % login,
                "login": "erprdy-cx-360-%s" % login,
                "group_ids": [(6, 0, [env.ref(g).id for g in ("base.group_user", *groups)])],
            }
        )
    )


def _complaint(env, world, severity="major"):
    return env["fix.complaint"].create(
        {
            "name": "ERPRDY complaint",
            "customer_id": world.customer.id,
            "service_order_id": world.order.id,
            "operating_unit_id": env["operating.unit"].search([], limit=1).id,
            "severity": severity,
            "description": "AC still not cooling",
        }
    )


@pytest.mark.parametrize(
    "groups",
    [("sales_team.group_sale_salesman",), ()],
    ids=["salesman", "plain-agent"],
)
def test_d7_party_360_opens_without_finance_rights_and_shows_hold_only(env, groups):
    world = _customer_with_order(env, phone="01811222401")
    world.customer.customer_rank = 1
    profile = env["fix.credit.profile"].create({"customer_id": world.customer.id})
    profile.action_toggle_hold(reason="overdue")
    viewer = _user(env, "v%d" % len(groups), *groups)
    assert not viewer.has_group("account.group_account_invoice")
    board = party_360(env(user=viewer.id), limit=500)
    row = next(r for r in board["rows"] if r["party"] == world.customer.name)
    assert row["credit_hold"] == "hold"
    assert "credit_limit" not in board["cols"]


def test_d9_records_reach_the_party_order_and_invoice(env):
    world = _customer_with_order(env, phone="01811222402")
    complaint = _complaint(env, world)
    conv = _conv(env, channel="voice", customer_id=world.customer.id)
    complaint.sudo()._guarded().write({"conversation_id": conv.id})
    complaint.write({"service_order_id": world.order.id})
    assert complaint in world.customer.complaint_ids
    assert complaint in world.order.complaint_ids
    assert conv in world.customer.conversation_ids
    assert conv in world.order.conversation_ids  # the complaint's conversation follows its order
    invoice = env["fix.ar.invoice"].create(
        {
            "customer_id": world.customer.id,
            "operating_unit_id": env["operating.unit"].search([], limit=1).id,
            "source_model": "fix.service.order",
            "source_id": world.order.id,
        }
    )
    assert complaint in invoice.complaint_ids
    assert "loyalty_account_ids" in world.customer._fields
    assert "loyalty_ledger_ids" in world.order._fields
    assert "loyalty_redemption_ids" in invoice._fields
    world.customer.customer_rank = 1
    board = party_360(env, limit=500)
    row = next(r for r in board["rows"] if r["party"] == world.customer.name)
    assert row["complaints"] == 1 and row["conversations"] == 1 and row["orders"] == 1


def test_d11_no_sla_rule_takes_the_fallback_or_warns(env):
    env["fix.complaint.sla.rule"].sudo().search([]).write({"active": False})
    env["fix.sla.policy"].sudo().search([]).write({"active": False})
    world = _customer_with_order(env, phone="01811222403")
    bare = _complaint(env, world)
    assert not bare.sla_policy_id
    assert any("No SLA clock" in (m.body or "") for m in bare.message_ids)
    warnings = env["fix.complaint"].readiness_warnings()
    assert any("major complaint runs with no SLA clock" in w for w in warnings)
    fallback = (
        env["fix.sla.policy"]
        .sudo()
        .create(
            {
                "code": "CXFALLBK",
                "service_type": env["fix.sla.policy"]._fields["service_type"].selection[0][0],
                "name": "Complaint fallback (business-set)",
                "response_hours": 4.0,
                "resolution_hours": 48.0,
            }
        )
    )
    env["ir.config_parameter"].sudo().set_param(PARAM_FALLBACK_SLA_CODE, "CXFALLBK")
    assert env["fix.complaint"].readiness_warnings() == []
    covered = _complaint(env, world)
    assert covered.sla_policy_id == fallback
    assert covered.sla_instance_ids
