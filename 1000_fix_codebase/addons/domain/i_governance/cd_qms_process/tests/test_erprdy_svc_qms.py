# ERP readiness fix wave (30 Nov 2026), stream svc - M23 Quality.
#
# D2 (P0)   no order reached Ready through the screens while gate QG-02 was
#           active: the QC inspection resolved QG-01's job-creation template,
#           the form could not capture template items, and an empty template
#           gave an unpassable form. Proven through the real /p03/model/write
#           and /p03/model/action handlers as a non-admin QC Inspector.
# QMS-D6    CAPA / NCR / QC-failure transitions had no state guards.
# Owner decision 4: the QMS approve buttons (policy, audit programme, evidence
#           release) are decided from the Quality Manager's M63 inbox.
#
# Every test runs on `odoo_env` (rolled back) with role users created here.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import itertools
from unittest import mock

import pytest
from odoo import Command
from odoo.addons.cd_contact_centre.tests.test_a02_p1p2_cd_contact_centre import (  # noqa: F401
    so,
)
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api
from odoo.exceptions import UserError

QM = "cd_qms_process.group_qms_quality_manager"
QC = "cd_service_order.group_so_qc_inspector"
_SEQ = itertools.count(1)


class _Req:
    def __init__(self, env):
        self.env = env


def _call(env, route, **kw):
    with mock.patch.object(api, "request", _Req(env)):
        return getattr(api.P03GenericApiController(), route)(**kw)


def _user(env, tag, groups=()):
    n = next(_SEQ)
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC %s %d" % (tag, n),
                "login": "erprdy.svc.%s.%d@svc.test" % (tag, n),
                "group_ids": [
                    (6, 0, [env.ref("base.group_user").id] + [env.ref(g).id for g in groups])
                ],
            }
        )
    )
    env["hr.employee"].create({"name": "SVC %s %d" % (tag, n), "user_id": user.id})
    return user


def _to_qc(env, order):
    est = env["fix.estimate"].create(
        {
            "order_id": order.id,
            "line_ids": [
                Command.create(
                    {"line_type": "labour", "description": "fix", "quantity": 1, "unit_price": 900}
                )
            ],
        }
    )
    est.action_send()
    est.action_approve()
    order.action_start_repair()
    order.action_submit_qc()


def _template(env, name, items=2):
    template = env["fix.qms.checklist"].create(
        {
            "name": name,
            "item_ids": [
                Command.create(
                    {
                        "name": "%s item %d" % (name, i),
                        "response_type": "pass_fail",
                        "acceptance_criteria": "criterion %d" % i,
                    }
                )
                for i in range(1, items + 1)
            ],
        }
    )
    if items:
        template.action_publish()
    else:
        # live data (29 Nov): both gate templates were published with 0 items
        template._guarded().write({"state": "published"})
    return template


def _live_gates(env, job_items=2, qc_items=3):
    """The live register: QG-01 at job creation, QG-02 at the QC pass."""
    job_t = _template(env, "QC Bench Check v2 (svc)", job_items)
    qc_t = _template(env, "Final Cosmetic & Function Check (svc)", qc_items)
    gates = env["fix.qms.gate"]
    for code, checkpoint, template in (
        ("SVC-QG-01", "job_creation", job_t),
        ("SVC-QG-02", "qc_pass", qc_t),
    ):
        gates |= gates.create(
            {
                "name": "%s gate" % code,
                "code": code,
                "checkpoint": checkpoint,
                "mandatory_checklist_id": template.id,
                "blocking": True,
                "state": "active",
            }
        )
    # other active gates of the test database would also demand their template
    env["fix.qms.gate"].search(
        [("id", "not in", gates.ids), ("state", "=", "active")]
    )._guarded().write({"state": "retired"})
    return job_t, qc_t


