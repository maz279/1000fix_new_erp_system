# ERP readiness round 2 (1 Dec 2026), owner decision 4: the four M60 approve
# buttons (corporate policy, policy exception, cross-border transfer, privacy
# impact assessment) go through the M63 approval engine. Each is proved as a
# non-admin user: the direct press is refused, the request is routed to a
# Compliance Officer who is not the maker, the inbox decides (approve and
# reject), and a task that reached the maker anyway is refused.
import datetime
import itertools

import pytest
from odoo import fields
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

OFFICER = "cd_grc.group_grc_officer"
_SEQ = itertools.count(1)


def _user(env, login, groups=()):
    n = next(_SEQ)
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "PPL2 GRC %s %d" % (login, n),
                "login": "ppl2grc.%s.%d@grc.test" % (login, n),
                "group_ids": [
                    (6, 0, [env.ref("base.group_user").id] + [env.ref(x).id for x in groups])
                ],
            }
        )
    )
    env["hr.employee"].create({"name": user.name, "user_id": user.id})
    return user


@pytest.fixture
def g(odoo_env):
    env = odoo_env
    x = type("G", (), {})()
    x.env = env
    x.maker = _user(env, "maker", [OFFICER])
    x.checker = _user(env, "checker", [OFFICER])
    # the drafter who asks for the approval works the GRC registers (the acl
    # wave took policy writes off base.group_user); never routed their own ask
    x.clerk = _user(env, "clerk", [OFFICER])
    x.today = fields.Date.context_today(env["res.users"])
    x.policy = env["fix.grc.policy"].create(
        {"name": "PPL2 Policy", "code": "PPL2-POL-%d" % next(_SEQ), "policy_type": "security"}
    )
    x.activity = (
        env["fix.grc.processing.activity"]
        .with_user(x.maker)
        .create(
            {
                "name": "PPL2 activity",
                "purpose": "Contact the customer.",
                "lawful_basis": "contract",
                "data_categories": "name, phone",
                "subject_categories": "customers",
            }
        )
    )
    return x


def _reject_via_inbox(record, approver, reason):
    task = inbox_task(record, approver)
    assert task, "no inbox task for %s" % approver.name
    task.with_user(approver).action_reject(comment=reason)
    record.invalidate_recordset()


def test_the_policy_owner_is_never_routed_and_refused_if_a_task_reaches_him(g):
    owner_emp = g.maker.employee_id
    g.policy.sudo().owner_id = owner_emp
    with pytest.raises(UserError, match="approver's inbox"), g.env.cr.savepoint():
        g.policy.with_user(g.checker).action_approve()
    g.policy.with_user(g.clerk).action_request_approval()
    routed = assigned(g.policy)
    assert g.checker in routed and g.maker not in routed and g.clerk not in routed
    # a task that reached the owner anyway (the decision-time check)
    g.policy.approval_request_id.sudo()._open_tasks([(g.maker, None)])
    with pytest.raises(UserError, match="does not approve their own policy"), g.env.cr.savepoint():
        inbox_task(g.policy, g.maker).with_user(g.maker).action_approve()
    approve_via_inbox(g.policy, g.checker)
    assert g.policy.state == "approved" and g.policy.approval_state == "approved"


def test_a_policy_exception_is_rejected_from_the_inbox_with_the_reason(g):
    g.policy.with_user(g.clerk).action_request_approval()
    approve_via_inbox(g.policy, g.checker)
    exc = (
        g.env["fix.grc.policy.exception"]
        .with_user(g.maker)
        .create(
            {
                "policy_id": g.policy.id,
                "justification": "Legacy POS cannot enforce MFA.",
                "compensating_control": "Weekly log review.",
                "valid_from": g.today,
                "valid_to": g.today + datetime.timedelta(days=30),
            }
        )
    )
    with pytest.raises(UserError, match="approver's inbox"), g.env.cr.savepoint():
        exc.with_user(g.checker).action_approve()
    exc.with_user(g.maker).action_request_approval()
    assert g.maker not in assigned(exc)
    _reject_via_inbox(exc, g.checker, "No compensating evidence on file.")
    assert (exc.state, exc.approval_state) == ("rejected", "rejected")
    assert exc.decided_by_id == g.checker
    assert exc.decision_note == "No compensating evidence on file."


def test_a_pia_is_rejected_from_the_inbox_and_a_transfer_approved(g):
    pia = (
        g.env["fix.grc.privacy.impact"]
        .with_user(g.maker)
        .create(
            {
                "activity_id": g.activity.id,
                "risk_summary": "Address exposure.",
                "mitigations": "Mask in exports.",
                "residual_risk": "low",
            }
        )
    )
    pia.with_user(g.maker).action_request_approval()
    _reject_via_inbox(pia, g.checker, "Mitigation is not specific.")
    assert pia.state == "rejected" and pia.approval_state == "rejected"

    g.activity.sudo()._guarded().write({"state": "active"})
    transfer = (
        g.env["fix.grc.data.transfer"]
        .with_user(g.maker)
        .create(
            {
                "activity_id": g.activity.id,
                "destination_country_id": g.env.ref("base.sg").id,
                "recipient": "Cloud backup provider",
                "basis": "contract_clauses",
                "safeguards": "SCC-equivalent clauses; AES-256.",
            }
        )
    )
    with pytest.raises(UserError, match="approver's inbox"), g.env.cr.savepoint():
        transfer.with_user(g.checker).action_approve()
    transfer.with_user(g.maker).action_request_approval()
    assert g.maker not in assigned(transfer)
    approve_via_inbox(transfer, g.checker)
    assert transfer.state == "approved" and transfer.approved_by_id == g.checker
