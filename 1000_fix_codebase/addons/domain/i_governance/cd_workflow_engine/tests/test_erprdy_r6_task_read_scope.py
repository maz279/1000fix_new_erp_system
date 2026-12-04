"""ERP readiness round 6 (PPL4 NEW-1, privacy): the approval TASK read scope.

Round 5 scoped fix.approval.request / history, but fix.workflow.task kept
its base.group_user read row with no read rule, and its related fields
(res_name, amount, requested_by_id, justification) are computed in sudo: a
plain employee read every colleague's payroll / bonus / contract approval -
amounts, requesters, justifications - over JSON-RPC.

A user now reads a task only when they are its assignee or delegate, its
requester, can read its request (the round-5 scope), or hold an approver /
auditor role. Proved as real non-admin users through the ORM and call_kw on
a real routed Tier-2 approval; the M63 inbox still lists, reads and decides
the approver's own task.
"""

# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.exceptions import AccessError
from odoo.service.model import call_kw

from .approval_helpers import inbox_task
from .test_erprdy_r5_approval_read_scope import _user, env, w  # noqa: F401 (fixtures)

FIELDS = ["res_name", "amount", "requested_by_id", "justification", "request_id"]


def _rpc(env, user, method, args, kwargs=None):
    return call_kw(env["fix.workflow.task"].with_user(user), method, args, kwargs or {})


def _task_ids(w):
    return set(w.req.task_ids.ids)


def test_a_plain_employee_gets_zero_tasks_through_the_orm(w):
    Task = w.env["fix.workflow.task"].with_user(w.plain)
    assert _task_ids(w)
    assert not Task.search([])
    assert not Task.search_count([])
    assert not Task.search([("id", "in", list(_task_ids(w)))])
    assert not Task.search_read([], FIELDS)
    with pytest.raises(AccessError):
        w.req.task_ids.with_user(w.plain).read(FIELDS)


def test_a_plain_employee_gets_zero_tasks_through_json_rpc(w):
    assert _rpc(w.env, w.plain, "search_read", [[]], {"fields": FIELDS}) == []
    page = _rpc(
        w.env,
        w.plain,
        "web_search_read",
        [],
        {"domain": [], "specification": {"amount": {}, "justification": {}, "res_name": {}}},
    )
    assert page["records"] == [] and not page["length"]
    groups = _rpc(w.env, w.plain, "read_group", [[], ["amount:sum"], []], {"lazy": False})
    assert not groups or not groups[0].get("__count")
    with pytest.raises(AccessError):
        _rpc(w.env, w.plain, "read", [list(_task_ids(w)), ["amount", "requested_by_id"]])


def test_the_assignee_keeps_the_m63_inbox_and_decides(w):
    task = inbox_task(w.complaint, w.approver)
    assert task
    inbox = _rpc(
        w.env,
        w.approver,
        "search_read",
        [[("is_mine", "=", True), ("state", "=", "pending")]],
        {"fields": FIELDS},
    )
    row = next(r for r in inbox if r["id"] == task.id)
    assert row["amount"] == 3000.0 and row["requested_by_id"][0] == w.raiser.id
    task.with_user(w.approver).action_approve(comment="ok")
    assert w.req.state == "approved"


def test_the_requester_and_a_reader_of_the_record_see_its_tasks(w):
    for user in (w.raiser, w.colleague):
        found = w.env["fix.workflow.task"].with_user(user).search([])
        assert _task_ids(w) <= set(found.ids)
        assert w.req.task_ids.with_user(user).read(["amount"])[0]["amount"] == 3000.0


def test_an_approver_or_auditor_role_reads_every_task(w):
    for user in (w.finance, _user(w.env, "cd_entity_config.group_dofa_tier_1")):
        found = w.env["fix.workflow.task"].with_user(user).search([])
        assert _task_ids(w) <= set(found.ids)
