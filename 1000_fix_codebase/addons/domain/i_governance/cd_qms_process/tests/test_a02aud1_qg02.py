# A02 independent audit AUD1 (30 Nov 2026) - M01-N1: QC gate QG-02 is
# reachable from P03.
#
# Probe p05 on fix_real_a02aud: no service order could reach Ready from a
# P03 screen. The P03 checklist got no template (it ticks the four stages);
# an empty checklist ran QG-01's intake template; the gate's template had no
# items. Now:
#   * the release checklist runs the QC-pass gate's template, the P03 form's
#     checklist included, and its items load for the inspector to tick;
#   * the gate follows its template to the newest published version (where
#     a Quality Manager loads the items);
#   * an item-less template is a named readiness gap: the four stages stand
#     in for its items (merge with the ERP readiness wave D2, 1 Dec 2026);
#     a gate whose template has NO published version blocks with an OWNER
#     message, not a dead end;
#   * a template's items are the inspection: none can be dropped or renamed,
#     and a checklist that names a template must hold all of them.
#
# The P03 path runs through the real /p03/model/write and /p03/model/action
# handlers as a real QC inspector (not the superuser). odoo_env rolls back.
import base64
import itertools
from unittest import mock

import pytest
from odoo import Command
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api
from odoo.exceptions import UserError

_SEQ = itertools.count(1)


class _Request:
    def __init__(self, env):
        self.env = env


def _call(env, route, **kw):
    with mock.patch.object(api, "request", _Request(env)):
        return getattr(api.P03GenericApiController(), route)(**kw)


def _user(env, tag, groups, ou):
    n = next(_SEQ)
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "AUD1 %s %d" % (tag, n),
                "login": "aud1.qg.%s.%d@a02.test" % (tag, n),
                "group_ids": [(6, 0, [env.ref("base.group_user").id] + [g.id for g in groups])],
                "operating_unit_ids": [(6, 0, [ou.id])],
                "default_operating_unit_id": ou.id,
            }
        )
    )
    env["hr.employee"].create({"name": "AUD1 %s %d (emp)" % (tag, n), "user_id": user.id})
    return user


