"""Test helpers: a vendor bill's matrix level decided from the M63 inbox.

Round-2 N4 (owner decision 4): fix.vendor.invoice.action_approve runs only
from the approver's inbox decision on the bill's level request
(fix.vendor.invoice.approval). Suites that approved a bill by calling
action_approve as a user now go through bill_approve(), which takes the REAL
path: Request Approval (as the submitter, unless a request is pending), then
the user's own inbox task decides it. A user the engine did not route the
level to (a maker, a lower group, an earlier signer) has no task: refused.
"""

from odoo.exceptions import UserError


def bill_level(bill):
    """The bill's open level request (fix.vendor.invoice.approval) or empty."""
    return bill.sudo()._fix_open_level()


def request_bill(bill, requester=None, justification=None):
    """Raise the level request (unless one is pending) and return it."""
    current = bill_level(bill)
    if not current or current.approval_state != "pending":
        bill.with_user(requester or bill.sudo().submitted_by).action_request_approval(
            justification=justification
        )
        current = bill_level(bill)
    return current


def bill_task(bill, user):
    current = bill_level(bill)
    return current.approval_request_id.task_ids.filtered(
        lambda t: t.state == "pending" and t.assigned_user_id == user
    )


def bill_assigned(bill):
    return bill_level(bill).approval_request_id.task_ids.mapped("assigned_user_id")


def bill_approve(bill, user, requester=None):
    """`user` decides the bill's current matrix level from their inbox."""
    request_bill(bill, requester)
    task = bill_task(bill, user)
    if not task:
        raise UserError(
            "Segregation of duties / authority: %s received no inbox task for bill %s "
            "(routed to %s)."
            % (user.name, bill.invoice_ref, ", ".join(bill_assigned(bill).mapped("name")))
        )
    task.with_user(user).action_approve()
    bill.invalidate_recordset()
    return task
