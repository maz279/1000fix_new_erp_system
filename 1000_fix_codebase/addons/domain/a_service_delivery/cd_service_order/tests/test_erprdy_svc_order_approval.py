# ERP readiness fix wave (30 Nov 2026), stream svc - owner decision 4.
#
# fix.service.order.action_approve queued an order for repair on any
# entitlement. Free work no routed decision stands behind (a warranty no
# Warranty Officer verified, an AMC with the contract check off) is now a
# routed M63 request decided by a Service Commercial Approver who did not
# raise the order; an order whose basis IS a routed decision (verified
# warranty, approved estimate, approved goodwill/rework) is approved as before.
# Goodwill and rework approvals were already routed (fix.so.approval).
import itertools
from datetime import timedelta

import pytest
from odoo import fields
from odoo.exceptions import UserError

COMMERCIAL = "cd_service_order.group_so_commercial_approver"
_SEQ = itertools.count(1)


def _user(env, tag, groups=()):
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC SO %s %d" % (tag, n),
                "login": "erprdy.svc.so.%s.%d@svc.test" % (tag, n),
                "group_ids": [
                    (6, 0, [env.ref("base.group_user").id] + [env.ref(g).id for g in groups])
                ],
            }
        )
    )


@pytest.fixture
def wty(odoo_env):
    env = odoo_env
    n = next(_SEQ)
    ou = env["operating.unit"].search([], limit=1)
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create(
        {"code": "SVCE%d" % n, "legal_name": "SVC entity %d" % n, "company_id": env.company.id}
    )
    branch = env["fix.branch"].create(
        {
            "name": "SVC branch %d" % n,
            "code": "SVCBR%d" % n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    brand = env["fix.brand"].create({"name": "SvcBrand%d" % n, "code": "SVCB%d" % n})
    model = env["fix.device.model"].create({"name": "SvcPhone%d" % n, "brand_id": brand.id})
    customer = env["res.partner"].create({"name": "SVC warranty customer %d" % n})
    device = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": customer.id, "serial_number": "SVC-W-%d" % n}
    )
    today = fields.Date.context_today(env.user)
    warranty = env["fix.warranty"].create(
        {
            "device_id": device.id,
            "start_date": today - timedelta(days=30),
            "end_date": today + timedelta(days=300),
            "status": "active",
        }
    )
    clerk = _user(env, "clerk", ["cd_rbac_ext.group_ws_front_desk"])  # N1: the front desk

    def order():
        so = (
            env["fix.service.order"]
            .with_user(clerk)
            .create(
                {
                    "device_id": device.id,
                    "customer_id": customer.id,
                    "branch_id": branch.id,
                    "fault_description": "dead speaker",
                    "order_category": "warranty",
                }
            )
        )
        env.cr.execute(
            "UPDATE fix_service_order SET state='awaiting_approval' WHERE id=%s", (so.id,)
        )
        so.invalidate_recordset(["state"])
        return so

    return type("W", (), {"env": env, "warranty": warranty, "clerk": clerk, "order": order})


def test_free_work_on_an_unverified_warranty_is_approved_from_the_inbox(wty):
    env = wty.env
    approver = _user(env, "approver", [COMMERCIAL])
    so = wty.order()
    assert so._fix_zero_charge_basis() == "warranty cover"
    assert so._fix_unrouted_entitlement() == "an unverified warranty"
    with pytest.raises(UserError, match="approver's inbox"), env.cr.savepoint():
        so.with_user(approver).action_approve()
    so.with_user(wty.clerk).action_request_approval(justification="card on file")
    tasks = so.approval_request_id.task_ids
    assert wty.clerk not in tasks.mapped("assigned_user_id")
    tasks.filtered(lambda t: t.assigned_user_id == approver).with_user(approver).action_approve(
        comment="cover checked by phone with the brand"
    )
    so.invalidate_recordset()
    assert so.state == "approved" and so.approval_state == "approved"


def test_a_verified_warranty_is_the_routed_decision_and_needs_no_second_one(wty):
    env = wty.env
    wty.warranty._guarded().write({"verified_at": fields.Datetime.now()})
    so = wty.order()
    assert not so._fix_unrouted_entitlement()
    with pytest.raises(UserError, match="Nothing to approve"), env.cr.savepoint():
        so.with_user(wty.clerk).action_request_approval()
    so.with_user(wty.clerk).action_approve()
    so.invalidate_recordset()
    assert so.state == "approved"