@pytest.fixture
def qg(odoo_env):
    env = odoo_env
    # isolate from the database's own gates (QG-01/QG-02 on a copied estate)
    # M01-N5: the owner's order OU scoping, on (the inspector holds the OU)
    env["ir.config_parameter"].sudo().set_param("cd_service_order.order_ou_scoping", "1")
    env["fix.qms.gate"].search([("state", "=", "active")])._guarded().write({"state": "retired"})
    n = next(_SEQ)
    ou = env["operating.unit"].create(
        {
            "name": "AUD1 QG OU %d" % n,
            "code": "AQG%d" % n,
            "company_id": env.company.id,
            "partner_id": env.company.partner_id.id,
        }
    )
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create(
        {"code": "AQGE%d" % n, "legal_name": "AUD1 QG Entity %d" % n, "company_id": env.company.id}
    )
    branch = env["fix.branch"].create(
        {
            "name": "AUD1 QG Branch %d" % n,
            "code": "AQGB%d" % n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    brand = env["fix.brand"].create({"name": "AUD1QG%d" % n, "code": "AQGBR%d" % n})
    model = env["fix.device.model"].create({"name": "AUD1 QG Phone %d" % n, "brand_id": brand.id})
    customer = env["res.partner"].create(
        {"name": "AUD1 QG Customer %d" % n, "phone": "01711%06d" % n}
    )
    inspector = _user(env, "qc", [env.ref("cd_service_order.group_so_qc_inspector")], ou)

    def order():
        device = env["fix.device"].create(
            {
                "device_model_id": model.id,
                "owner_id": customer.id,
                "serial_number": "AUD1-QG-%d-%d" % (n, next(_SEQ)),
            }
        )
        so = env["fix.service.order"].create(
            {
                "device_id": device.id,
                "customer_id": customer.id,
                "branch_id": branch.id,
                "service_type": "walk_in",
                "fault_description": "AUD1 QG fault",
            }
        )
        so.action_intake()
        so.action_start_diagnostic()
        so.action_request_estimate()
        est = env["fix.estimate"].create(
            {
                "order_id": so.id,
                "line_ids": [
                    Command.create(
                        {
                            "line_type": "labour",
                            "description": "Fix",
                            "quantity": 1,
                            "unit_price": 900,
                        }
                    )
                ],
            }
        )
        est.action_send()
        est.action_approve()
        so.action_start_repair()
        so.action_submit_qc()
        return so

    class NS:
        pass

    ns = NS()
    ns.env, ns.ou, ns.branch, ns.inspector, ns.order = env, ou, branch, inspector, order
    return ns


def _template(env, name, items=("Screen lights evenly", "Charges at 5 V")):
    """A Quality Manager's template (test data: the real items are M23's)."""
    template = env["fix.qms.checklist"].create(
        {
            "name": name,
            "checklist_type": "qc",
            "item_ids": [
                Command.create(
                    {
                        "name": item,
                        "response_type": "pass_fail",
                        "acceptance_criteria": "as specified",
                        "evidence_required": "none",
                    }
                )
                for item in items
            ],
        }
    )
    template.action_publish()
    return template


def _itemless_published(env, name):
    """A template published with 0 items, as the live ones were (content
    load before FR-QMS-011 refused it)."""
    template = env["fix.qms.checklist"].create({"name": name, "checklist_type": "qc"})
    template._guarded().write({"state": "published"})
    return template


def _gate(env, template, code, checkpoint="qc_pass"):
    return env["fix.qms.gate"].create(
        {
            "name": "AUD1 %s" % code,
            "code": code,
            "checkpoint": checkpoint,
            "mandatory_checklist_id": template.id,
            "blocking": True,
            "state": "active",
        }
    )


def _p03_checklist(qg, so, stages=True):
    """The P03 QC form's save, as the inspector."""
    env = qg.env(user=qg.inspector.id)
    values = {"order_id": so.id}
    if stages:
        values.update(
            {
                "visual_inspection_passed": True,
                "functional_test_passed": True,
                "safety_electrical_passed": True,
                "cleaning_sanitization_passed": True,
            }
        )
    res = _call(env, "model_write", model="fix.qc.checklist", record_id=False, values=values)
    assert "error" not in res, res
    return qg.env["fix.qc.checklist"].browse(res["id"])


def _p03_tick(qg, checklist, passed=True):
    env = qg.env(user=qg.inspector.id)
    rows = [
        {"id": item.id, "values": {"name": item.name, "passed": passed, "notes": "checked"}}
        for item in checklist.item_ids
    ]
    return _call(
        env,
        "model_write",
        model="fix.qc.checklist",
        record_id=checklist.id,
        values={"order_id": checklist.order_id.id},
        lines={"field": "item_ids", "rows": rows, "removed": []},
    )


def _p03_action(qg, model, record, method):
    env = qg.env(user=qg.inspector.id)
    return _call(env, "model_action", model=model, ids=[record.id], method=method, kwargs={})


# ------------------------------------------------------------------ the headline
def test_p03_qc_runs_the_qc_gate_template_and_reaches_ready_then_delivery(qg):
    env = qg.env
    intake = _template(env, "AUD1 Intake Template", items=("Accessories logged",))
    final = _template(env, "AUD1 Final Check")
    # QG-01 first in the register, as live: A10 resolved ITS template
    _gate(env, intake, "AUD1-QG-01", checkpoint="job_creation")
    _gate(env, final, "AUD1-QG-02")
    so = qg.order()
    assert so.operating_unit_id == qg.ou  # M01-N5: the order is OU-scoped
    # entering QC Pending opened the release inspection with the gate's items
    seeded = so.qc_checklist_ids.filtered(lambda c: c.state == "pending")
    assert seeded.template_id == final and len(seeded.item_ids) == 2
    # the P03 form's own checklist (the four stages ticked) runs QG-02's
    # template too - not QG-01's, and not none
    checklist = _p03_checklist(qg, so)
    assert checklist.template_id == final
    assert checklist.item_ids.mapped("template_item_id") == final.item_ids
    assert checklist.operating_unit_id == qg.ou
    # nothing ticked yet: completing would fail the order into rework, so the
    # inspector ticks the template items on the P03 grid first
    res = _p03_tick(qg, checklist)
    assert "error" not in res, res
    checklist.invalidate_recordset()
    assert all(checklist.item_ids.mapped("passed"))
    res = _p03_action(qg, "fix.qc.checklist", checklist, "action_complete")
    assert "error" not in res, res
    assert checklist.state == "passed"
    assert checklist.inspected_by == qg.inspector
    # Ready from the P03 order screen, as the inspector
    so.with_user(qg.inspector).action_ready()
    assert so.state == "ready"
    # ...and on to delivery (the hand-over evidence and the counter payment
    # are M01's own gates, set up here)
    report = env["ir.attachment"].create(
        {
            "name": "report.pdf",
            "datas": base64.b64encode(b"%PDF-1.4"),
            "res_model": so._name,
            "res_id": so.id,
        }
    )
    so.sudo().write(
        {
            "delivery_otp_verified": True,
            "recipient_name": "AUD1 Customer",
            "service_report_attachment_id": report.id,
        }
    )
    # M04's open-drawer rule is tested there; this test opens no drawer
    env["ir.config_parameter"].set_param("cd_front_desk.order_cash_requires_open_shift", "0")
    so._fix_record_settlement(so._fix_amount_due(), "AUD1-RCPT-1", "counter")
    so.action_deliver()
    assert so.state == "delivered"


def test_a_stage_only_checklist_no_longer_bypasses_the_gate_template(qg):
    env = qg.env
    final = _template(env, "AUD1 Final Bypass")
    _gate(env, final, "AUD1-QG-02B")
    so = qg.order()
    checklist = _p03_checklist(qg, so)
    # the four stages ticked, the template items not: the inspection fails
    res = _p03_action(qg, "fix.qc.checklist", checklist, "action_complete")
    assert "error" not in res, res
    assert checklist.state == "failed"
    assert so.state == "qc_failed"


def test_an_itemless_gate_template_is_a_readiness_gap_the_stages_stand_in_for(qg):
    """Merged decision (1 Dec 2026, ERP readiness D2 over A02-AUD1 S3): an
    item-less published template no longer blocks Ready. The gate names the
    gap for the Quality Manager and the inspector's four stages stand in."""
    env = qg.env
    hollow = _itemless_published(env, "AUD1 Hollow Final Check")
    gate = _gate(env, hollow, "AUD1-QG-02H")
    assert hollow.name in gate.readiness_warning and "no items" in gate.readiness_warning
    so = qg.order()
    # nothing is seeded from a template with no items...
    assert not so.qc_checklist_ids
    # ...the P03 stage checklist runs the template and its stages are the items
    checklist = _p03_checklist(qg, so)
    assert checklist.template_id == hollow and not checklist.item_ids
    assert hollow.name in checklist.template_warning
    assert "error" not in _p03_action(qg, "fix.qc.checklist", checklist, "action_complete")
    assert checklist.state == "passed" and len(checklist.item_ids) == 4
    so.with_user(qg.inspector).action_ready()
    assert so.state == "ready"


def test_a_gate_with_no_published_version_blocks_with_an_owner_message(qg):
    env = qg.env
    final = _template(env, "AUD1 Retired Final Check")
    _gate(env, final, "AUD1-QG-02R")
    final._guarded().write({"state": "retired"})
    so = qg.order()
    checklist = _p03_checklist(qg, so)
    assert "error" not in _p03_action(qg, "fix.qc.checklist", checklist, "action_complete")
    # Ready names the gap and its owner, instead of "complete that checklist
    # first" (which nobody could)
    with pytest.raises(UserError, match="no published version.*OWNER - the Quality Manager"):
        so.with_user(qg.inspector).action_ready()


def test_the_gate_follows_its_template_to_the_new_version_with_items(qg):
    env = qg.env
    hollow = _itemless_published(env, "AUD1 Versioned Check")
    _gate(env, hollow, "AUD1-QG-02V")
    # the Quality Manager loads the items on a new version and publishes it
    new_id = hollow.action_new_version()[0]
    v2 = env["fix.qms.checklist"].browse(new_id)
    v2.write(
        {"item_ids": [Command.create({"name": "Lid closes flush", "response_type": "pass_fail"})]}
    )
    v2.action_publish()
    hollow.action_retire()
    so = qg.order()
    checklist = _p03_checklist(qg, so, stages=False)
    assert checklist.template_id == v2 and len(checklist.item_ids) == 1
    assert "error" not in _p03_tick(qg, checklist)
    assert "error" not in _p03_action(qg, "fix.qc.checklist", checklist, "action_complete")
    so.with_user(qg.inspector).action_ready()
    assert so.state == "ready"


def test_template_items_cannot_be_dropped_renamed_or_bypassed(qg):
    env = qg.env
    final = _template(env, "AUD1 Final Integrity")
    _gate(env, final, "AUD1-QG-02I")
    so = qg.order()
    checklist = _p03_checklist(qg, so)
    item = checklist.item_ids[:1].with_user(qg.inspector)
    with pytest.raises(UserError, match="item of the M23 checklist template"):
        item.write({"name": "Something easier"})
    # removing a row through the P03 grid is refused, nothing is lost
    res = _call(
        env(user=qg.inspector.id),
        "model_write",
        model="fix.qc.checklist",
        record_id=checklist.id,
        values={"order_id": so.id},
        lines={"field": "item_ids", "rows": [], "removed": [checklist.item_ids[:1].id]},
    )
    assert "M23 checklist template" in res.get("error", "")
    assert len(checklist.item_ids) == 2
    # p05 path C: the template named on a checklist with other items
    forged = env["fix.qc.checklist"].create(
        {
            "order_id": so.id,
            "template_id": final.id,
            "item_ids": [Command.create({"name": "Final check", "passed": True})],
        }
    )
    with pytest.raises(UserError, match="lacks its item"):
        forged.with_user(qg.inspector).action_complete()