def _inbox_approve(record, approver):
    task = record.approval_request_id.task_ids.filtered(lambda t: t.assigned_user_id == approver)
    assert task, "the request was not routed to %s" % approver.name
    task.with_user(approver).action_approve(comment="approved (svc test)")


# ============================================================ D2 - P0
def test_d2_the_screen_qc_path_reaches_ready_under_qg02(odoo_env, so):
    env = odoo_env
    _job_t, qc_t = _live_gates(env)
    _to_qc(env, so)
    inspector = _user(env, "qc", [QC])
    ienv = env(user=inspector)
    # 1. the inspector creates the inspection on the workspace form (stages ticked)
    res = _call(
        ienv,
        "model_write",
        model="fix.qc.checklist",
        record_id=False,
        values={
            "order_id": so.id,
            "visual_inspection_passed": True,
            "functional_test_passed": True,
            "safety_electrical_passed": True,
            "cleaning_sanitization_passed": True,
        },
    )
    assert "error" not in res, res
    checklist = env["fix.qc.checklist"].browse(res["id"])
    # it runs QG-02's template (not QG-01's), with its items copied in
    assert checklist.template_id == qc_t
    assert checklist.item_ids.mapped("template_item_id") == qc_t.item_ids
    assert not checklist.template_warning
    # 2. the inspector records each item's result through the form's grid
    rows = [
        {"id": item.id, "values": {"passed": True, "notes": "ok"}} for item in checklist.item_ids
    ]
    res = _call(
        ienv,
        "model_write",
        model="fix.qc.checklist",
        record_id=checklist.id,
        values={},
        lines={"field": "item_ids", "rows": rows, "removed": []},
    )
    assert "error" not in res, res
    assert all(checklist.item_ids.mapped("passed"))
    # 3. Complete Inspection, then Ready, through the screen actions
    res = _call(
        ienv, "model_action", model="fix.qc.checklist", ids=[checklist.id], method="action_complete"
    )
    assert res.get("success", True) and "error" not in res, res
    assert checklist.state == "passed"
    res = _call(ienv, "model_action", model="fix.service.order", ids=[so.id], method="action_ready")
    assert "error" not in res, res
    so.invalidate_recordset()
    assert so.state == "ready"


def test_d2_a_failed_item_on_the_screen_sends_the_order_to_rework(odoo_env, so):
    env = odoo_env
    _live_gates(env)
    _to_qc(env, so)
    inspector = _user(env, "qc", [QC])
    ienv = env(user=inspector)
    res = _call(
        ienv, "model_write", model="fix.qc.checklist", record_id=False, values={"order_id": so.id}
    )
    checklist = env["fix.qc.checklist"].browse(res["id"])
    first, *rest = checklist.item_ids
    rows = [{"id": first.id, "values": {"passed": False, "notes": "scratched lid"}}] + [
        {"id": i.id, "values": {"passed": True}} for i in rest
    ]
    _call(
        ienv,
        "model_write",
        model="fix.qc.checklist",
        record_id=checklist.id,
        values={},
        lines={"field": "item_ids", "rows": rows, "removed": []},
    )
    _call(
        ienv, "model_action", model="fix.qc.checklist", ids=[checklist.id], method="action_complete"
    )
    assert checklist.state == "failed"
    so.invalidate_recordset()
    assert so.state == "qc_failed"
    with pytest.raises(UserError):
        so.with_user(inspector).action_ready()


