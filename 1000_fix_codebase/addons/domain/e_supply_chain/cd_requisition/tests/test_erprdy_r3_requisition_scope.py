# ERP readiness round-3 journeys (2 Dec 2026), supply chain (owner decision 2).
#
# SCM N-3 (P3): base.group_user READ every requisition through the ORM (the
#   own-draft rule left perm_read open): a second requester read another's
#   requisition, its amount and justification. A requester now reads their
#   own (raised by or for them), an approver the ones routed to their inbox,
#   the procurement and DOFA roles all - and the approver still decides.
# SCM N-4 (P3): a requester raised a requisition "Requested By" another
#   employee through /p03/model/write. An employee raises their own; the
#   procurement roles raise one on someone else's behalf. The P03 screen,
#   which sends no "Requested By", raises it for the caller.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import call  # noqa: F401
from odoo.addons.cd_requisition.tests.test_a06_m16_controls import (  # noqa: F401
    GB,
    _decide,
    _req,
    _user,
    c,
)
from odoo.exceptions import AccessError, UserError

REQ = "fix.requisition"


def _other_requester(c):
    other = _user(c.env, "r3_other_requester")
    emp = c.env["hr.employee"].create({"name": "R3 other requester", "user_id": other.id})
    return other, emp


def test_n3_a_requester_reads_only_own_requisitions(c):
    mine = _req(c, 24000)
    other, other_emp = _other_requester(c)
    theirs = _req(c, 26000, user=other, requested_by=other_emp.id)
    # the requester reads their own, also once it left draft
    mine.with_user(c.requester).action_submit()
    assert mine.with_user(c.requester).read(["estimate_amount"])[0]["estimate_amount"] == 24000
    visible = c.env[REQ].with_user(c.requester).search([("id", "in", (mine | theirs).ids)])
    assert visible == mine
    with pytest.raises(AccessError):
        theirs.with_user(c.requester).read(["estimate_amount", "justification"])
    # a plain employee reads neither; the buyer and a DOFA holder read both
    with pytest.raises(AccessError):
        mine.with_user(c.clerk2).read(["description"])
    assert c.env[REQ].with_user(c.buyer).search_count([("id", "in", (mine | theirs).ids)]) == 2
    assert c.env[REQ].with_user(c.t3).search_count([("id", "in", (mine | theirs).ids)]) == 2


def test_n3_the_routed_approver_still_decides_from_the_inbox(c):
    r = _req(c, 24000)
    r.with_user(c.requester).action_submit()
    approver = r.approval_request_id.task_ids.mapped("assigned_user_id")[:1]
    assert approver
    assert r.with_user(approver).read(["estimate_amount"])
    _decide(r, approver)
    assert r.state == "approved"


def test_n4_a_requester_raises_no_requisition_for_another_employee(c, call):
    _other, other_emp = _other_requester(c)
    with pytest.raises(UserError, match="for yourself"):
        _req(c, 24000, requested_by=other_emp.id)
    mine = _req(c, 24000)
    with pytest.raises(UserError, match="for yourself"):
        mine.with_user(c.requester).write({"requested_by": other_emp.id})
    # the same through the P03 capture form
    res = call(
        c.env(user=c.requester.id),
        "model_write",
        model=REQ,
        record_id=None,
        values={
            "operating_unit_id": c.ou.id,
            "requested_by": other_emp.id,
            "description": "R3 on behalf",
            "justification": "probe",
            "estimate_amount": 4000.0,
            "qty": 1,
        },
    )
    assert "for yourself" in (res.get("error") or ""), res
    # a buyer raises one on the employee's behalf
    on_behalf = _req(c, 24000, user=c.buyer, requested_by=other_emp.id)
    assert on_behalf.requested_by == other_emp


def test_n4_the_p03_screen_raises_it_for_the_caller(c, call):
    res = call(
        c.env(user=c.requester.id),
        "model_write",
        model=REQ,
        record_id=None,
        values={
            "operating_unit_id": c.ou.id,
            "description": "R3 toner self-service",
            "justification": "branch printer",
            "estimate_amount": 4000.0,
            "qty": 2,
        },
    )
    assert not res.get("error"), res
    created = c.env[REQ].search([("description", "=", "R3 toner self-service")])
    assert created.requested_by == c.emp
