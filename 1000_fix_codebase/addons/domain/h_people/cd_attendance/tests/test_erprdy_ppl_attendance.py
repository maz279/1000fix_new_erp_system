# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness wave (30 Nov 2026), stream ppl - D3: a line manager decides a
# manual or flagged attendance entry by design.
#
# On the estate 0 of 38 line managers hold an attendance group, and approving
# (or rejecting) a regularisation wrote it as the approver: AccessError, the
# entry stayed pending and the month could not lock. The A09 suite hid it by
# giving its line manager the attendance role. Here the line manager is a
# PLAIN user (base.group_user only), exactly as on the estate.
from datetime import date

import pytest
from odoo import fields
from odoo.addons.cd_attendance.tests.test_a09_attendance_controls import (  # noqa: F401
    _user,
    assignees,
    flagged,
    x,
)
from odoo.exceptions import AccessError


@pytest.fixture
def plain(x):
    """A line manager holding NO attendance group, and his report."""
    x.plain_mgr_u = _user(x.env, ous=x.ou1)
    assert not x.plain_mgr_u.has_group("hr_attendance.group_hr_attendance_user")
    E = x.env["hr.employee"]
    x.e_plain_mgr = E.create({"name": "D3 Plain Line Manager", "user_id": x.plain_mgr_u.id})
    x.rep_u = _user(x.env, ous=x.ou1)
    x.e_rep = E.create({"name": "D3 Report", "user_id": x.rep_u.id, "parent_id": x.e_plain_mgr.id})
    return x


def test_a_plain_line_manager_approves_the_manual_entry_and_the_month_can_lock(plain):
    x = plain
    r = flagged(x, date(2026, 2, 12), emp=x.e_rep)
    r.with_user(x.rep_u).action_request_regularisation()
    reg = r.regularisation_ids
    assert assignees(x, reg) == x.plain_mgr_u
    # the decision from the record's screen: the manager's own inbox task
    r.with_user(x.plain_mgr_u).action_approve()
    r.invalidate_recordset()
    assert (r.approval_state, r.approved_by, reg.state) == (
        "approved",
        x.plain_mgr_u,
        "approved",
    )
    assert reg.decided_by_id == x.plain_mgr_u
    # nothing is pending any more: the month locks
    pending = x.env["fix.attendance.record"].pending_in_period(
        date(2026, 2, 1), date(2026, 2, 28), x.env.company
    )
    assert r not in pending


def test_a_plain_line_manager_rejects_the_manual_entry(plain):
    x = plain
    r = flagged(x, date(2026, 2, 13), emp=x.e_rep)
    r.with_user(x.rep_u).action_request_regularisation()
    reg = r.regularisation_ids
    r.with_user(x.plain_mgr_u).action_reject(reason="not on site that day")
    r.invalidate_recordset()
    assert (r.approval_state, reg.state, reg.decided_by_id) == (
        "rejected",
        "rejected",
        x.plain_mgr_u,
    )


def test_the_authority_is_checked_before_the_elevated_write(plain):
    """A task that reaches someone who reads every attendance record but is
    neither the line manager nor an attendance approver (an attendance lock
    manager) does not decide the entry."""
    x = plain
    r = flagged(x, date(2026, 2, 16), emp=x.e_rep)
    r.with_user(x.rep_u).action_request_regularisation()
    reg = r.regularisation_ids
    req = reg.sudo().approval_request_id
    req._open_tasks([(x.lockmgr_u, None)])
    task = (
        x.env["fix.workflow.task"]
        .sudo()
        .search([("request_id", "=", req.id), ("assigned_user_id", "=", x.lockmgr_u.id)])
    )
    assert task
    with pytest.raises(AccessError, match="line manager or an attendance approver"):
        task.with_user(x.lockmgr_u).action_approve()
    reg.invalidate_recordset()
    assert reg.state == "open"


def test_a_plain_line_manager_approves_prior_overtime_but_not_retrospective(plain):
    x = plain
    # "prior" is against the requester's own (Dhaka) day, as action_submit
    # reads it; the process clock is UTC and lags Dhaka from 18:00 UTC
    today = fields.Date.context_today(x.env["fix.overtime.request"].with_user(x.rep_u))
    req = (
        x.env["fix.overtime.request"]
        .with_user(x.rep_u)
        .create(
            {
                "employee_id": x.e_rep.id,
                "date": today,
                "hours": 2.0,
                "reason": "month-end backlog at the depot",
            }
        )
    )
    x.e_rep.sudo().overtime_eligible = True
    req.action_submit()
    assert assignees(x, req) == x.plain_mgr_u
    req.with_user(x.plain_mgr_u).action_inbox_approve()
    assert (req.state, req.decided_by_id) == ("approved", x.plain_mgr_u)


def test_retrospective_is_judged_on_the_dhaka_business_day(plain):
    """BRU-WFM-03 at 19:30 UTC on 30 Nov (01:30 on 1 Dec in Dhaka): work on
    30 Nov is already yesterday, so a request for it is retrospective and goes
    to HR, even from a requester with no time zone set (who used to read the
    UTC date and route it to the line manager as prior approval)."""
    from freezegun import freeze_time

    x = plain
    x.rep_u.sudo().tz = False
    x.e_rep.sudo().overtime_eligible = True
    # no zone anywhere: neither on the requester nor in the call's context
    OT = x.env["fix.overtime.request"].with_user(x.rep_u).with_context(tz=False)
    with freeze_time("2026-11-30 19:30:00"):
        late = OT.create(
            {
                "employee_id": x.e_rep.id,
                "date": date(2026, 11, 30),
                "hours": 2.0,
                "reason": "month-end backlog at the depot",
            }
        )
        late.action_submit()
        prior = OT.create(
            {
                "employee_id": x.e_rep.id,
                "date": date(2026, 12, 1),
                "hours": 2.0,
                "reason": "month-end backlog at the depot",
            }
        )
        prior.action_submit()
    assert late.retrospective and x.plain_mgr_u not in assignees(x, late)
    assert not prior.retrospective and assignees(x, prior) == x.plain_mgr_u
