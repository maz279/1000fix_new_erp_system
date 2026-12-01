# ruff: noqa: F811 (the m04 / m5 fixtures are imported and named as test parameters)
# A02 independent audit (30 Nov 2026), stream S5: the A02 report packs and
# KPIs on real rows.
#
#   X-N1    M01 channel intake: Dhaka day bounds AND Dhaka day buckets
#   M01-N10 Service order cost & margin, Fault pattern (computed from data)
#   M01-N11 no population caps; the estimate funnel per order; rework attribution
#   M02-N9  utilisation = on-site / working time (KPI-012); declines from the log
#   M04-N16 takings today: confirmed today, never rider / courier COD
#   M05-N4  M05 / M06 packs, downloads and emails are role-gated
#   M05-N5  SLA by client honours the service months
#   M31-N5  workshop KPIs: a window, bench days from the bench, a rework RATE
#
# Every test runs against the ORM in a rolled-back transaction; stamps the
# workflow sets itself are planted with SQL on real rows.
import datetime as dt
from unittest import mock

import pytest
from odoo import fields
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_msp_contract.tests.test_a02_p0_m05 import m5  # noqa: F401
from odoo.addons.cd_p03_portal.controllers import report_delivery as rd
from odoo.addons.cd_p03_portal.controllers.a02 import m01, m02, m05, m06, m31
from odoo.addons.cd_p03_portal.controllers.a02 import m04 as m04ctl
from odoo.exceptions import AccessError
from odoo.http import Response

DAY = "2003-02-17"  # a Monday
BEFORE_MIDNIGHT = dt.datetime(2003, 2, 16, 17, 30)  # Sunday 23:30 Dhaka
AFTER_MIDNIGHT = dt.datetime(2003, 2, 16, 18, 30)  # Monday 00:30 Dhaka


def _plant(rec, **vals):
    """Set stamps the workflow owns, on the real row (setup only)."""
    rec.env.flush_all()
    cols = ", ".join('"%s" = %%s' % k for k in vals)
    rec.env.cr.execute(
        'UPDATE "%s" SET %s WHERE id = %%s' % (rec._table, cols), [*vals.values(), rec.id]
    )
    rec.invalidate_recordset()
    return rec


@pytest.fixture
def s5(m04):
    m = m04
    m.seq = iter(range(1, 10000))
    m.other_company = m.env["res.company"].create({"name": "A02 S5 Other Company"})
    m.mine = m.env(context=dict(m.env.context, allowed_company_ids=[m.env.company.id]))
    return m


def _order(m, state="intake", **stamps):
    device = m.env["fix.device"].create(
        {
            "device_model_id": m.device.device_model_id.id,
            "owner_id": m.customer.id,
            "serial_number": "SN-S5-%s-%d" % (m.device.id, next(m.seq)),
        }
    )
    order = m.env["fix.service.order"].create(
        {
            "device_id": device.id,
            "customer_id": m.customer.id,
            "branch_id": m.branch.id,
            "fault_description": "S5 order",
            "service_type": "walk_in",
        }
    )
    return _plant(order, state=state, **stamps)


# ============================================================ X-N1 channel intake


def test_x_n1_channel_intake_counts_an_order_on_its_dhaka_day_only(s5):
    """An order taken at 00:30 Dhaka is Monday's, once; 23:30 Sunday is
    Sunday's; another company's order is nobody's here. The pack ended the
    period at date_to + ' 23:59:59' UTC and bucketed UTC days."""
    m = s5
    _order(m, create_date=BEFORE_MIDNIGHT)
    _order(m, create_date=AFTER_MIDNIGHT)
    foreign = _order(m, create_date=AFTER_MIDNIGHT)
    _plant(foreign, company_id=m.other_company.id)
    walk_in = dict(m.env["fix.service.order"]._fields["service_type"].selection)["walk_in"]

    def rows(day):
        out = m01.REPORTS["channel_intake"](m.mine, date_from=day, date_to=day)["rows"]
        return [r for r in out if r["service_type"] == walk_in]

    assert rows(DAY) == [{"day": DAY, "service_type": walk_in, "orders": 1}]
    assert rows("2003-02-16") == [{"day": "2003-02-16", "service_type": walk_in, "orders": 1}]


