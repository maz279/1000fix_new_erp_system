# ruff: noqa: F811 (fixtures are imported, and named as test parameters)
"""ERP readiness round 6 (SVC4 NEW-1, role holder): the real Workshop QC
Inspectors (cd_workshop QC group; three holders on fix_real) were refused
completing the order's M01 QC checklist - "Only a QC Inspector completes a
QC checklist" - because that check asks for cd_service_order's
group_so_qc_inspector, which they did not hold, so no real workshop holder
could pass a bench job whose order carries a QC gate.

The workshop QC inspector group now implies the M01 QC inspector role. One
real QC holder - the workshop group ONLY, no hand-added M01 group - completes
the checklist and passes the job; the technician who repaired it is still
refused (SOD-07) even when he also holds the QC role.
"""

from odoo import Command
from odoo.addons.cd_workshop.tests._m45_decided import calibrations_decided  # noqa: F401
from odoo.addons.cd_workshop.tests.test_a02aud1_m31 import (  # noqa: F401
    _at_qc,
    _gate,
    _no_live_gates,
    _template,
    m31,
    refused,
)
from odoo.exceptions import UserError

WS_QC = "cd_workshop.group_fix_workshop_qc_inspector"
SO_QC = "cd_service_order.group_so_qc_inspector"


def _order_checklist(m, code):
    env = m.env
    final = _template(env, "R6 Final " + code, items=("Screen free of dead pixels", "Screws"))
    _gate(env, final, code)
    job = _at_qc(m)
    checklist = job.order_id.qc_checklist_ids.filtered(lambda c: c.state == "pending")
    assert checklist.template_id == final
    return job, checklist


def _tick(checklist, user):
    checklist.with_user(user).write(
        {"item_ids": [Command.update(i.id, {"passed": True}) for i in checklist.item_ids]}
    )


def test_the_workshop_qc_group_alone_completes_the_checklist_and_passes_the_job(m31):
    qc = m31.qc
    assert m31.env.ref(SO_QC) not in qc.group_ids  # not hand-added
    assert qc.has_group(WS_QC) and qc.has_group(SO_QC)  # implied
    job, checklist = _order_checklist(m31, "R6-QG-01")
    _tick(checklist, qc)
    checklist.with_user(qc).action_complete()
    assert checklist.state == "passed" and checklist.inspected_by == qc
    job.with_user(qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready" and job.order_id.state == "ready"


def test_the_repairing_technician_is_still_refused_even_holding_the_qc_role(m31):
    env = m31.env
    job, checklist = _order_checklist(m31, "R6-QG-02")
    m31.tech.group_ids = [Command.link(env.ref(WS_QC).id)]
    assert m31.tech.has_group(SO_QC)
    _tick(checklist, m31.qc)
    with refused(env, UserError, "Segregation of duties"):
        checklist.with_user(m31.tech).action_complete()
    assert checklist.state == "pending"
