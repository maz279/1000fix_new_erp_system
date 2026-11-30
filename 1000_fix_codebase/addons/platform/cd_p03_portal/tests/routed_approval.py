# Test helper (ERP readiness 30 Nov 2026, owner decision 4): an approval is a
# routed M63 request decided from the approver's inbox, not a press of Approve.
#
# inbox_approve(record, user) replays what the suites used to do with
# `record.with_user(user).action_approve()`:
#   * if nothing is pending, the record's requester asks for the approval;
#   * if the engine routed a task to `user`, `user` approves it from the inbox;
#   * if not, the record's own approve method is run as `user` under one of the
#     request's tasks (the engine's _approval_apply), so the record's OWN
#     refusal (never the requester, not an Access Approver, ...) is what the
#     caller sees, exactly as before; and if
#     that method does not refuse, the helper does: the engine did not ask
#     `user`, and a test that expected `user` to decide must fail loudly.
from odoo.addons.cd_workflow_engine.models.fix_approval_engine import TASK_KEY
from odoo.exceptions import UserError


def _requester(record, user):
    rec = record.sudo()
    for name in ("requested_by_id", "requested_by", "user_id", "create_uid"):
        if name in rec._fields and rec[name]:
            return rec[name]
    return user


def request(record, requester=None, justification=None):
    """Ask for the approval as the record's requester."""
    requester = requester or _requester(record, None)
    record.with_user(requester).action_request_approval(justification=justification)
    return record.sudo().approval_request_id


def pending_tasks(record):
    return record.sudo().approval_request_id.task_ids.filtered(lambda t: t.state == "pending")


def task_for(record, user):
    return pending_tasks(record).filtered(lambda t: t.assigned_user_id == user)


def inbox_approve(record, user, comment="checked"):
    for rec in record:
        if rec.sudo().approval_state != "pending":
            request(rec, _requester(rec, user))
        task = task_for(rec, user)
        if task:
            task.with_user(user).action_approve(comment=comment)
            continue
        any_task = pending_tasks(rec)[:1]
        rec.with_user(user).with_context(**{TASK_KEY: any_task})._approval_apply()
        raise UserError(
            "%s was not routed to %s (asked: %s)"
            % (
                rec.display_name,
                user.login,
                ", ".join(pending_tasks(rec).mapped("assigned_user_id.login")) or "nobody",
            )
        )
    return True


def inbox_reject(record, user, comment="not justified"):
    for rec in record:
        if rec.sudo().approval_state != "pending":
            request(rec, _requester(rec, user))
        task = task_for(rec, user)
        assert task, "no inbox task for %s" % user.login
        task.with_user(user).action_reject(comment=comment)
    return True