# ============================================================ M01-N11


def test_m01_n11_no_pack_reads_a_capped_population(s5):
    """Every A02 pack reads its whole population: no search of more than one
    row is capped (SLA and TAT read 1,000 orders, uncollected 300, M02-M31
    300 / 500 at most)."""
    from odoo import models
    from odoo.addons.cd_p03_portal.controllers import a02

    business = {model for mod in a02.MODULES.values() for model, _f in mod.HISTORY_REPORTS.values()}
    business |= {"fix.service.order", "fix.field.order", "fix.consignment", "fix.workshop.job"}
    capped = []
    real_search = models.BaseModel.search

    def search(self, domain, offset=0, limit=None, order=None, **kw):
        if limit and limit > 1 and self._name in business:
            capped.append((self._name, limit))
        return real_search(self, domain, offset=offset, limit=limit, order=order, **kw)

    with mock.patch.object(models.BaseModel, "search", search):
        for code, mod in a02.MODULES.items():
            for name, fn in mod.REPORTS.items():
                with s5.env.cr.savepoint():
                    fn(s5.env)
                assert not capped, (code, name, capped)


def test_m01_n11_the_estimate_funnel_counts_orders_not_versions(s5):
    m = s5
    Estimate = m.env["fix.estimate"]
    revised = _order(m)
    lost = _order(m)
    for order, states in ((revised, ("superseded", "approved")), (lost, ("rejected",))):
        for version, state in enumerate(states, start=1):
            est = Estimate.create({"order_id": order.id})
            _plant(est, state=state, version=version, create_date=AFTER_MIDNIGHT)
    rows = {
        r["stage"]: r["value"]
        for r in m01.REPORTS["estimate_funnel"](m.mine, date_from=DAY, date_to=DAY)["rows"]
    }
    assert rows["Estimate sent to customer"] == 2  # two orders, three versions
    assert (rows["Approved"], rows["Rejected"]) == (1, 1)
    assert rows["Conversion % (approved / decided)"] == 50.0


def test_m01_n11_rework_is_attributed_to_the_original_repair(s5):
    m = s5
    tech = m.env["hr.employee"].create({"name": "S5 original technician"})
    original = _order(m, state="closed", technician_id=tech.id)
    _order(m, is_rework=True, rework_of_id=original.id, create_date=AFTER_MIDNIGHT)
    _order(m, is_rework=True, rework_of_id=original.id, create_date=BEFORE_MIDNIGHT)
    out = m01.REPORTS["rework_analysis"](m.mine, date_from=DAY, date_to=DAY)
    dims = {r["dimension"]: r["orders"] for r in out["rows"]}
    assert dims["original technician: S5 original technician"] == 1
    assert dims["original branch: %s" % m.branch.name] == 1
    assert out["totals"]["orders"] == 1


# ============================================================ M01-N10


def _cost_viewer(m):
    return (
        m.env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "S5 cost viewer",
                "login": "s5.costviewer.%d@a02.test" % next(m.seq),
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            m.env.ref("base.group_user").id,
                            m.env.ref(m01.COST_VIEWER_GROUP).id,
                        ],
                    )
                ],
            }
        )
    )


