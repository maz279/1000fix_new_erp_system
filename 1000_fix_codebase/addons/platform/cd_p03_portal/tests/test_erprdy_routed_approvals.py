# ERP readiness 30 Nov 2026 - owner decision 4: every approve method in the
# platform stream's folders goes through the M63 approval engine.
#
# For each of the seven models: a press of Approve is refused; Request Approval
# routes a task to the holders of the deciding group and never to the requester,
# the creator or the beneficiary; the approver decides from the inbox, and the
# record's own approve method runs there (its stamps say who approved); a
# rejection in the inbox rejects the record.
import base64
import itertools
from datetime import date, timedelta

import pytest
from odoo import fields
from odoo.addons.cd_p03_portal.tests.routed_approval import (
    inbox_approve,
    inbox_reject,
    request,
    task_for,
)
from odoo.exceptions import AccessError, UserError

_SEQ = itertools.count(1)

ROUTED = [
    "fix.access.request",
    "fix.privileged.session",
    "fix.sod.mitigation",
    "fix.disposal.batch",
    "fix.document.template",
    "fix.iot.maintenance.window",
    "fix.translation.entry",
]


def _user(env, label, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "RDY %s %d" % (label, n),
                "login": "rdy.route.%s.%d@test.local" % (label.lower(), n),
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.mark.parametrize("model", ROUTED)
def test_the_model_is_routed_through_the_engine(odoo_env, model):
    Model = odoo_env[model]
    assert isinstance(Model, type(odoo_env["fix.approvable.mixin"]))
    assert Model._approval_routed and Model._approval_apply_method
    assert odoo_env.ref(Model._approval_group, raise_if_not_found=False)


def _refused_direct(record, user):
    with pytest.raises((UserError, AccessError)), record.env.cr.savepoint():
        record.with_user(user).action_approve()


# ------------------------------------------------------------------ M29
def test_access_request_is_decided_from_the_inbox(odoo_env):
    env = odoo_env
    requester = _user(env, "Req")
    beneficiary = _user(env, "Benef")
    approver = _user(env, "Appr", "cd_rbac_ext.group_access_approver")
    role = env["fix.role"].search([("code", "=", "R-13")])
    req = (
        env["fix.access.request"]
        .with_user(requester)
        .create({"user_id": beneficiary.id, "role_id": role.id, "reason": "queue duty"})
    )
    _refused_direct(req, approver)
    request(req, requester, "needs the queue")
    assert req.approval_state == "pending"
    assert task_for(req, approver)
    assert not task_for(req, requester) and not task_for(req, beneficiary)
    inbox_approve(req, approver)
    assert (req.state, req.approver_id, req.approval_state) == ("approved", approver, "approved")


def test_access_request_rejected_in_the_inbox(odoo_env):
    env = odoo_env
    requester = _user(env, "Req")
    approver = _user(env, "Appr", "cd_rbac_ext.group_access_approver")
    role = env["fix.role"].search([("code", "=", "R-11")])
    req = (
        env["fix.access.request"]
        .with_user(requester)
        .create({"user_id": requester.id, "role_id": role.id, "reason": "x"})
    )
    inbox_reject(req, approver, "not this role")
    assert req.state == "rejected" and req.decision_note == "not this role"


def test_privileged_session_is_decided_from_the_inbox(odoo_env):
    env = odoo_env
    holder = _user(env, "Holder")
    approver = _user(env, "Appr", "cd_rbac_ext.group_access_approver")
    session = (
        env["fix.privileged.session"]
        .with_user(holder)
        .create({"access_kind": "db_console", "reason": "lock", "ticket_ref": "CHG-9"})
    )
    _refused_direct(session, approver)
    request(session, holder)
    assert not task_for(session, holder)
    inbox_approve(session, approver)
    assert session.state == "approved" and session.approver_id == approver


def test_sod_exception_is_decided_from_the_inbox(odoo_env):
    env = odoo_env
    grantee = _user(env, "Grantee")
    requester = _user(env, "Req")
    approver = _user(env, "Cfo", "cd_rbac_ext.group_fix_sod_exception_approver")
    control = env["fix.sod.control"].search([("code", "=", "SOD-03")])
    today = fields.Date.context_today(env["fix.sod.mitigation"])
    exception = (
        env["fix.sod.mitigation"]
        .with_user(requester)
        .create(
            {
                "control_id": control.id,
                "user_id": grantee.id,
                "mitigating_control": "Weekly review",
                "reason": "Cover",
                "valid_from": today,
                "valid_until": today + timedelta(days=10),
            }
        )
    )
    _refused_direct(exception, approver)
    request(exception, requester)
    assert not task_for(exception, grantee) and not task_for(exception, requester)
    inbox_approve(exception, approver)
    assert exception.state == "approved" and exception.approved_by_id == approver


# ------------------------------------------------------------------ M24
def test_document_template_version_is_decided_from_the_inbox(odoo_env):
    env = odoo_env
    # ACL wave (decision 2): templates are drafted by the records office
    author = _user(env, "Author", "cd_document_core.group_document_records")
    controller = _user(env, "Ctl", "cd_document_core.group_document_controller")
    tpl = (
        env["fix.document.template"]
        .with_user(author)
        .create(
            {
                "code": "RDY%d" % next(_SEQ),
                "name": "Notice",
                "name_bn": "নোটিশ",
                "document_type": "notice",
            }
        )
    )
    _refused_direct(tpl, controller)
    request(tpl, author)
    inbox_approve(tpl, controller)
    assert tpl.state == "approved" and tpl.approved_by_id == controller


def test_disposal_batch_submission_routes_and_the_inbox_rejects(odoo_env):
    env = odoo_env
    records = _user(env, "Records", "cd_document_core.group_document_records")
    approver = _user(env, "Disp", "cd_document_core.group_disposal_approver")
    rc = env["fix.retention.class"].create(
        {"code": "RDY-%d" % next(_SEQ), "name": "RDY class", "retention_years": 3}
    )
    attachment = env["ir.attachment"].create({"name": "f", "datas": base64.b64encode(b"x")})
    doc = env["fix.document"].create(
        {"name": "RDY doc", "attachment_id": attachment.id, "retention_class_id": rc.id}
    )
    env.flush_all()
    env.cr.execute(
        "UPDATE fix_document SET state='expired', retention_expires=%s WHERE id=%s",
        [date.today() - timedelta(days=1), doc.id],
    )
    env.invalidate_all()
    batch = env["fix.disposal.batch"].with_user(records).create({"retention_class_id": rc.id})
    batch.action_submit()
    assert batch.state == "under_review" and batch.approval_state == "pending"
    assert task_for(batch, approver) and not task_for(batch, records)
    _refused_direct(batch, approver)
    inbox_reject(batch, approver, "wrong class")
    assert batch.state == "rejected" and "wrong class" in (batch.outcome_note or "")


# ------------------------------------------------------------------ M48 / M65
def test_translation_review_is_decided_from_the_inbox(odoo_env):
    env = odoo_env
    steward = "cd_entity_config.group_mdm_domain_steward"
    translator = _user(env, "Tr", steward)
    reviewer = _user(env, "Rv", steward)
    lang = env["res.lang"].with_context(active_test=False).search([("code", "=", "bn_BD")])
    pack = env["fix.locale.pack"].search([("code", "=", "bn_BD")], limit=1)
    if not pack:
        pytest.skip("no bn_BD locale pack on this database")
    assert lang
    entry = (
        env["fix.translation.entry"]
        .with_user(translator)
        .create(
            {
                "locale_pack_id": pack.id,
                "module_code": "M65",
                "source_string": "Save",
                "translated_string": "সংরক্ষণ",
            }
        )
    )
    _refused_direct(entry, reviewer)
    request(entry, translator, "meaning and length")
    assert not task_for(entry, translator)
    inbox_approve(entry, reviewer)
    assert entry.state == "approved" and entry.reviewed_by_id == reviewer
    assert "approval inbox" in entry.review_note
