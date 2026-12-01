# ruff: noqa: F811 - the shared pytest fixture is imported by name and taken as an argument
# ERP readiness round 2 (1 Dec 2026), owner decision 4: a project scope change
# is decided from a Project Sponsor's M63 inbox. Submitting it is the
# request; the requester and the project's delivery team are never routed it
# and are refused if a task reaches them; an inbox rejection rejects it with
# the sponsor's reason; withdrawing it closes the request.
import pytest
from odoo.addons.cd_ppm.tests.test_m67_capture_live import _active, w  # noqa: F401
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import AccessError, UserError


def _change(w, project, cost=25000.0):
    change = (
        w.env["fix.project.change"]
        .with_user(w.pm)
        .create(
            {
                "project_id": project.id,
                "title": "Add a branch",
                "description": "Extend to Rajshahi",
                "justification": "Client variation 3",
                "cost_impact": cost,
            }
        )
    )
    change.with_user(w.pm).action_submit()
    return change


def test_submitting_routes_the_change_to_a_sponsor_and_never_the_requester(w):
    change = _change(w, _active(w))
    assert change.approval_state == "pending"
    assert change.approval_request_id.amount == 25000.0
    routed = assigned(change)
    assert w.sponsor in routed and w.sponsor2 in routed
    assert w.pm not in routed and w.pm2 not in routed
    with pytest.raises(UserError, match="approver's inbox"), w.env.cr.savepoint():
        change.with_user(w.sponsor).action_approve()
    # a task forged to the requester is refused at the decision
    change.approval_request_id.sudo()._open_tasks([(w.pm, None)])
    with pytest.raises((UserError, AccessError)), w.env.cr.savepoint():
        inbox_task(change, w.pm).with_user(w.pm).action_approve()
    approve_via_inbox(change, w.sponsor2)
    assert change.state == "approved" and change.decided_by_id == w.sponsor2


def test_an_inbox_rejection_rejects_the_change_with_the_reason(w):
    change = _change(w, _active(w))
    inbox_task(change, w.sponsor).with_user(w.sponsor).action_reject(comment="No budget left")
    change.invalidate_recordset()
    assert (change.state, change.approval_state, change.decision_note) == (
        "rejected",
        "rejected",
        "No budget left",
    )
    assert change.decided_by_id == w.sponsor


def test_withdrawing_the_change_closes_its_request(w):
    change = _change(w, _active(w))
    req = change.approval_request_id
    change.with_user(w.pm).action_withdraw()
    assert change.state == "withdrawn" and change.approval_state == "none"
    assert req.state == "voided"