def test_m01_n10_cost_and_margin_per_delivered_order(s5):
    m = s5
    m.env["ir.config_parameter"].sudo().set_param("cd_service_order.m15_issue_required", "False")
    order = _order(m, state="delivered", delivered_at=AFTER_MIDNIGHT)
    _order(m, state="delivered", delivered_at=BEFORE_MIDNIGHT)  # Sunday's
    wo = m.env["fix.work.order"].create({"order_id": order.id})
    part = m.env["product.product"].create({"name": "S5 battery", "type": "consu"})
    m.env["fix.work.order.part"].create(
        {"work_order_id": wo.id, "product_id": part.id, "quantity": 2, "unit_cost": 150.0}
    )
    invoice = m.env["fix.ar.invoice"].create(
        {
            "customer_id": m.customer.id,
            "operating_unit_id": m.ou.id,
            "branch_id": m.branch.id,
            "source_model": "fix.service.order",
            "source_id": order.id,
        }
    )
    _plant(invoice, state="issued", taxable_amount=1000.0, vat_amount=150.0, total_payable=1150.0)
    out = m01.REPORTS["cost_margin"](m.mine, date_from=DAY, date_to=DAY)
    (row,) = out["rows"]
    assert row["order"] == order.name
    assert (row["revenue"], row["parts_cost"], row["labour_cost"]) == (1000.0, 300.0, 0.0)
    assert (row["margin"], row["margin_pct"]) == (700.0, 70.0)
    assert out["totals"]["margin"] == 700.0
    # costs are for the stock cost viewers (fix.stock.consumption.total_cost)
    with pytest.raises(AccessError):
        m01.REPORTS["cost_margin"](m.env(user=m.plain.id))
    viewer = _cost_viewer(m)
    assert m01.REPORTS["cost_margin"](m.env(user=viewer.id), date_from=DAY, date_to=DAY)["rows"]


def test_m01_n10_fault_pattern_by_brand_model_and_code(s5):
    m = s5
    Fault = m.env["fix.service.order.fault"]
    first = _order(m, create_date=AFTER_MIDNIGHT)
    second = _order(m, create_date=AFTER_MIDNIGHT, is_rework=True)
    _order(m, create_date=BEFORE_MIDNIGHT)
    for order, code in ((first, "S5-LCD"), (second, "S5-LCD"), (second, "S5-BAT")):
        Fault.create({"order_id": order.id, "fault_code": code, "description": code})
    out = m01.REPORTS["fault_pattern"](m.mine, date_from=DAY, date_to=DAY)
    rows = {r["fault"]: r for r in out["rows"]}
    brand = m.device.device_model_id.brand_id.name
    assert (rows["S5-LCD"]["orders"], rows["S5-LCD"]["reworks"]) == (2, 1)
    assert rows["S5-LCD"]["brand"] == brand and rows["S5-LCD"]["share_pct"] == 100.0
    assert (rows["S5-BAT"]["orders"], rows["S5-BAT"]["share_pct"]) == (1, 50.0)
    assert out["totals"]["orders"] == 2


# ============================================================ M04-N16


def test_m04_n16_takings_are_sales_confirmed_today_and_never_cod(s5):
    m = s5
    before = m04ctl.kpis(m.env)["takings_today_bdt"]
    shift = m.shift()
    drafted_yesterday = m.sale(shift, price=1000.0)
    _plant(drafted_yesterday, sale_date=fields.Datetime.now() - dt.timedelta(days=1))
    drafted_yesterday.action_confirm()  # confirmed today: today's money
    confirmed_yesterday = m.sale(shift, price=1000.0)
    confirmed_yesterday.action_confirm()
    _plant(confirmed_yesterday, confirmed_at=fields.Datetime.now() - dt.timedelta(days=2))
    order = _order(m)
    Receipt = m.env["fix.ar.receipt"]
    for method in ("cod", "bkash"):
        receipt = Receipt.create(
            {
                "customer_id": m.customer.id,
                "operating_unit_id": m.ou.id,
                "branch_id": m.branch.id,
                "amount": 500.0,
                "method": method,
                "reference": "S5-%s" % method.upper(),
                "source_order_id": order.id,
            }
        )
        _plant(receipt, state="confirmed", receipt_date=m04ctl._today(m.env))
    after = m04ctl.kpis(m.env)["takings_today_bdt"]
    # one sale (1,000) + the wallet receipt (500); the COD receipt and the
    # sale confirmed two days ago are not today's takings
    assert round(after - before, 2) == 1500.0


# ============================================================ M05-N4 / M05-N5


class FakeRequest:
    def __init__(self, env):
        self.env = env

    def make_response(self, data, headers=None, status=200):
        # a real Response: the http route wrapper accepts nothing else
        return Response(
            data,
            status=status,
            headers=list((headers or {}).items()) if isinstance(headers, dict) else headers,
        )


