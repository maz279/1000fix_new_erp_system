# ruff: noqa: F401, F811 (the m6 fixture is imported, and named as test parameters)
"""A02 lead gaps (1 Dec 2026), M06-N7: FR-DTS-026 and FR-DTS-030.

FR-DTS-026  the M45 equipment used on a case: only a fit instrument; M45
            records the use against its calibration; the rate is stamped.
FR-DTS-030  the case costing: labour (finished attempts x the labour rate),
            equipment time, donor media, consumables and partner cost against
            the billed fee, with the margin. Fail-closed: hours with no rate
            are never costed at zero - the costing is incomplete, the note
            names the OWNER parameter and no margin is shown.

Real non-superuser users (the m6 fixture); ``odoo_env`` rolls back.
"""

from datetime import timedelta

import pytest
from odoo import fields
from odoo.addons.cd_data_case.tests.test_a02_p1p2_cd_data_case import CASE, QUOTE, m6
from odoo.exceptions import AccessError, UserError

LABOUR = "cd_data_case.labour_rate_per_hour"
EQUIPMENT = "cd_data_case.equipment_rate_per_hour"
TOOL = "fix.data.case.tool.use"
COST = "fix.data.case.cost.line"


@pytest.fixture
def rates(m6):
    P = m6.env["ir.config_parameter"].sudo()
    P.set_param(LABOUR, "")
    P.set_param(EQUIPMENT, "")
    yield P
    m6.env.registry.clear_cache("stable")


def _instrument(m6, code, calibrated=True):
    env = m6.env
    today = fields.Date.today()
    eq = env["fix.equipment"].create({"code": code, "name": "Recovery imager %s" % code})
    if calibrated:
        cal = env["fix.calibration"].create(
            {
                "equipment_id": eq.id,
                "calibrated_on": today - timedelta(days=5),
                "next_due": today + timedelta(days=360),
                "standard_ref": "STD-M06-N7",
                "result": "pass",
            }
        )
        if "decision_state" in cal._fields:
            cal.sudo()._guarded().write({"decision_state": "accepted"})
    return eq


def _in_recovery(m6):
    """A case in recovery under an accepted quote of 15,000 + donor 2,000,
    with one finished 3-hour attempt."""
    case = m6.new_case(serial="WD-N7-%d" % m6.n)
    m6.custody(case)
    case.action_route_to_z4()
    m6.evaluate(case)
    q = m6.quote(case, amount=15000, donor_fee_bdt=2000)
    q.action_send()
    q.action_accept(acceptance_reference="OTP-N7%04d" % m6.n)
    case.action_start_recovery()
    started = fields.Datetime.now() - timedelta(hours=3)
    m6.env["fix.data.recovery.attempt"].with_user(m6.tech).create(
        {"case_id": case.id, "method": "software_scan", "started_at": started}
    ).action_finish(outcome="success")
    return case


def _costing(case, user):
    fields_ = [
        "cost_labour_hours",
        "cost_labour",
        "cost_equipment_hours",
        "cost_equipment",
        "cost_donor",
        "cost_consumables",
        "cost_partner",
        "cost_other",
        "cost_total",
        "cost_billed_fee",
        "cost_margin",
        "cost_margin_pct",
        "cost_complete",
        "cost_note",
    ]
    rec = case.with_user(user)
    rec.env.invalidate_all()  # a new request: nothing computed before is reused
    return rec.read(fields_)[0]


def test_n7_equipment_use_passes_the_m45_gate_and_is_recorded_in_m45(m6, rates):
    case = _in_recovery(m6)
    Tool = m6.env[TOOL].with_user(m6.tech)
    never = _instrument(m6, "N7-NEVER-%d" % m6.n, calibrated=False)
    with pytest.raises(UserError, match="never been calibrated"):
        Tool.create({"case_id": case.id, "equipment_id": never.id, "hours": 1.0})
    imager = _instrument(m6, "N7-IMG-%d" % m6.n)
    use = Tool.create({"case_id": case.id, "equipment_id": imager.id, "hours": 2.0})
    # M45's own usage row, stamped with the calibration that covered the use
    usage = use.sudo().usage_id
    assert usage.equipment_id == imager and usage.job_ref == case.sudo().name
    assert usage.source_model == CASE and usage.source_res_id == case.id
    assert usage.calibration_id and usage.used_by_id == m6.tech
    assert use.sudo().recorded_by_id == m6.tech
    # what was used and for how long is evidence
    with pytest.raises(UserError, match="workflow"):
        use.write({"hours": 0.5})
    # a colleague not named on the case cannot record on it
    with pytest.raises((AccessError, UserError)):
        m6.env[TOOL].with_user(m6.tech2).create(
            {"case_id": case.id, "equipment_id": imager.id, "hours": 1.0}
        )
    # a case not in recovery takes no equipment use
    fresh = m6.new_case(serial="WD-N7-NEW-%d" % m6.n)
    with pytest.raises(UserError, match="in recovery"):
        Tool.create({"case_id": fresh.id, "equipment_id": imager.id, "hours": 1.0})


