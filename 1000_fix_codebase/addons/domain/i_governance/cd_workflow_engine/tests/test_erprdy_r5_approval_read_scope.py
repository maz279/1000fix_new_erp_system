"""ERP readiness round 5 (owner decision 2): the approval request / history
read scope.

Before round 5 every internal user (base.group_user) read every
fix.approval.request and fix.approval.history row - amounts, requesters,
justifications and decisions - because the ACL row has to stay (every
approvable record's form shows `approval_request_id`). The scope is now
record-level: a user reads a request (and its history) only when they can
read the record it approves, requested or decided it, hold one of its tasks,
or hold an approver / auditor role.

Proved as real non-admin users through the ORM and the JSON-RPC entry point
(call_kw), on a real routed approval (a complaint concession, Tier 2).
``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError
from odoo.service.model import call_kw

from .approval_helpers import inbox_task

_SEQ = itertools.count(1)
T2 = "cd_entity_config.group_dofa_tier_2"
CX = ("cd_cx_feedback.group_cx_officer", "cd_rbac_ext.group_ws_front_desk")


@pytest.fixture
def env(odoo_env):
    if "fix.complaint" not in odoo_env:
        pytest.skip("cd_cx_feedback is not installed")
    return odoo_env


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R5 Approval Scope %d" % n,
                "login": "r5.approval.scope.%d@scope.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.fixture
def w(env):
    """A Tier-2 refund concession requested by a CX officer and routed to a
    Tier-2 approver; a second CX officer (reads the complaint, no part in the
    approval), a plain employee, and a finance manager."""
    x = type("W", (), {})()
    x.env = env
    x.raiser = _user(env, *CX)
    x.approver = _user(env, T2)
    x.colleague = _user(env, *CX)
    x.plain = _user(env)
    x.finance = _user(env, "account.group_account_manager")
    ou = env["operating.unit"].search([], limit=1)
    x.complaint = (
        env["fix.complaint"]
        .with_user(x.raiser)
        .create(
            {
                "name": "R5-SCOPE-%d" % next(_SEQ),
                "customer_id": env["res.partner"].create({"name": "R5 Scope Customer"}).id,
                "operating_unit_id": ou.id,
                "description": "approval scope probe",
                "severity": "minor",
                "concession_amount": 3000.0,
                "concession_type": "refund",
                "dofa_justification": "Repeat failure on the same repair.",
            }
        )
    )
    x.complaint.with_user(x.raiser).action_request_approval()
    x.req = x.complaint.approval_request_id
    assert x.req and x.req.state == "pending"
    assert x.approver in x.req.task_ids.mapped("assigned_user_id")
    x.history = x.req.history_ids
    assert x.history
    return x


def _search(env, model, user, domain):
    return env[model].with_user(user).search(domain)


def _rpc(env, user, model, method, args, kwargs=None):
    return call_kw(env[model].with_user(user), method, args, kwargs or {})


# ------------------------------------------------------- the plain employee
def test_a_plain_employee_cannot_search_other_peoples_requests(w):
    assert not _search(w.env, "fix.approval.request", w.plain, [("id", "=", w.req.id)])
    assert not _search(w.env, "fix.approval.request", w.plain, [])
    assert not _search(w.env, "fix.approval.history", w.plain, [("request_id", "=", w.req.id)])
    assert (
        not w.env["fix.approval.request"].with_user(w.plain).search_count([("id", "=", w.req.id)])
    )


def test_a_plain_employee_cannot_read_a_request_by_id(w):
    with pytest.raises(AccessError):
        w.req.with_user(w.plain).read(["amount", "requested_by_id", "justification"])
    with pytest.raises(AccessError):
        w.history.with_user(w.plain).read(["amount", "comment", "user_id"])
    assert not w.req.with_user(w.plain).has_access("read")


def test_a_plain_employee_gets_nothing_through_json_rpc(w):
    rows = _rpc(w.env, w.plain, "fix.approval.request", "search_read", [[]], {"fields": ["amount"]})
    assert w.req.id not in [r["id"] for r in rows]
    page = _rpc(
        w.env,
        w.plain,
        "fix.approval.request",
        "web_search_read",
        [],
        {"domain": [], "specification": {"amount": {}, "justification": {}}},
    )
    assert w.req.id not in [r["id"] for r in page["records"]]
    groups = _rpc(
        w.env,
        w.plain,
        "fix.approval.request",
        "read_group",
        [[], ["amount:sum"], []],
        {"lazy": False},
    )
    assert not groups or not groups[0].get("amount")
    with pytest.raises(AccessError):
        _rpc(w.env, w.plain, "fix.approval.request", "read", [w.req.ids, ["amount"]])
    hist = _rpc(w.env, w.plain, "fix.approval.history", "search_read", [[]], {"fields": ["amount"]})
    assert not set(w.history.ids) & {r["id"] for r in hist}


# --------------------------------------------------------- who still reads it
def test_the_requester_reads_their_request_and_its_history(w):
    assert _search(w.env, "fix.approval.request", w.raiser, [("id", "=", w.req.id)]) == w.req
    assert w.req.with_user(w.raiser).read(["amount"])[0]["amount"] == 3000.0
    assert _search(w.env, "fix.approval.history", w.raiser, [("request_id", "=", w.req.id)])


def test_the_assignee_reads_it_and_decides_from_the_inbox(w):
    assert _search(w.env, "fix.approval.request", w.approver, [("id", "=", w.req.id)]) == w.req
    task = inbox_task(w.complaint, w.approver)
    assert task
    # the M63 inbox: the approver's pending tasks, with the request columns
    inbox = (
        w.env["fix.workflow.task"]
        .with_user(w.approver)
        .search_read(
            [("is_mine", "=", True), ("state", "=", "pending")],
            ["request_id", "amount", "requested_by_id", "justification", "res_name"],
        )
    )
    assert task.id in [t["id"] for t in inbox]
    task.with_user(w.approver).action_approve(comment="ok")
    assert w.req.state == "approved"
    assert w.req.with_user(w.approver).read(["state"])[0]["state"] == "approved"
    assert (
        len(_search(w.env, "fix.approval.history", w.approver, [("request_id", "=", w.req.id)]))
        >= 2
    )


def test_a_reader_of_the_record_keeps_the_approval_panel(w):
    """A CX officer with no part in the approval reads the complaint, so they
    read its request: the form's approval panel still renders."""
    complaint = w.complaint.with_user(w.colleague)
    assert complaint.has_access("read")
    assert _search(w.env, "fix.approval.request", w.colleague, [("id", "=", w.req.id)]) == w.req
    data = complaint.web_read(
        {
            "approval_state": {},
            "approval_request_id": {"fields": {"display_name": {}, "state": {}, "amount": {}}},
        }
    )[0]
    assert data["approval_request_id"]["id"] == w.req.id
    assert data["approval_request_id"]["amount"] == 3000.0
    panel = w.req.with_user(w.colleague).web_read(
        {
            "history_ids": {"fields": {"event": {}, "user_id": {"fields": {"display_name": {}}}}},
            "task_ids": {
                "fields": {"state": {}, "assigned_user_id": {"fields": {"display_name": {}}}}
            },
        }
    )[0]
    assert set(panel["history_ids"] and [h["id"] for h in panel["history_ids"]]) == set(
        w.history.ids
    )


def test_an_approver_or_auditor_role_reads_every_request(w):
    for user in (w.finance, _user(w.env, "cd_entity_config.group_dofa_tier_1")):
        assert _search(w.env, "fix.approval.request", user, [("id", "=", w.req.id)]) == w.req
        assert w.history.with_user(user).read(["amount"])


def test_the_plain_employee_sees_their_own_request_only(w):
    """The plain employee's own approval: they requested it, so they read it -
    and still not the colleague's."""
    own = (
        w.env["fix.approval.request"]
        .sudo()
        .create(
            {
                "res_model": "res.partner",
                "res_id": w.plain.partner_id.id,
                "requested_by_id": w.plain.id,
                "company_id": w.env.company.id,
            }
        )
    )
    found = _search(w.env, "fix.approval.request", w.plain, [])
    assert own in found and w.req not in found
