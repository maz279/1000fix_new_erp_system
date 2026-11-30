# ERP readiness fix wave (30 Nov 2026), stream scm: every M15/M41 approval is
# an M63 request (owner decision 4), stock on hand is read by the roles that
# work stock only (owner decision 2), and the report registry lists each
# report once. Run as NON-ADMIN users; the superuser only sets the world up.
import pytest
from odoo.exceptions import AccessError, UserError, ValidationError

from . import test_a06_m41_controls as base
from .conftest import inbox

wms = base.wms
REFUSED = (UserError, AccessError, ValidationError)
TRANSFER = "cd_inventory.transfer_approval_threshold"


def refused(inv, fn, match=None):
    with pytest.raises(REFUSED, match=match), inv.env.cr.savepoint():
        fn()
        inv.env.flush_all()


def assignees(record):
    return record.sudo().approval_request_id.task_ids.mapped("assigned_user_id")


# ============================================================ transfers
def test_a_submitted_transfer_is_routed_to_the_approvers_not_the_requester(inv):
    trf = inv.transfer(inv.keeper)
    trf.with_user(inv.keeper).action_submit()
    assert trf.state == "submitted" and trf.approval_state == "pending"
    routed = assignees(trf)
    assert inv.controller in routed and inv.controller2 in routed
    assert inv.keeper not in routed and inv.clerk not in routed
    assert trf.sudo().approval_request_id.amount == pytest.approx(trf.sudo().transfer_value)
    # a holder of the role cannot approve it by the button either
    refused(inv, lambda: trf.with_user(inv.controller).action_approve(), "approver's inbox")
    inbox(trf, inv.controller)
    assert (trf.state, trf.approved_by_id, trf.approval_state) == (
        "approved",
        inv.controller,
        "approved",
    )


def test_a_controller_who_requests_a_transfer_is_never_routed_it(inv):
    trf = inv.transfer(inv.controller)
    trf.with_user(inv.controller).action_submit()
    assert inv.controller not in assignees(trf) and inv.controller2 in assignees(trf)
    refused(inv, lambda: inbox(trf, inv.controller), "was not routed")


def test_an_inbox_rejection_cancels_the_transfer(inv):
    trf = inv.transfer(inv.keeper)
    trf.with_user(inv.keeper).action_submit()
    task = trf.sudo().approval_request_id.task_ids.filtered(
        lambda t: t.assigned_user_id == inv.controller
    )
    task.with_user(inv.controller).action_reject(comment="wrong hub")
    assert (trf.state, trf.approval_state) == ("cancelled", "rejected")


def test_cancelling_a_submitted_transfer_withdraws_its_request(inv):
    trf = inv.transfer(inv.keeper)
    trf.with_user(inv.keeper).action_submit()
    request = trf.sudo().approval_request_id
    trf.with_user(inv.keeper).action_cancel()
    assert trf.state == "cancelled" and request.state == "voided"
    assert not request.task_ids.filtered(lambda t: t.state == "pending")


def test_d8_a_known_small_transfer_still_auto_approves_with_no_request(inv):
    inv.env["ir.config_parameter"].sudo().set_param(TRANSFER, "50000")
    trf = inv.transfer(inv.keeper, qty=2.0)  # 2 x BDT 500, well inside BDT 50,000
    trf.with_user(inv.keeper).action_submit()
    assert trf.state == "approved" and trf.approval_state == "none"
    assert not trf.sudo().approval_request_id


# ============================================================ RTV / class change
def test_an_rtv_is_approved_from_the_inbox_only(inv):
    rtv = inv.rtv(inv.keeper, rtv_ref="RMA-ERP")
    refused(inv, lambda: rtv.with_user(inv.controller).action_approve(), "approver's inbox")
    rtv.with_user(inv.keeper).action_submit()
    assert rtv.approval_state == "pending" and inv.keeper not in assignees(rtv)
    refused(inv, lambda: inbox(rtv, inv.keeper), "was not routed")
    inbox(rtv, inv.controller)
    assert rtv.state == "approved" and rtv.approved_by_id == inv.controller


def _class_change(inv, user):
    inv.stock(inv.part, inv.central, 2.0, 500.0, cls="consignment")
    return (
        inv.env["fix.stock.class.change"]
        .with_user(user)
        .create(
            {
                "part_id": inv.part.id,
                "location_id": inv.central.id,
                "from_class": "consignment",
                "to_class": "owned",
                "qty": 1.0,
                "reason": "bought from the consignor",
            }
        )
    )


