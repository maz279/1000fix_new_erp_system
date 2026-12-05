# ruff: noqa: F811 - the shared fixture is imported by name
# ERP readiness round 7 (FIN5-1, P2): a recalled journal-entry approval stayed
# "pending". The engine's recall closed the request but never ran the reset
# hook a rejection runs, so fix.journal.approval kept state "pending": the
# preparer's re-request was refused ("already pending") and the entry sat in
# the finance managers' pending list, even after the draft was cancelled.
#
# A recall runs the engine's generic hand-back hook (_approval_clear_stamp) for
# every approvable; the journal approval now resets there, back to draft (a
# recall reopens, a rejection rejects). A cancelled entry's open approval is
# voided. Real roles: the preparing
# accountant (amber-like) and two Tier-2 Accounting Administrators.
import pytest
from odoo.addons.cd_gl_ext.tests.test_a08_m19_controls import (  # noqa: F401
    approve_as,
    c,
    draft_je,
    task_for,
)

pytestmark = [pytest.mark.financial]


def _pending(c, user, approval):
    return (
        c.env["fix.journal.approval"]
        .with_user(user)
        .search_count([("state", "=", "pending"), ("id", "=", approval.id)])
    )


def test_a_recalled_je_can_be_requested_again_and_approved(c):
    move, _log = draft_je(c, c.acct, 1000.0)
    approval = move.fix_journal_approval_id
    assert approval.state == "pending" and approval.approval_state == "pending"
    approval.with_user(c.acct).action_recall_approval()
    approval.invalidate_recordset()
    assert approval.approval_state == "none"
    assert approval.state == "draft", "the recall hands the entry back to its preparer"
    assert not _pending(c, c.mgr, approval)
    # the preparer routes it again and a Tier-2 administrator approves it
    approval.with_user(c.acct).action_request_approval()
    approval.invalidate_recordset()
    assert approval.state == "pending" and approval.approval_state == "pending"
    assert task_for(c, approval, c.mgr)
    approve_as(c, approval, c.mgr)
    approval.invalidate_recordset()
    assert approval.state == "posted" and move.state == "posted"


def test_a_cancelled_entry_leaves_the_pending_list(c):
    move, _log = draft_je(c, c.acct, 1000.0)
    approval = move.fix_journal_approval_id
    assert _pending(c, c.mgr, approval) == 1
    move.with_user(c.acct).button_cancel()
    approval.invalidate_recordset()
    assert move.state == "cancel"
    assert approval.state == "voided" and approval.approval_state == "none"
    assert not _pending(c, c.mgr, approval)
    assert not task_for(c, approval, c.mgr)


def test_a_recalled_then_cancelled_entry_leaves_the_pending_list(c):
    move, _log = draft_je(c, c.acct, 1000.0)
    approval = move.fix_journal_approval_id
    approval.with_user(c.acct).action_recall_approval()
    move.with_user(c.acct).button_cancel()
    approval.invalidate_recordset()
    assert approval.state == "voided"
    assert not _pending(c, c.mgr, approval)
