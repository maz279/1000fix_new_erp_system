# ruff: noqa: F811 (fixtures are imported, and named as test parameters)
"""ERP readiness round 2 (1 Dec 2026), N3: the inspector COMPLETES the order's
QC checklist of the round (the QC gate's template items ticked) and then
passes the workshop job. The completed inspection is the round's record: the
job and the order go Ready. Before the fix the bench pass looked only at
OPEN checklists, opened a fresh unticked copy of the template and refused.

Non-admin users of the A02 P0 fixture; the superuser sets up only.
``odoo_env`` rolls back after every test.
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

SO_QC = "cd_service_order.group_so_qc_inspector"


def _inspector(m):
    """The workshop QC inspector also holds the M01 inspector role that
    completes an order's checklist (R-12 carries both)."""
    m.qc.group_ids = [Command.link(m.env.ref(SO_QC).id)]
    return m.qc


def _completed_inspection(m):
    env = m.env
    final = _template(env, "SVC2 Final Check", items=("Screen free of dead pixels", "Screws"))
    _gate(env, final, "SVC2-QG-02")
    job = _at_qc(m)
    so = job.order_id
    qc = _inspector(m)
    checklist = so.qc_checklist_ids.filtered(lambda c: c.state == "pending")
    assert checklist.template_id == final and len(checklist.item_ids) == 2
    checklist.with_user(qc).write(
        {"item_ids": [Command.update(i.id, {"passed": True}) for i in checklist.item_ids]}
    )
    checklist.with_user(qc).action_complete()
    assert checklist.state == "passed" and checklist.qc_round == so.qc_round
    assert so.state == "qc_pending" and job.state == "qc_pending"
    return job, so, checklist, qc


def test_complete_the_checklist_then_pass_the_job_releases_the_order(m31):
    job, so, checklist, qc = _completed_inspection(m31)
    job.with_user(qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready"
    assert so.state == "ready"
    # the completed inspection stood as the round's record: no unticked copy
    assert so.qc_checklist_ids == checklist
    assert checklist.state == "passed" and checklist.inspected_by == qc


def test_a_failed_bench_pass_after_a_completed_inspection_is_not_ready(m31):
    """A bench failure is still recorded as the round's newest inspection,
    so the order cannot go Ready on the earlier pass."""
    job, so, _checklist, qc = _completed_inspection(m31)
    job.with_user(qc).action_fail_qc(reason="display flickers under load")
    assert so.state != "ready"
    assert job.state != "ready"


def test_an_unticked_open_checklist_still_refuses_the_pass(m31):
    """The fix does not open the gate around an inspection nobody did."""
    env = m31.env
    final = _template(env, "SVC2 Unticked", items=("Hinge tight",))
    _gate(env, final, "SVC2-QG-02U")
    job = _at_qc(m31)
    with refused(env, UserError, "tick the item\\(s\\) you inspected"):
        job.with_user(_inspector(m31)).action_pass_qc(notes="bench ok")
    assert job.state == "qc_pending" and job.order_id.state == "qc_pending"