def _api(env):
    from odoo.addons.cd_p03_portal.controllers import p03_generic_api

    return p03_generic_api, mock.patch.object(p03_generic_api, "request", FakeRequest(env))


def test_m05_n4_every_m05_pack_refuses_a_plain_internal_user(m5):
    plain = m5.env(user=m5.plain.id)
    for name in m05.REPORTS:
        with pytest.raises(AccessError):
            rd.run_pack(plain, "M05", name, {})
    engineer = m5.env(user=m5.eng.id)
    rows = rd.run_pack(engineer, "M05", "msp_billing_reconciliation", {})["rows"]
    assert any(r["contract"] == m5.msp.name for r in rows)
    assert rd.run_pack(m5.env(user=m5.cfo.id), "M05", "sla_credit_register", {})


def test_m05_n4_the_download_and_the_email_are_refused_too(m5):
    for module, report in (("M05", "msp_billing_reconciliation"), ("M06", "case_cycle_time")):
        api, patch = _api(m5.env(user=m5.plain.id))
        with patch:
            ctl = api.P03GenericApiController()
            res = ctl.model_report_export(module=module, report=report, format="csv")
            assert res.status_code == 403, (module, res.status_code)
            assert "reports" in res.get_data(as_text=True)
            mail = ctl.model_report_email(
                module=module, report=report, to="someone@example.com", format="pdf"
            )
            assert "error" in mail and "reports" in mail["error"], mail
    # an MSP engineer downloads the M05 pack
    api, patch = _api(m5.env(user=m5.eng.id))
    with patch:
        res = api.P03GenericApiController().model_report_export(
            module="M05", report="msp_billing_reconciliation", format="csv"
        )
    assert res.status_code == 200 and m5.msp.name.encode() in res.get_data()


def test_m05_n4_the_route_gate_refuses_before_anything_is_built(m5):
    """The download / email gate asks the module (pack_refusal) before the
    pack is built: defence in depth over the pack's own role check."""
    api, patch = _api(m5.env(user=m5.plain.id))
    assert api._pack_role_refusal(m5.env(user=m5.plain.id), "M05")
    assert api._pack_role_refusal(m5.env(user=m5.plain.id), "M06")
    assert api._pack_role_refusal(m5.env(user=m5.eng.id), "M05") is None
    assert api._pack_role_refusal(m5.env(user=m5.plain.id), "M01") is None
    with patch, mock.patch.object(rd, "build", side_effect=AssertionError("built")):
        ctl = api.P03GenericApiController()
        res = ctl.model_report_export(module="M05", report="sla_credit_register", format="xlsx")
        assert res.status_code == 403
        mail = ctl.model_report_email(
            module="M06", report="destruction_purge_audit", to="a@example.com", format="xlsx"
        )
        assert "error" in mail


def test_m05_n5_sla_by_client_reads_the_service_months_of_the_period(m5):
    Report = m5.env["fix.msp.service.report"]._guarded()
    Report.create({"msp_contract_id": m5.msp.id, "period_label": "2003-01", "sla_attainment": 0.5})
    Report.create({"msp_contract_id": m5.msp.id, "period_label": "2003-02", "sla_attainment": 0.9})
    foreign = Report.create(
        {"msp_contract_id": m5.msp.id, "period_label": "2003-02", "sla_attainment": 0.1}
    )
    other = m5.env["res.company"].create({"name": "A02 S5 M05 other company"})
    _plant(foreign, company_id=other.id)
    mine = m5.env(context=dict(m5.env.context, allowed_company_ids=[m5.env.company.id]))
    rows = m05.REPORTS["sla_by_client"](mine, date_from="2003-02-01", date_to="2003-02-28")["rows"]
    row = next(r for r in rows if r["contract"] == m5.msp.name)
    assert (row["periods"], row["avg_attainment_pct"]) == (1, 90.0)


def test_m06_packs_refuse_a_plain_internal_user(m5):
    plain = m5.env(user=m5.plain.id)
    for name in m06.REPORTS:
        with pytest.raises(AccessError):
            rd.run_pack(plain, "M06", name, {})


