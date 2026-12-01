"""A02 independent audit AUD1 (30 Nov 2026) - M31 and the M31 side of M01.

M31-N1  the bench QC writes the order checklist the active QC gate accepts:
        it completes the order's open inspection (the gate's template items,
        ticked by the inspector); an item-less template is a named readiness
        gap the bench result stands in for (merge with ERP readiness D2).
M01-N2  an order is not Ready while its workshop job is still on the bench;
        the delivered-order consumer flags a job it cannot close.
M31-N2  every repair level is certification-gated (BRU-WSR-02).
M31-N3  the burn-in evaluator, outgoing-staging alert and shift-close
        storage prompt run from crons.
M31-N4  a job takes its workshop's OU; the order's branch reads it; a
        workshop user reaches a depot order of another branch.
M02-N8  field.workshop_transfer_requested opens the order's workshop job.
M01-N10 the workshop's cost reaches the order's cost and margin.

Non-admin users of the A02 P0 fixture (``m31``); the superuser sets up only.
``odoo_env`` rolls back after every test.
"""

from datetime import timedelta

import pytest
from odoo import Command, fields
from odoo.exceptions import AccessError, UserError

from . import test_a02_p0_m31 as a02
from ._m45_decided import calibrations_decided  # noqa: F401 - autouse fixture

m31 = a02.m31
refused, _to_repair, _evidence, _protocol_passed, _set_order_state = (
    a02.refused,
    a02._to_repair,
    a02._evidence,
    a02._protocol_passed,
    a02._set_order_state,
)


@pytest.fixture(autouse=True)
def _no_live_gates(odoo_env):
    """Each test names its own QC gate (the copied estate's QG-01/QG-02 have
    item-less templates)."""
    odoo_env["fix.qms.gate"].search([("state", "=", "active")])._guarded().write(
        {"state": "retired"}
    )


def _template(env, name, items=("Screen lights evenly", "Charges at 5 V")):
    template = env["fix.qms.checklist"].create(
        {
            "name": name,
            "checklist_type": "qc",
            "item_ids": [Command.create({"name": i, "response_type": "pass_fail"}) for i in items],
        }
    )
    template.action_publish()
    return template


def _gate(env, template, code):
    return env["fix.qms.gate"].create(
        {
            "name": "AUD1 %s" % code,
            "code": code,
            "checkpoint": "qc_pass",
            "mandatory_checklist_id": template.id,
            "blocking": True,
            "state": "active",
        }
    )


def _at_qc(m):
    """An L1 depot job at QC Pending (its order followed it there), with its
    protocol passed and its evidence pack."""
    job = m.job()
    _to_repair(m, job)
    _protocol_passed(m, job)
    job.action_submit_qc()
    _evidence(m, job, "post_repair_photo", "test_log")
    assert job.order_id.state == "qc_pending"
    return job