def test_d2_an_empty_gate_template_is_a_named_readiness_warning_not_a_dead_form(odoo_env, so):
    env = odoo_env
    _job_t, qc_t = _live_gates(env, job_items=0, qc_items=0)
    gate = env["fix.qms.gate"].search([("code", "=", "SVC-QG-02")])
    assert qc_t.name in gate.readiness_warning and "no items" in gate.readiness_warning
    report = env["fix.qms.gate"].m23_readiness_report()
    assert any(qc_t.name in line for line in report)
    _to_qc(env, so)
    inspector = _user(env, "qc", [QC])
    ienv = env(user=inspector)
    res = _call(
        ienv, "model_write", model="fix.qc.checklist", record_id=False, values={"order_id": so.id}
    )
    checklist = env["fix.qc.checklist"].browse(res["id"])
    assert checklist.template_id == qc_t and not checklist.item_ids
    assert qc_t.name in checklist.template_warning
    # nothing ticked: refused with the template named, not a bare "no items"
    res = _call(
        ienv, "model_action", model="fix.qc.checklist", ids=[checklist.id], method="action_complete"
    )
    assert not res.get("success", True) and qc_t.name in res["error"], res
    # the four stages stand in for the empty template; the gate is satisfied
    _call(
        ienv,
        "model_write",
        model="fix.qc.checklist",
        record_id=checklist.id,
        values={
            "visual_inspection_passed": True,
            "functional_test_passed": True,
            "safety_electrical_passed": True,
            "cleaning_sanitization_passed": True,
        },
    )
    _call(
        ienv, "model_action", model="fix.qc.checklist", ids=[checklist.id], method="action_complete"
    )
    assert checklist.state == "passed"
    _call(ienv, "model_action", model="fix.service.order", ids=[so.id], method="action_ready")
    so.invalidate_recordset()
    assert so.state == "ready"


def test_d2_item_results_are_the_inspectors_and_template_items_stay(odoo_env, so):
    env = odoo_env
    _live_gates(env)
    _to_qc(env, so)
    inspector = _user(env, "qc", [QC])
    clerk = _user(env, "clerk")
    checklist = env["fix.qc.checklist"].with_user(inspector).create({"order_id": so.id})
    item = checklist.item_ids[:1]
    with pytest.raises(UserError, match="QC Inspector records"), env.cr.savepoint():
        item.with_user(clerk).write({"passed": True})
    with pytest.raises(UserError, match="template"), env.cr.savepoint():
        item.with_user(inspector).unlink()
    item.with_user(inspector).write({"passed": True})
    assert item.passed


def test_d2_a_job_creation_inspection_runs_the_job_creation_template(odoo_env, so):
    env = odoo_env
    job_t, _qc_t = _live_gates(env)
    checklist = env["fix.qc.checklist"].create({"order_id": so.id, "checkpoint": "job_creation"})
    assert checklist.template_id == job_t


# ============================================================ QMS-D6
def _ncr_with_capa(env, severity="major"):
    ncr = env["fix.ncr"].create({"source": "qc", "severity": severity, "description": "svc qms-d6"})
    ncr.action_set_root_cause("hinge torque")
    owner = env["hr.employee"].create({"name": "SVC CAPA owner"})
    capa = ncr.action_open_capa("re-torque", preventive_action="torque gauge", owner_id=owner.id)
    return ncr, capa


def test_qmsd6_a_closed_capa_cannot_go_back_to_implemented(odoo_env):
    env = odoo_env
    _ncr, capa = _ncr_with_capa(env)
    implementer = _user(env, "impl")
    capa.with_user(implementer).sudo().action_implement()
    first_implementer = capa.implemented_by_id
    capa._guarded().write(
        {"state": "closed", "effectiveness_result": "effective", "verification_note": "seen"}
    )
    other = _user(env, "other")
    with pytest.raises(UserError, match="only an open CAPA is implemented"), env.cr.savepoint():
        capa.with_user(other).sudo().action_implement()
    capa.invalidate_recordset()
    assert capa.state == "closed" and capa.implemented_by_id == first_implementer