def test_a_class_change_moves_stock_only_on_an_inbox_approval(inv):
    change = _class_change(inv, inv.keeper)
    change.with_user(inv.keeper).action_submit()
    assert change.approval_state == "pending"
    refused(inv, lambda: change.with_user(inv.controller).action_approve(), "approver's inbox")
    assert inv.qty(inv.part, inv.central, "consignment") == 2.0
    inbox(change, inv.controller)
    assert change.state == "done"
    assert inv.qty(inv.part, inv.central, "consignment") == 1.0


def test_an_inbox_rejection_rejects_the_class_change(inv):
    change = _class_change(inv, inv.keeper)
    change.with_user(inv.keeper).action_submit()
    task = change.sudo().approval_request_id.task_ids.filtered(
        lambda t: t.assigned_user_id == inv.controller
    )
    task.with_user(inv.controller).action_reject(comment="no purchase order")
    assert change.state == "rejected"
    assert inv.qty(inv.part, inv.central, "consignment") == 2.0


# ============================================================ uncosted stock
def _uncosted(inv):
    part = inv.env["fix.spare.part"].create(
        {"name": "ERP Uncosted", "part_number": "ERPZ-" + inv.tag}
    )
    inv.stock(part, inv.central, 3.0, 0.0)
    return part


def test_an_uncosted_release_is_approved_from_the_inbox(inv):
    part = _uncosted(inv)
    rel = (
        inv.env["fix.stock.uncosted.release"]
        .with_user(inv.keeper)
        .create(
            {
                "part_id": part.id,
                "location_id": inv.central.id,
                "qty": 2.0,
                "reason": "job waiting; Finance prices it this week",
            }
        )
    )
    rel.with_user(inv.keeper).action_submit()
    assert rel.approval_state == "pending" and inv.keeper not in assignees(rel)
    refused(inv, lambda: rel.with_user(inv.controller).action_approve(), "approver's inbox")
    inbox(rel, inv.controller)
    assert rel.state == "approved"


def test_an_uncosted_issue_is_requested_and_decided_in_the_inbox(inv):
    from odoo.addons.cd_inventory.tests.test_a06erp_m15 import _set_state

    _set_state(inv.env, inv.job(), "in_repair")
    part = _uncosted(inv)
    issue = inv.issue(inv.keeper, part=part, scanned_code=part.part_number)
    refused(inv, lambda: issue.with_user(inv.controller).action_approve_zero_cost(), "inbox")
    issue.with_user(inv.keeper).action_request_approval(justification="job waiting")
    assert inv.controller in assignees(issue) and inv.keeper not in assignees(issue)
    inbox(issue, inv.controller)
    assert issue.zero_cost_approved_by_id == inv.controller
    # costed stock needs no such approval: nothing to request
    costed = inv.issue(inv.keeper)
    refused(inv, lambda: costed.with_user(inv.keeper).action_request_approval(), "Nothing")


# ============================================================ put-away override
def test_a_withdrawn_override_takes_its_request_with_it(wms):
    w = wms
    pa = (
        w.env["fix.wms.putaway"]
        .with_user(w.operator)
        .create({"part_id": w.wpart.id, "qty": 2, "receipt_line_id": w.grn_line.id})
    )
    target = w.hbin if pa.directed_bin_id != w.hbin else w.bin2
    pa.with_user(w.operator).write({"to_bin_id": target.id, "override_reason": "closer"})
    assert pa.override_state == "pending" and pa.approval_state == "pending"
    request = pa.sudo().approval_request_id
    assert w.supervisor in assignees(pa) and w.operator not in assignees(pa)
    pa.with_user(w.operator).action_direct()  # back to the directive
    assert pa.override_state == "none" and request.state == "voided"


# ============================================================ decision 2: read scope
def test_stock_on_hand_is_read_by_stock_roles_not_every_employee(inv):
    row = inv.bucket(inv.part, inv.central)
    with pytest.raises(AccessError):
        row.with_user(inv.clerk).read(["qty"])
    with pytest.raises(AccessError):
        inv.env["fix.inventory.valuation.suspense"].with_user(inv.clerk).search([], limit=1)
    assert row.with_user(inv.keeper).read(["qty"])[0]["qty"] == row.qty
    assert row.with_user(inv.operator).read(["qty"])


# ============================================================ M15 report registry
def test_the_ageing_report_is_listed_once():
    from odoo.addons.cd_p03_portal.controllers.a06 import m15

    registry = next(v for v in vars(m15).values() if isinstance(v, dict) and "ageing" in v)
    assert "ageeing" not in registry
    assert list(registry.values()).count(registry["ageing"]) == 1


def test_the_technician_roles_carry_the_van_technician_grant(inv):
    tech = inv.env.ref("cd_wms_structure.group_van_technician")
    for role in ("role_r10", "role_r11", "role_r12"):
        assert tech in inv.env.ref("cd_rbac_ext." + role).group_ids