# ============================================================ M31-N1 bench QC
def test_bench_qc_completes_the_order_checklist_the_gate_accepts(m31):
    env = m31.env
    final = _template(env, "AUD1 Bench Final")
    _gate(env, final, "AUD1-B-QG-02")
    job = _at_qc(m31)
    so = job.order_id
    # QC Pending opened the release inspection with the gate's items
    open_one = so.qc_checklist_ids.filtered(lambda c: c.state == "pending")
    assert open_one.template_id == final and len(open_one.item_ids) == 2
    # the inspector has not ticked the template items: the bench pass says
    # exactly where to tick them, and nothing moves
    with refused(env, UserError, "tick the item\\(s\\) you inspected"):
        job.with_user(m31.qc).action_pass_qc(notes="bench ok")
    assert job.state == "qc_pending" and so.state == "qc_pending"
    # a result is an appointed inspector's to record (ERP readiness D2): the
    # repairing technician cannot tick them
    with refused(env, UserError, "Only a QC Inspector records"):
        open_one.with_user(m31.tech).write(
            {"item_ids": [Command.update(i.id, {"passed": True}) for i in open_one.item_ids]}
        )
    # the inspector ticks them on the order's checklist (the P03 grid write)
    open_one.with_user(m31.qc).write(
        {"item_ids": [Command.update(i.id, {"passed": True}) for i in open_one.item_ids]}
    )
    job.with_user(m31.qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready"
    assert so.state == "ready"
    open_one.invalidate_recordset()
    assert open_one.state == "passed" and open_one.template_id == final
    assert open_one.inspected_by == m31.qc
    # the bench results are on it with the template items
    assert "Workshop QC of %s" % job.name in open_one.item_ids.mapped("name")
    assert len(so.qc_checklist_ids) == 1


def test_bench_qc_under_an_itemless_template_is_a_named_readiness_gap(m31):
    """Merged decision (1 Dec 2026, ERP readiness D2): an item-less published
    template is a readiness gap the gate names, not a dead end; the bench
    result is the inspection meanwhile."""
    env = m31.env
    hollow = env["fix.qms.checklist"].create({"name": "AUD1 Hollow Bench", "checklist_type": "qc"})
    hollow._guarded().write({"state": "published"})
    gate = _gate(env, hollow, "AUD1-B-QG-02H")
    assert hollow.name in gate.readiness_warning
    job = _at_qc(m31)
    job.with_user(m31.qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready" and job.order_id.state == "ready"
    checklist = job.order_id.qc_checklist_ids.filtered(lambda c: c.state == "passed")
    assert checklist.template_id == hollow


def test_bench_qc_without_a_gate_still_releases(m31):
    job = _at_qc(m31)
    job.with_user(m31.qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready" and job.order_id.state == "ready"


# ============================================================ M01-N2
def test_an_order_is_not_ready_while_its_workshop_job_is_on_the_bench(m31):
    env = m31.env
    job = m31.job()
    _to_repair(m31, job)
    so = job.order_id
    assert so.state == "in_repair"
    so.action_submit_qc()  # the counter submits the ORDER, bypassing the bench
    a02._passed_checklist(m31, so)
    with refused(env, UserError, "workshop job %s is" % job.name):
        so.action_ready()
    assert so.state == "qc_pending"
    # a cancelled job no longer holds the order
    job.sudo().action_cancel(reason="customer took it to the counter")
    so.action_ready()
    assert so.state == "ready"


def test_the_delivered_consumer_flags_a_job_it_cannot_close(m31):
    env = m31.env
    m31.workshop.manager_id = env["hr.employee"].search([("user_id", "=", m31.supv.id)])
    job = m31.job()
    _to_repair(m31, job)
    _set_order_state(job.order_id, "delivered")
    res = (
        env["fix.workshop.job"]
        .sudo()
        .consume_service_order_delivered({"payload": {"order_id": job.order_id.id}})
    )
    assert res["stranded"] == [job.id] and not res["closed"]
    assert job.state == "in_repair"
    acts = env["mail.activity"].search(
        [("res_model", "=", job._name), ("res_id", "=", job.id), ("user_id", "=", m31.supv.id)]
    )
    assert acts and "delivered while job" in acts[:1].summary


# ============================================================ M02-N8
def test_a_field_workshop_transfer_opens_the_orders_job(m31):
    env = m31.env
    so = m31.order(state="in_repair")
    Job = env["fix.workshop.job"]
    event = {"payload": {"service_order_id": so.id, "reason": "needs board work"}}
    with refused(env, UserError, "only from the event relay"):
        Job.with_user(m31.tech).consume_field_workshop_transfer(event)
    res = Job.sudo().consume_field_workshop_transfer(event)
    job = Job.browse(res["created"])
    assert job.order_id == so and job.state == "draft"
    # idempotent: one live job per order
    assert Job.sudo().consume_field_workshop_transfer(event) == {"existing": job.ids}


def test_deployment_consumer_and_crons_are_wired(m31):
    env = m31.env
    consumer = env.ref("cd_workshop.consumer_field_workshop_transfer_requested")
    assert consumer.event_type == "field.workshop_transfer_requested"
    assert consumer.model == "fix.workshop.job"
    assert hasattr(env["fix.workshop.job"], consumer.method)
    for xmlid, method in (
        ("cd_workshop.ir_cron_workshop_burn_in_evaluator", "_cron_burn_in_evaluator"),
        ("cd_workshop.ir_cron_workshop_outgoing_staging_alert", "_cron_outgoing_staging_alert"),
        ("cd_workshop.ir_cron_workshop_shift_storage_prompt", "_cron_shift_close_storage_prompt"),
    ):
        cron = env.ref(xmlid)
        assert cron.active and method in cron.code
        assert hasattr(env["fix.workshop.job"], method)


# ============================================================ M31-N3 crons
def test_the_burn_in_evaluator_prompts_then_escalates(m31):
    env = m31.env
    m31.workshop.manager_id = env["hr.employee"].search([("user_id", "=", m31.supv.id)])
    job = m31.job()
    _to_repair(m31, job)
    _protocol_passed(m31, job, burn_in_minutes=30)
    job.action_start_burn_in()
    Job = env["fix.workshop.job"]
    assert Job._cron_burn_in_evaluator() == {"prompted": 0, "escalated": 0}
    job._guarded().write({"burn_in_started_at": fields.Datetime.now() - timedelta(hours=3)})
    env["ir.config_parameter"].sudo().set_param("cd_workshop.burn_in_escalate_minutes", "60")
    assert Job._cron_burn_in_evaluator() == {"prompted": 1, "escalated": 1}
    # a re-run does not stack prompts
    assert Job._cron_burn_in_evaluator() == {"prompted": 0, "escalated": 0}
    users = (
        env["mail.activity"]
        .search([("res_model", "=", job._name), ("res_id", "=", job.id)])
        .mapped("user_id")
    )
    assert m31.tech in users and m31.supv in users


def test_the_staging_alert_and_storage_prompt(m31):
    env = m31.env
    m31.workshop.manager_id = env["hr.employee"].search([("user_id", "=", m31.supv.id)])
    Job = env["fix.workshop.job"]
    released = m31.job()
    env.cr.execute(
        "UPDATE fix_workshop_job SET state='released', released_at=%s WHERE id=%s",
        (fields.Datetime.now() - timedelta(hours=30), released.id),
    )
    released.invalidate_recordset()
    assert Job._cron_outgoing_staging_alert()["alerted"] == 1
    assert "outgoing staging" in released.order_id.message_ids[:1].body
    held = m31.job()
    _to_repair(m31, held)
    held._guarded().write({"high_value_device": True})
    assert Job._cron_shift_close_storage_prompt()["prompted"] >= 1
    assert env["mail.activity"].search_count(
        [("res_model", "=", held._name), ("res_id", "=", held.id), ("user_id", "=", m31.supv.id)]
    )


# ============================================================ M31-N2
def test_l1_jobs_are_certification_gated_when_a_competency_covers_them(m31):
    env = m31.env
    if "fix.certification" not in env or "fix.competency" not in env:
        pytest.skip("M22 not installed")
    device = m31.order().device_id.sudo()
    env.cr.execute(
        "UPDATE fix_device_model SET device_type='smartphone' WHERE id=%s",
        (device.device_model_id.id,),
    )
    env.cr.execute("UPDATE fix_device SET device_type='smartphone' WHERE id=%s", (device.id,))
    env.invalidate_all()

    def diagnosed():
        job = m31.job(device_id=device.id)
        job.action_intake()
        job.action_diagnostic()
        job.write({"bench_id": m31.l1.id})
        return job

    # no gating competency covers the device, the owner's switch off: the L1
    # allocation is advisory (a configuration gap, not a competency gap)
    first = diagnosed()
    if first._m31_gating_competency_in_scope():
        pytest.skip("this database already gates the fixture's device")
    first.action_start_repair()
    assert first.state == "in_repair"
    # once M22 gates the device, an uncertified technician is refused on L1
    device = first.device_id
    env["fix.competency"].create(
        {
            "name": "AUD1 %s handling" % (device.device_type or "device"),
            "code": "AUD1-L1-%d" % first.id,
            "required_for_dispatch": True,
            "device_type": device.device_type or "smartphone",
        }
    )
    second = diagnosed()
    assert second._m31_gating_competency_in_scope(), second.device_id.device_type
    verdict = env["fix.certification"].dispatch_eligibility(
        second.technician_id,
        device_type=second.device_id.device_type,
        brand_id=second.device_id.brand_id.id,
        repair_tier="l1",
        fail_closed_param="cd_competency.workshop_gate_fail_closed",
    )
    assert not verdict[0], verdict
    with refused(env, UserError, "M22 Certification Gate"):
        second.action_start_repair()
    assert second.state == "diagnostic"


def test_the_owner_switch_closes_the_l1_advisory_window(m31):
    env = m31.env
    if "fix.certification" not in env:
        pytest.skip("M22 not installed")
    env["ir.config_parameter"].sudo().set_param("cd_competency.workshop_gate_fail_closed", "1")
    job = m31.job()
    job.action_intake()
    job.action_diagnostic()
    job.write({"bench_id": m31.l1.id})
    with refused(env, UserError, "M22 Certification Gate"):
        job.action_start_repair()


# ============================================================ M31-N4 / M01-N5
def test_jobs_take_the_workshop_ou_and_the_depot_flow_crosses_branches(m31):
    env = m31.env
    depot_ou = env["operating.unit"].create(
        {
            "name": "AUD1 Depot OU",
            "code": "AUD1DOU",
            "company_id": env.company.id,
            "partner_id": env.company.partner_id.id,
        }
    )
    branch_ou = env["operating.unit"].create(
        {
            "name": "AUD1 Branch OU",
            "code": "AUD1BOU",
            "company_id": env.company.id,
            "partner_id": env.company.partner_id.id,
        }
    )
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1)
    branch = env["fix.branch"].create(
        {
            "name": "AUD1 OU Branch",
            "code": "AUD1OUB",
            "entity_id": entity.id,
            "operating_unit_id": branch_ou.id,
        }
    )
    m31.workshop.operating_unit_id = depot_ou
    so = m31.order()
    so.sudo()._guarded().write({"branch_id": branch.id, "operating_unit_id": branch_ou.id})
    # the hand-over to the workshop (M01's bridge, as the counter does it)
    job = so.action_create_workshop_job(workshop_id=m31.workshop.id)
    assert job.operating_unit_id == depot_ou

    def user(tag, ou, groups):
        u, _e = a02._user(env, tag, groups)
        u.write({"operating_unit_ids": [(6, 0, [ou.id])], "default_operating_unit_id": ou.id})
        return u

    depot_tech = user("depot", depot_ou, [env.ref("cd_workshop.group_fix_workshop_user")])
    # N1 (owner decision 2): the counter is the front desk (a plain employee
    # reads no job); the stranger below stays a plain employee
    counter = user("counter", branch_ou, [env.ref("cd_rbac_ext.group_ws_front_desk")])
    stranger = user("stranger", depot_ou, [])
    # the depot technician (depot OU only) reaches the branch order of his job
    assert so.with_user(depot_tech).read(["name"])
    # the branch reads the job held in the depot's OU
    assert job.with_user(counter).read(["state"])
    with pytest.raises(AccessError):
        job.with_user(counter).write({"fault_description": "edited at the counter"})
    # someone outside both (not in the workshop) reads neither the order...
    with pytest.raises(AccessError):
        so.with_user(stranger).read(["name"])


# ============================================================ M01-N10
def test_the_workshop_cost_reaches_the_order_margin(m31):
    job = m31.job().sudo()
    so = job.order_id
    job._guarded().write({"labour_total": 1200.0})
    job.invalidate_recordset()
    assert job.total_repair_cost >= 1200.0
    so.invalidate_recordset()
    assert so.cost_labour_bdt == pytest.approx(job.total_repair_cost - job.parts_total)
    assert so.total_cost_bdt == pytest.approx(job.total_repair_cost)
    assert so.margin_bdt == pytest.approx(so.revenue_net_bdt - so.total_cost_bdt)
    # the cost view is management's: a technician does not read it
    with pytest.raises(AccessError):
        so.with_user(m31.tech).read(["margin_bdt"])
