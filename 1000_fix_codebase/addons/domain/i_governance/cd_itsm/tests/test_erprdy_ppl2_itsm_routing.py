# ruff: noqa: F811 - the shared pytest fixture is imported by name and taken as an argument
# ERP readiness round 2 (1 Dec 2026), owner decision 4: the M66 standard-change
# template authorisation and the IT asset write-off's second person go
# through the M63 approval engine. Proved as non-admin users: the direct press
# is refused, the request reaches a Change Manager or CAB member who is not
# the maker, the inbox decides (approve, reject, recall), and a task that
# reached the maker anyway is refused.
import pytest
from odoo.addons.cd_itsm.tests.test_a12f_m66_finish import asset, c, refused  # noqa: F401
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError


def _template(c):
    return (
        c.env["fix.itsm.change.template"]
        .with_user(c.agent)
        .create(
            {
                "code": "PPL2-STD-%d" % c.env["fix.itsm.change.template"].search_count([]),
                "name": "Rotate a log file",
                "implementation_plan": "Rotate the log",
                "test_plan": "Tail the new log",
                "rollback_plan": "Restore the previous log",
                "risk_probability": "1",
                "risk_impact": "2",
            }
        )
    )


def test_a_template_author_is_refused_even_if_a_task_reaches_him(c):
    tpl = _template(c)
    tpl.with_user(c.agent).action_request_approval()
    routed = assigned(tpl)
    assert c.cm in routed and c.cab in routed and c.agent not in routed
    # a CAB member who wrote nothing decides; a task forged to the author is refused
    tpl.approval_request_id.sudo()._open_tasks([(c.agent, None)])
    with pytest.raises(UserError), c.env.cr.savepoint():
        inbox_task(tpl, c.agent).with_user(c.agent).action_approve()
    # an edit of what is being authorised voids the pending request
    tpl.with_user(c.agent).write({"rollback_plan": "Restore from backup"})
    assert tpl.approval_state == "none" and tpl.state == "draft"
    tpl.with_user(c.agent).action_request_approval()
    approve_via_inbox(tpl, c.cab2)
    assert tpl.state == "authorised" and tpl.authorised_by_id == c.cab2


def test_a_write_off_is_refused_from_the_inbox_and_can_be_recalled(c):
    a = asset(c)
    a.with_user(c.agent).action_retire(wipe_certificate="WIPE-PPL2-1")
    assert a.writeoff_state == "requested" and a.approval_state == "pending"
    assert c.agent not in assigned(a) and c.cm in assigned(a)
    task = inbox_task(a, c.cm)
    task.with_user(c.cm).action_reject(comment="Certificate unreadable")
    a.invalidate_recordset()
    assert (a.writeoff_state, a.approval_state, a.state) == ("rejected", "rejected", "in_stock")
    assert a.writeoff_note == "Certificate unreadable"
    # recorded again, then recalled by the recorder: nothing awaits a second person
    a.with_user(c.agent).action_retire(wipe_certificate="WIPE-PPL2-2")
    assert a.approval_state == "pending"
    a.with_user(c.agent).action_recall_approval()
    assert (a.writeoff_state, a.approval_state) == ("none", "none")
    # and a recorded write-off is decided only from the inbox
    a.with_user(c.agent).action_retire(wipe_certificate="WIPE-PPL2-3")
    assert "approver's inbox" in refused(c.env, lambda: a.with_user(c.cm).action_approve_writeoff())
    approve_via_inbox(a, c.cab)
    assert a.state == "retired" and a.writeoff_approved_by_id == c.cab