def test_qmsd6_an_ncr_does_not_close_under_a_live_capa(odoo_env):
    env = odoo_env
    ncr, capa = _ncr_with_capa(env, severity="minor")
    ncr._guarded().write({"disposition": "rework", "disposition_note": "reworked"})
    with pytest.raises(UserError, match="corrective action still open"), env.cr.savepoint():
        ncr.action_close()
    assert ncr.state == "capa_open"
    # and a closed NCR takes no new CAPA
    capa._guarded().write(
        {"state": "closed", "effectiveness_result": "effective", "verification_note": "seen"}
    )
    ncr.action_close()
    assert ncr.state == "closed"
    owner = env["hr.employee"].create({"name": "SVC owner 2"})
    with pytest.raises(UserError, match="is closed"), env.cr.savepoint():
        env["fix.capa"].with_user(_user(env, "qm", [QM])).create(
            {"ncr_id": ncr.id, "corrective_action": "again", "owner_id": owner.id}
        )


def test_qmsd6_a_passed_inspection_is_not_re_failed(odoo_env, so):
    env = odoo_env
    _to_qc(env, so)
    inspector = _user(env, "qc", [QC])
    checklist = (
        env["fix.qc.checklist"]
        .with_user(inspector)
        .create(
            {
                "order_id": so.id,
                "visual_inspection_passed": True,
                "functional_test_passed": True,
                "safety_electrical_passed": True,
                "cleaning_sanitization_passed": True,
            }
        )
    )
    checklist.with_user(inspector).action_complete()
    assert checklist.state == "passed"
    with pytest.raises(UserError, match="not directly"), env.cr.savepoint():
        checklist.with_user(inspector).action_fail_with_ncr()
    with pytest.raises(UserError, match="not directly"), env.cr.savepoint():
        checklist.sudo().action_fail_with_ncr()
    assert checklist.state == "passed" and not checklist.ncr_id


# ============================================================ owner decision 4
def _qms_people(env):
    maker = _user(env, "qm-maker", [QM])
    checker = _user(env, "qm-checker", [QM])
    return maker, checker


def test_routed_quality_policy_is_approved_from_a_second_qm_inbox(odoo_env):
    env = odoo_env
    maker, checker = _qms_people(env)
    policy = (
        env["fix.qms.policy"]
        .with_user(maker)
        .create({"name": "SVC policy", "year": "2031", "policy_text": "We fix it right."})
    )
    with pytest.raises(UserError, match="approver's inbox"), env.cr.savepoint():
        policy.with_user(checker).action_approve()
    policy.with_user(maker).action_request_approval()
    assert maker not in policy.approval_request_id.task_ids.mapped("assigned_user_id")
    _inbox_approve(policy, checker)
    assert policy.state == "approved" and policy.approval_state == "approved"


def test_routed_audit_programme_and_evidence_release(odoo_env):
    env = odoo_env
    maker, checker = _qms_people(env)
    process = env["fix.qms.process"].create(
        {"name": "SVC process", "code": "SVC-P-%d" % next(_SEQ)}
    )
    prog = (
        env["fix.qms.audit.programme"]
        .with_user(maker)
        .create(
            {
                "name": "SVC programme",
                "year": "20%d" % (40 + next(_SEQ) % 50),
                "process_ids": [(6, 0, process.ids)],
            }
        )
    )
    with pytest.raises(UserError, match="approver's inbox"), env.cr.savepoint():
        prog.with_user(checker).action_approve()
    prog.with_user(maker).action_request_approval()
    _inbox_approve(prog, checker)
    assert prog.state == "approved" and prog.approved_by_id == checker.employee_id

    att = env["ir.attachment"].create({"name": "evidence.pdf", "raw": b"%PDF svc"})
    rel = (
        env["fix.qms.evidence.release"]
        .with_user(maker)
        .create({"external_party": "BSTI", "request_note": "NCR log", "attachment_id": att.id})
    )
    with pytest.raises(UserError, match="approver's inbox"), env.cr.savepoint():
        rel.with_user(checker).action_approve()
    rel.with_user(maker).action_request_approval()
    assert maker not in rel.approval_request_id.task_ids.mapped("assigned_user_id")
    _inbox_approve(rel, checker)
    assert rel.state == "approved"