# ============================================================ M02-N9


def _field_order(m, tech, **stamps):
    order = m.env["fix.service.order"].create(
        {
            "device_id": m.device.id,
            "customer_id": m.customer.id,
            "branch_id": m.branch.id,
            "fault_description": "S5 onsite",
            "service_type": "onsite",
        }
    )
    zone = m.env["fix.zone"].search([], limit=1) or m.env["fix.zone"].create(
        {"name": "S5 zone", "code": "S5Z"}
    )
    rec = m.env["fix.field.order"].create(
        {"order_id": order.id, "zone_id": zone.id, "operating_unit_id": m.ou.id}
    )
    return _plant(rec, technician_id=tech.id, **stamps)


def test_m02_n9_utilisation_is_on_site_time_over_working_time(s5):
    m = s5
    tech = m.env["hr.employee"].create({"name": "S5 field technician"})
    assert tech.resource_calendar_id, "the company's working calendar"
    # Monday 00:30 Dhaka: 4 h on site, 1 h travel
    _field_order(
        m,
        tech,
        state="completed",
        completed_at=AFTER_MIDNIGHT + dt.timedelta(hours=6),
        started_work_at=AFTER_MIDNIGHT + dt.timedelta(hours=2),
        actual_travel_minutes=60.0,
    )
    # Sunday 23:30 Dhaka: outside the period
    _field_order(
        m,
        tech,
        state="completed",
        completed_at=BEFORE_MIDNIGHT,
        started_work_at=BEFORE_MIDNIGHT - dt.timedelta(hours=3),
        actual_travel_minutes=30.0,
    )
    out = m02.REPORTS["technician_utilization"](m.mine, date_from=DAY, date_to=DAY)
    row = next(r for r in out["rows"] if r["technician"] == tech.name)
    available = m02._available_minutes(tech, DAY, DAY)
    assert available and row["available_min"] == round(available)
    assert (row["completed"], row["onsite_min"], row["travel_min"]) == (1, 240, 60)
    assert row["utilization_pct"] == round(100.0 * 240 / available, 1)
    # not the old on-site / (on-site + travel) = 80 %
    assert row["utilization_pct"] != 80.0


def test_m02_n9_declines_are_counted_from_the_log(s5):
    m = s5
    tech = m.env["hr.employee"].create({"name": "S5 decliner"})
    fo = _field_order(m, tech, scheduled_start=AFTER_MIDNIGHT)
    Log = m.env["fix.field.decline.log"]
    reason = Log._fields["reason"].selection[0][0]
    for _i in range(3):
        log = Log.create({"field_order_id": fo.id, "technician_id": tech.id, "reason": reason})
        _plant(log, decline_date=AFTER_MIDNIGHT)
    rows = m02.REPORTS["dispatch_performance"](m.mine, date_from=DAY, date_to=DAY)["rows"]
    row = next(r for r in rows if r["zone"] == fo.zone_id.name)
    assert row["declines"] == 3 and row["jobs"] >= 1


# ============================================================ M31-N5


def test_m31_n5_bench_days_exclude_the_queue_and_rework_is_a_rate(s5):
    m = s5
    Job = m.env["fix.workshop.job"]
    order = _order(m)
    now = fields.Datetime.now()
    # only this job in the 30-day window (the database may hold others)
    old = dt.datetime(2000, 1, 1)
    m.env.flush_all()
    m.env.cr.execute(
        "UPDATE fix_workshop_job SET completed_at = %s, qc_inspected_at = NULL", (old,)
    )
    m.env.cr.execute("UPDATE fix_workshop_rework SET raised_at = %s", (old,))
    m.env.invalidate_all()
    job = Job.create(
        {
            "order_id": order.id,
            "workshop_id": m.env["fix.workshop"].search([], limit=1).id,
            "fault_description": "S5 bench",
        }
    )
    # 10 days in the queue, 2 days on the bench
    _plant(
        job,
        state="delivered",
        create_date=now - dt.timedelta(days=12),
        repair_started_at=now - dt.timedelta(days=2),
        completed_at=now,
        qc_passed=True,
        qc_inspected_at=now,
    )
    rework = m.env["fix.workshop.rework"].sudo().create({"job_id": job.id})
    _plant(rework, failed_at_state="qc", raised_at=now)
    k = m31.kpis(m.env)
    assert k["avg_bench_days"] == 2.0  # it read 12.0: creation (queue) to completion
    assert k["internal_rework"] == 50.0  # 1 QC failure / (1 failure + 1 pass); it was a count
    # last month's job is outside the window
    _plant(job, completed_at=now - dt.timedelta(days=45), qc_inspected_at=None)
    _plant(rework, raised_at=now - dt.timedelta(days=45))
    k = m31.kpis(m.env)
    assert (k["avg_bench_days"], k["internal_rework"]) == (None, None)


