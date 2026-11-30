"""ERP readiness wave (30 Nov 2026), owner decision 4: the supply-chain
approvals are routed M63 requests, decided from the approver's inbox.

The suites written before the routing pressed Approve on the record as the
approving user. They now take the record through the engine: request it (as
its creator unless told otherwise), then decide it as that user from their
inbox. The record's approve method runs in the approver's environment, so
every content check the old call asserted still raises the same message. A
user the engine did not route the request to (the wrong role, the preparer,
the requester) is refused with "not routed": the route is now the authority,
and pressing Approve directly is refused for everyone.
"""

from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import UserError


def routed_to(record, requester=None, justification=None):
    """Request the approval (unless already pending) and return who it went to."""
    if record.approval_state != "pending":
        record.with_user(requester or record.create_uid).action_request_approval(
            justification=justification
        )
    return assigned(record)


def inbox_decide(record, user, requester=None, justification=None, comment=None):
    """Request (unless pending) and approve as `user` from their inbox."""
    routed_to(record, requester=requester, justification=justification)
    task = inbox_task(record, user)
    if not task:
        raise UserError(
            "not routed: %s holds no inbox task for %s (routed to %s)"
            % (user.name, record.display_name, ", ".join(assigned(record).mapped("name")))
        )
    task.with_user(user).action_approve(comment=comment)
    return task


def inbox_reject(record, user, comment, requester=None):
    """Request (unless pending) and reject as `user` from their inbox."""
    routed_to(record, requester=requester)
    task = inbox_task(record, user)
    if not task:
        raise UserError(
            "not routed: %s holds no inbox task for %s" % (user.name, record.display_name)
        )
    task.with_user(user).action_reject(comment=comment)
    return task
