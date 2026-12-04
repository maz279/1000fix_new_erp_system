# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
"""ERP readiness round 6 (SCM4-2): a stock transfer's approval went to 42
approvers across the country - each approver role with no holder at the
transfer's unit fell back company-wide on its own (APPROVER_BRANCH_GROUP),
and 38 of them could not even open the transfer. Now the holders of any
approver role at the sending or receiving unit decide it; company-wide
only when neither unit has one.
"""

from .conftest import IC
from .test_erprdy_r6_inter_ou_transfer import _transfer, _unit_user, w  # noqa: F401

BRANCH_APPROVER = "cd_wms_structure.group_inventory_approver_branch"


def test_a_transfer_goes_to_the_approvers_of_its_two_units_only(w):
    far_approver = _unit_user(w, "ba7", w.ou7, BRANCH_APPROVER)
    far_controller = _unit_user(w, "ic7", w.ou7, IC)
    transfer = _transfer(w)
    transfer.with_user(w.sender).action_submit()
    assert transfer.state == "submitted"
    assignees = transfer.approval_request_id.task_ids.mapped("assigned_user_id")
    assert (w.ctl1 | w.ctl4) <= assignees
    assert not (assignees & (far_approver | far_controller | w.outsider))
    # every assignee can open what they decide
    for user in assignees:
        assert transfer.with_user(user).read(["state"])


def test_with_no_approver_at_either_unit_it_goes_company_wide(w):
    transfer = _transfer(w)
    w.ctl1.sudo().write(
        {"assigned_operating_unit_ids": [(6, 0, w.ou7.ids)], "default_operating_unit_id": w.ou7.id}
    )
    w.ctl4.sudo().write(
        {"assigned_operating_unit_ids": [(6, 0, w.ou7.ids)], "default_operating_unit_id": w.ou7.id}
    )
    both = w.ou | w.ou4
    others = (
        w.env.ref(IC).sudo().all_user_ids | w.env.ref(BRANCH_APPROVER).sudo().all_user_ids
    ).filtered(lambda u: u.assigned_operating_unit_ids & both)
    others.write(
        {"assigned_operating_unit_ids": [(6, 0, w.ou7.ids)], "default_operating_unit_id": w.ou7.id}
    )
    transfer.with_user(w.sender).action_submit()
    assignees = transfer.approval_request_id.task_ids.mapped("assigned_user_id")
    assert w.ctl1 in assignees and w.ctl4 in assignees
