# ruff: noqa: F811 - the shared pytest fixture is imported by name and taken as an argument
# ERP readiness round 2 (1 Dec 2026), owner decision 4: the knowledge review
# (the named reviewer's technical pass) and the safety sign-off (the Quality
# Manager's) are routed M63 approvals. Requesting the review IS the request:
# the named reviewer holds the only task; the inbox comment is the review
# note; an inbox rejection returns the content to its author; a safety pass
# opens the Quality Manager's own request, never routed to the author or the
# reviewer.
import pytest
from odoo.addons.cd_knowledge.tests.test_m61_capture_live import _article, w  # noqa: F401
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import UserError


def _review(w, art, reviewer):
    return (
        w.env["fix.knowledge.review"]
        .with_user(w.author)
        .create({"article_id": art.id, "reviewer_id": reviewer.id, "request_note": "torque"})
    )


def test_the_request_routes_only_to_the_named_reviewer_and_the_comment_is_the_note(w):
    art = _article(w)
    rev = _review(w, art, w.publisher)
    assert rev.approval_state == "pending" and assigned(rev) == w.publisher
    assert rev.approval_request_id.justification == "torque"
    with pytest.raises(UserError, match="approver's inbox"), w.env.cr.savepoint():
        rev.with_user(w.publisher).action_approve(note="pressed")
    inbox_task(rev, w.publisher).with_user(w.publisher).action_approve(comment="Values checked")
    rev.invalidate_recordset()
    assert (rev.state, rev.approval_state, rev.comments) == (
        "approved",
        "approved",
        "Values checked",
    )


def test_an_inbox_rejection_returns_the_content_to_its_author(w):
    rev = _review(w, _article(w), w.publisher)
    inbox_task(rev, w.publisher).with_user(w.publisher).action_reject(comment="Add the torque")
    rev.invalidate_recordset()
    assert (rev.state, rev.comments, rev.approval_state) == (
        "returned",
        "Add the torque",
        "rejected",
    )


def test_a_safety_pass_opens_the_quality_managers_own_request(w):
    rev = _review(w, _article(w, tags="high voltage"), w.publisher)
    first = rev.approval_request_id
    inbox_task(rev, w.publisher).with_user(w.publisher).action_approve()
    rev.invalidate_recordset()
    assert rev.state == "reviewed" and rev.approval_state == "pending"
    second = rev.approval_request_id
    assert second != first and first.state == "approved"
    routed = assigned(rev)
    assert w.qm in routed
    assert w.publisher not in routed and w.author not in routed
    inbox_task(rev, w.qm).with_user(w.qm).action_approve(comment="Isolation steps fine")
    rev.invalidate_recordset()
    assert (rev.state, rev.safety_approved_by_id, rev.approval_state) == (
        "approved",
        w.qm,
        "approved",
    )


def test_cancelling_the_review_closes_its_request(w):
    rev = _review(w, _article(w), w.publisher)
    req = rev.approval_request_id
    rev.with_user(w.author).action_cancel()
    assert rev.state == "cancelled" and rev.approval_state == "none"
    assert req.state == "voided"
    assert not inbox_task(rev, w.publisher)