def test_n7_case_costing_is_incomplete_without_rates_then_rolls_up_the_margin(m6, rates):
    case = _in_recovery(m6)
    imager = _instrument(m6, "N7-PC3K-%d" % m6.n)
    m6.env[TOOL].with_user(m6.tech).create(
        {"case_id": case.id, "equipment_id": imager.id, "hours": 2.0}
    )
    Cost = m6.env[COST].with_user(m6.tech)
    consumable = Cost.create(
        {
            "case_id": case.id,
            "cost_type": "consumable",
            "description": "Cleanroom wipes and head-comb",
            "reference": "REQ-N7-1",
            "amount": 500.0,
        }
    )
    Cost.create(
        {
            "case_id": case.id,
            "cost_type": "partner",
            "description": "Partner lab firmware module",
            "reference": "PINV-N7-9",
            "amount": 3000.0,
        }
    )
    case.sudo().write({"donor_cost_bdt": 1200.0})
    # a recorded cost is evidence: the staff cannot change it, a lab manager can
    with pytest.raises(AccessError, match="Lab Manager"):
        consumable.write({"amount": 50.0})
    consumable.with_user(m6.manager).write({"amount": 500.0})
    # the case staff do not read the costing; a lab manager does
    with pytest.raises(AccessError):
        _costing(case, m6.tech)
    # no rate: never costed at zero - incomplete, OWNER parameters named, no margin
    seen = _costing(case, m6.manager)
    print("M06-N7 without rates", seen)
    assert seen["cost_labour_hours"] == pytest.approx(3.0, abs=0.02)
    assert not seen["cost_complete"]
    assert LABOUR in seen["cost_note"] and EQUIPMENT in seen["cost_note"]
    assert seen["cost_margin"] == 0.0 and seen["cost_margin_pct"] == 0.0
    # the owner names the rates (a per-equipment rate beats the default)
    rates.set_param(LABOUR, "400")
    rates.set_param(EQUIPMENT, '{"%s": 250, "default": 100}' % imager.code)
    other = _instrument(m6, "N7-BENCH-%d" % m6.n)
    m6.env[TOOL].with_user(m6.tech).create(
        {"case_id": case.id, "equipment_id": other.id, "hours": 1.0}
    )
    assert m6.env[TOOL].sudo().search([("equipment_id", "=", other.id)]).rate_per_hour == 100.0
    m6.image(case)
    case.action_recovered()
    seen = _costing(case, m6.manager)
    print("M06-N7 with rates", seen)
    labour = round(seen["cost_labour_hours"] * 400.0, 2)
    assert seen["cost_complete"] and not seen["cost_note"]
    assert seen["cost_labour"] == pytest.approx(labour, abs=0.01)
    assert seen["cost_equipment"] == 2.0 * 250.0 + 1.0 * 100.0
    assert seen["cost_equipment_hours"] == 3.0
    assert (seen["cost_donor"], seen["cost_consumables"], seen["cost_partner"]) == (
        1200.0,
        500.0,
        3000.0,
    )
    total = round(labour + 600.0 + 1200.0 + 500.0 + 3000.0, 2)
    assert seen["cost_total"] == pytest.approx(total, abs=0.01)
    # the billed fee is the case's billable lines before VAT: fee + donor fee
    assert seen["cost_billed_fee"] == 17000.0
    assert seen["cost_margin"] == pytest.approx(17000.0 - total, abs=0.01)
    assert seen["cost_margin_pct"] == pytest.approx((17000.0 - total) / 170.0, abs=0.01)


def test_n7_the_case_form_serves_the_costing_tab_to_lab_managers_only(m6, rates):
    from unittest import mock

    from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

    case = _in_recovery(m6)
    wanted = [{"name": "name"}, {"name": "cost_total"}, {"name": "cost_note"}]

    def form(user):
        env = m6.env(user=user.id)
        with mock.patch.object(api, "request", mock.Mock(env=env)):
            return api.P03GenericApiController().model_form(
                model=CASE, fields=wanted, record_id=case.id
            )

    staff = form(m6.tech)
    assert not staff.get("error"), staff
    assert {f["name"] for f in staff["fields"]} == {"name"}
    boss = form(m6.manager)
    assert not boss.get("error"), boss
    assert {"cost_total", "cost_note"} <= {f["name"] for f in boss["fields"]}
    assert LABOUR in (boss["record"]["cost_note"] or "")