# ============================================================ M03-N8


def test_m03_n8_cod_report_and_kpi_carry_the_couriers_and_what_is_outstanding(s5):
    from odoo.addons.cd_p03_portal.controllers.a02 import m03

    m = s5
    env = m.env
    today = m04ctl._today(env)
    before = m03.kpis(env)["cod_today"] or 0.0
    courier = env["fix.courier.partner"].create({"name": "S5 Pathao", "code": "S5PT"})
    remittance = env["fix.courier.remittance"].create(
        {"operating_unit_id": m.ou.id, "courier_id": courier.id, "batch_ref": "S5-PAYOUT-1"}
    )
    _plant(
        remittance,
        state="settled",
        remittance_date=today,
        gross_amount=2300.0,
        total_charges=100.0,
        net_amount=2200.0,
        difference=0.0,
    )
    old = env["fix.courier.remittance"].create(
        {"operating_unit_id": m.ou.id, "courier_id": courier.id, "batch_ref": "S5-PAYOUT-0"}
    )
    _plant(old, state="settled", remittance_date="2003-02-16", gross_amount=999.0)
    # a COD leg the rider delivered and never handed in
    rider = env["hr.employee"].create({"name": "S5 rider"})
    leg = env["fix.consignment"].create({"scheduled_date": fields.Datetime.now()})
    _plant(
        leg,
        state="delivered",
        rider_id=rider.id,
        cod_amount=1150.0,
        delivered_at=AFTER_MIDNIGHT,
        service_order_id=_order(m).id,
    )
    # the courier's COD is in today's figure (it held riders' cash only)
    assert round((m03.kpis(env)["cod_today"] or 0.0) - before, 2) == 2300.0
    out = m03.REPORTS["cod_settlement"](m.mine, date_from=str(today), date_to=str(today))
    courier_rows = [r for r in out["rows"] if r["kind"] == "Courier remittance"]
    assert [(r["holder"], r["expected"], r["remitted"], r["charges"]) for r in courier_rows] == [
        ("S5 Pathao", 2300.0, 2200.0, 100.0)
    ]
    outstanding = [r for r in out["rows"] if r["kind"] == "Outstanding COD (Rider)"]
    row = next(r for r in outstanding if r["holder"] == "S5 rider")
    assert (row["orders"], row["expected"]) == (1, 1150.0)


def _moving_leg(m):
    """A leg whose custody has started (a claim needs one, M03-N5)."""
    return _plant(
        m.env["fix.consignment"].create({"scheduled_date": fields.Datetime.now()}),
        state="in_transit",
    )


def test_m03_n8_damage_claims_honour_the_period(s5):
    from odoo.addons.cd_p03_portal.controllers.a02 import m03

    m = s5
    Claim = m.env["fix.damage.claim"]
    inside = Claim.create(
        {
            "consignment_id": _moving_leg(m).id,
            "description": "S5 dented",
        }
    )
    _plant(inside, claimed_on="2003-02-17")
    outside = Claim.create(
        {
            "consignment_id": _moving_leg(m).id,
            "description": "S5 scratched",
        }
    )
    _plant(outside, claimed_on="2003-02-16")
    refs = [
        r["ref"] for r in m03.REPORTS["damage_claims"](m.mine, date_from=DAY, date_to=DAY)["rows"]
    ]
    assert inside.name in refs and outside.name not in refs
