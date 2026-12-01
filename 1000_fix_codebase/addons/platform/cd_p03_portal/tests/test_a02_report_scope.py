# ruff: noqa: F811 (the m04 / m5 fixtures are imported and named as test parameters)
# A02 independent audit (30 Nov 2026), X-N1 / X-N2: one scope for every A02
# report pack and KPI (controllers/a02/_scope.py).
#
# - Every pack of M01-M06 / M31 is declared a HISTORY pack (date_from /
#   date_to on a named business date) or a SNAPSHOT of now; a pack in
#   neither table fails.
# - Registry test: every history pack is run with a period and must hand THAT
#   period, on ITS declared business date, to the shared scope - a pack that
#   ignores date_from / date_to goes red.
# - Every pack reads the caller's companies through the shared scope.
# - Real rows on both sides of the Dhaka midnight (23:30 and 00:30 Asia/Dhaka)
#   and a row of another company, for every history pack: the scope the pack
#   itself asked for keeps exactly the row of the asked day and company.
#
# Every test runs against the ORM in a rolled-back transaction.
import datetime as dt
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

import pytest
from odoo import fields
from odoo.addons.cd_competency.tests.certify import licence_for_driving
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.addons.cd_msp_contract.tests.test_a02_p0_m05 import m5  # noqa: F401
from odoo.addons.cd_p03_portal.controllers import a02
from odoo.addons.cd_p03_portal.controllers.a02 import _scope

# a Monday; 00:00 Asia/Dhaka of it is 2003-02-16 18:00 UTC
DAY = "2003-02-17"
BEFORE_MIDNIGHT = dt.datetime(2003, 2, 16, 17, 30)  # Sunday 23:30 Dhaka
AFTER_MIDNIGHT = dt.datetime(2003, 2, 16, 18, 30)  # Monday 00:30 Dhaka

HISTORY = [(code, name) for code, mod in a02.MODULES.items() for name in mod.HISTORY_REPORTS]
WITH_RECORDS = [
    (code, name)
    for code, mod in a02.MODULES.items()
    for name in mod.REPORTS
    if name not in mod.NO_RECORD_REPORTS
]


@pytest.fixture
def env(odoo_env):
    return odoo_env


@contextmanager
def recording():
    """Record what the packs ask of the shared scope (period and company)."""
    calls = {"period": [], "company": []}
    real_period, real_company = _scope.period_domain, _scope.company_domain

    def period(Model, date_field, date_from=None, date_to=None):
        calls["period"].append((Model._name, date_field, date_from, date_to))
        return real_period(Model, date_field, date_from, date_to)

    def company(env, Model, company_field="company_id"):
        calls["company"].append((Model._name, tuple(env.companies.ids), company_field, env))
        return real_company(env, Model, company_field)

    with (
        mock.patch.object(_scope, "period_domain", period),
        mock.patch.object(_scope, "company_domain", company),
    ):
        yield calls


# ------------------------------------------------------------- the shared scope


def test_the_period_is_dhaka_days_on_a_datetime_field(env):
    Order = env["fix.service.order"]
    dom = _scope.period_domain(Order, "create_date", DAY, DAY)
    assert dom == [
        ("create_date", ">=", dt.datetime(2003, 2, 16, 18, 0)),
        ("create_date", "<", dt.datetime(2003, 2, 17, 18, 0)),
    ]


def test_the_period_is_the_day_itself_on_a_date_field(env):
    dom = _scope.period_domain(env["fix.cash.shift"], "shift_date", DAY, DAY)
    assert dom == [
        ("shift_date", ">=", dt.date(2003, 2, 17)),
        ("shift_date", "<=", dt.date(2003, 2, 17)),
    ]


def test_the_period_is_the_service_month_on_a_period_label(env):
    dom = _scope.period_domain(env["fix.msp.sla.credit"], "period_label", "2003-01-20", DAY)
    assert dom == [("period_label", ">=", "2003-01"), ("period_label", "<=", "2003-02")]


def test_the_company_scope_is_the_callers_companies(env):
    mine = env(context=dict(env.context, allowed_company_ids=[env.company.id]))
    assert _scope.company_domain(mine, env["fix.service.order"]) == [
        "|",
        ("company_id", "=", False),
        ("company_id", "in", [env.company.id]),
    ]


def test_the_dhaka_day_of_a_stamp(env):
    assert _scope.dhaka_day(BEFORE_MIDNIGHT) == dt.date(2003, 2, 16)
    assert _scope.dhaka_day(AFTER_MIDNIGHT) == dt.date(2003, 2, 17)


# ------------------------------------------------------------- the registry


@pytest.mark.parametrize("code", sorted(a02.MODULES))
def test_every_pack_is_declared_history_or_snapshot(env, code):
    mod = a02.MODULES[code]
    history, snapshot = set(mod.HISTORY_REPORTS), set(mod.SNAPSHOT_REPORTS)
    assert not history & snapshot, code
    assert set(mod.REPORTS) == history | snapshot, "%s packs in neither table: %s" % (
        code,
        set(mod.REPORTS) ^ (history | snapshot),
    )
    for name, (model, field) in mod.HISTORY_REPORTS.items():
        assert field in env[model]._fields, "%s.%s: %s.%s" % (code, name, model, field)
        assert env[model]._fields[field].type in ("date", "datetime", "char"), (code, name)


@pytest.mark.parametrize(("code", "name"), HISTORY)
def test_a_history_pack_honours_the_period_on_its_business_date(env, code, name):
    """Fails the moment a history pack ignores date_from / date_to: the pack
    must hand the screen's period, on its declared business date, to the
    shared scope - and must not read any other dated set on another period."""
    mod = a02.MODULES[code]
    model, field = mod.HISTORY_REPORTS[name]
    with recording() as calls, env.cr.savepoint():
        mod.REPORTS[name](env, date_from="2003-02-10", date_to=DAY)
    assert (model, field, "2003-02-10", DAY) in calls["period"], calls["period"]
    stray = [c for c in calls["period"] if (c[2] or c[3]) and (c[2], c[3]) != ("2003-02-10", DAY)]
    assert not stray, stray


@pytest.mark.parametrize(("code", "name"), WITH_RECORDS)
def test_every_pack_reads_the_callers_companies_only(env, code, name):
    mod = a02.MODULES[code]
    mine = env(context=dict(env.context, allowed_company_ids=[env.company.id]))
    with recording() as calls, env.cr.savepoint():
        mod.REPORTS[name](mine)
    assert calls["company"], "%s.%s reads no record through the shared scope" % (code, name)
    assert {c[1] for c in calls["company"]} == {(env.company.id,)}


# ------------------------------------------------------------- real rows, Dhaka midnight


@pytest.fixture
def other_company(env):
    return env["res.company"].create({"name": "A02 S5 scope other company"})


@pytest.fixture
def fx(m04, m5):
    """Shared records the row factories hang their rows on."""
    env = m04.env
    fx = SimpleNamespace(m=m04, m5=m5, env=env, seq=iter(range(1, 100000)))
    fx.zone = env["fix.zone"].create({"name": "S5 scope zone", "code": "S5SZ"})
    fx.emp = env["hr.employee"].create({"name": "S5 scope technician"})
    fx.workshop = env["fix.workshop"].search([], limit=1) or env["fix.workshop"].create(
        {"code": "S5WS", "name": "S5 workshop", "name_bn": "S5"}
    )
    fx.partner = env["fix.courier.partner"].create({"name": "S5 courier", "code": "S5CR"})
    # one open drawer per branch (not per operator): the factory opens several
    env["ir.config_parameter"].sudo().set_param("cd_front_desk.open_shift_scope", "branch")
    fx.sales_shift = m04.shift()
    return fx


def _n(fx):
    return next(fx.seq)


def _so(fx):
    m = fx.m
    device = fx.env["fix.device"].create(
        {
            "device_model_id": m.device.device_model_id.id,
            "owner_id": m.customer.id,
            "serial_number": "SN-S5SC-%d" % _n(fx),
        }
    )
    return fx.env["fix.service.order"].create(
        {
            "device_id": device.id,
            "customer_id": m.customer.id,
            "branch_id": m.branch.id,
            "fault_description": "S5 scope",
            "service_type": "walk_in",
        }
    )


def _fo(fx):
    return fx.env["fix.field.order"].create(
        {"order_id": _so(fx).id, "zone_id": fx.zone.id, "operating_unit_id": fx.m.ou.id}
    )


def _consignment(fx):
    return fx.env["fix.consignment"].create({"scheduled_date": fields.Datetime.now()})


def _case(fx):
    return fx.env["fix.data.recovery.case"].create({"customer_id": fx.m.customer.id})


def _job(fx):
    return fx.env["fix.workshop.job"].create(
        {"workshop_id": fx.workshop.id, "fault_description": "S5 scope bench"}
    )


def _first(env, model, field):
    return env[model]._fields[field].selection[0][0]


def _shift(fx):
    m = fx.m
    branch = fx.env["fix.branch"].create(
        {
            "name": "S5 scope branch %d" % _n(fx),
            "code": "S5B%d" % _n(fx),
            "entity_id": m.branch.entity_id.id,
            "operating_unit_id": m.ou.id,
        }
    )
    return m.shift(branch=branch)


def _msp_month(fx, model, i, **vals):
    """MSP service-month rows: the third row is on the second contract, so
    two rows may share a month."""
    return (
        fx.env[model]
        ._guarded()
        .create(
            {
                "msp_contract_id": (fx.m5.other if i == 2 else fx.m5.msp).id,
                "period_label": "2003-0%d" % (i + 1),
                **vals,
            }
        )
    )


def _sql(rec, **vals):
    """Place a row in a state its workflow reaches (setup only)."""
    rec.env.flush_all()
    cols = ", ".join('"%s" = %%s' % k for k in vals)
    rec.env.cr.execute(
        'UPDATE "%s" SET %s WHERE id = %%s' % (rec._table, cols), [*vals.values(), rec.id]
    )
    rec.invalidate_recordset()
    return rec


def _moving(fx):
    """A leg whose custody has started (a claim needs one, M03-N5)."""
    return _sql(_consignment(fx), state="in_transit")


def _evaluated_case(fx):
    """A case whose free evaluation found data (a quotation needs one)."""
    case = _case(fx)
    evaluation = fx.env["fix.data.evaluation"].create({"case_id": case.id})
    _sql(evaluation, evaluated_at=fields.Datetime.now(), verdict="recoverable")
    case.invalidate_recordset()
    return case


def _emp(fx):
    return fx.env["hr.employee"].create({"name": "S5 scope employee %d" % _n(fx)})


def _van_recon(fx):
    driver = _emp(fx)
    licence_for_driving(fx.env, driver)  # FR-HSE-019: a van's custodian drives
    van = fx.env["fix.stock.location"].create(
        {
            "name": "S5 van %d" % _n(fx),
            "code": "S5V%d" % _n(fx),
            "location_type": "van",
            "technician_id": driver.id,
        }
    )
    return fx.env["fix.stock.van.recon"].create({"location_id": van.id})


def _part_line(fx):
    product = fx.env["product.product"].create({"name": "S5 part %d" % _n(fx)})
    return fx.env["fix.workshop.part.line"].create(
        {"job_id": _job(fx).id, "product_id": product.id}
    )


# one real row of each model a history pack reads (i: 0, 1, 2)
FACTORIES = {
    "fix.event.outbox": lambda fx, i: fx.env["fix.event.outbox"].create(
        {
            "event_type": "service_order.s5_probe",
            "aggregate": "fix.service.order",
            "aggregate_id": _n(fx),
            "payload": "{}",
        }
    ),
    "fix.service.order": lambda fx, i: _so(fx),
    "fix.estimate": lambda fx, i: fx.env["fix.estimate"].create({"order_id": _so(fx).id}),
    "fix.work.order": lambda fx, i: fx.env["fix.work.order"].create({"order_id": _so(fx).id}),
    "fix.field.order": lambda fx, i: _fo(fx),
    "fix.field.decline.log": lambda fx, i: fx.env["fix.field.decline.log"].create(
        {
            "operating_unit_id": fx.m.ou.id,
            "field_order_id": _fo(fx).id,
            "technician_id": fx.emp.id,
            "reason": _first(fx.env, "fix.field.decline.log", "reason"),
        }
    ),
    "fix.stock.van.recon": lambda fx, i: _van_recon(fx),
    "fix.field.cash.recon": lambda fx, i: fx.env["fix.field.cash.recon"].create(
        {"employee_id": _emp(fx).id}
    ),
    "fix.hse.loneworker": lambda fx, i: fx.env["fix.hse.loneworker"].create(
        {
            "employee_id": _emp(fx).id,
            "expected_end": fields.Datetime.now() + dt.timedelta(hours=2),
        }
    ),
    "fix.offline.idempotency.ledger": lambda fx, i: fx.env["fix.offline.idempotency.ledger"].create(
        {"command_id": "s5-%d" % _n(fx), "model": "fix.field.order", "operation": "panic_sos"}
    ),
    "fix.consignment": lambda fx, i: _consignment(fx),
    "fix.courier.booking": lambda fx, i: fx.env["fix.courier.booking"].create(
        {"partner_id": fx.partner.id}
    ),
    "fix.cod.settlement": lambda fx, i: fx.env["fix.cod.settlement"].create(
        {"operating_unit_id": fx.m.ou.id, "rider_id": fx.emp.id}
    ),
    "fix.damage.claim": lambda fx, i: fx.env["fix.damage.claim"].create(
        {"consignment_id": _moving(fx).id, "description": "S5 scope claim"}
    ),
    "fix.cash.shift": lambda fx, i: _shift(fx),
    "fix.token.queue": lambda fx, i: fx.m.token(),
    "fix.counter.sale": lambda fx, i: fx.m.sale(fx.sales_shift),
    "fix.msp.service.report": lambda fx, i: _msp_month(fx, "fix.msp.service.report", i),
    "fix.msp.alert": lambda fx, i: fx.env["fix.msp.alert"].create(
        {"msp_contract_id": fx.m5.msp.id, "asset_id": fx.m5.asset.id, "message": "S5 scope"}
    ),
    "fix.msp.patch.update": lambda fx, i: fx.env["fix.msp.patch.update"].create(
        {"msp_contract_id": fx.m5.msp.id, "asset_id": fx.m5.asset.id, "title": "S5 KB"}
    ),
    "fix.msp.sla.credit": lambda fx, i: _msp_month(fx, "fix.msp.sla.credit", i, reason="S5"),
    "fix.msp.backup.job": lambda fx, i: fx.env["fix.msp.backup.job"].create(
        {"asset_id": fx.m5.asset.id, "plan_ref": "S5-PLAN-%d" % _n(fx)}
    ),
    "fix.data.recovery.case": lambda fx, i: _case(fx),
    "fix.data.quote": lambda fx, i: fx.env["fix.data.quote"].create(
        {"case_id": _evaluated_case(fx).id}
    ),
    "fix.data.wipe.certificate": lambda fx, i: fx.env["fix.data.wipe.certificate"].create(
        {"method": _first(fx.env, "fix.data.wipe.certificate", "method")}
    ),
    "fix.workshop.job": lambda fx, i: _job(fx),
    "fix.workshop.rework": lambda fx, i: fx.env["fix.workshop.rework"]
    .sudo()
    .create({"job_id": _job(fx).id}),
    "fix.workshop.part.line": lambda fx, i: _part_line(fx),
}


def _planted_values(field):
    """(before, after) values of ``field`` straddling the asked day's start."""
    if field.type == "datetime":
        return BEFORE_MIDNIGHT, AFTER_MIDNIGHT
    if field.type == "date":
        return dt.date(2003, 2, 16), dt.date(2003, 2, 17)
    return "2003-01", "2003-02"  # an MSP service month


def _plant(fx, model, field_name, other_company):
    """Three real rows of ``model``: A dated just before the asked day starts
    in Dhaka, B just after, C just after but in another company."""
    env = fx.env
    Model = env[model].sudo()
    rows = Model.browse()
    for i in range(3):
        rows |= FACTORIES[model](fx, i)
    field = Model._fields[field_name]
    before, after = _planted_values(field)
    env.flush_all()
    for rec, value, company in (
        (rows[0], before, env.company.id),
        (rows[1], after, env.company.id),
        (rows[2], after, other_company.id),
    ):
        sets = {field_name: value}
        if "company_id" in Model._fields and Model._fields["company_id"].store:
            sets["company_id"] = company
        cols = ", ".join('"%s" = %%s' % k for k in sets)
        env.cr.execute(
            'UPDATE "%s" SET %s WHERE id = %%s' % (Model._table, cols), [*sets.values(), rec.id]
        )
    env.invalidate_all()
    return rows


def test_every_history_model_has_a_row_factory(env):
    models = {m for mod in a02.MODULES.values() for m, _f in mod.HISTORY_REPORTS.values()}
    assert models <= set(FACTORIES), models - set(FACTORIES)


@pytest.mark.parametrize(("code", "name"), HISTORY)
def test_a_history_pack_keeps_the_asked_dhaka_day_and_company(fx, other_company, code, name):
    """Real rows at 23:30 and 00:30 Dhaka and a row of another company: the
    scope the pack itself asked for (its env's companies, its period on its
    business date) keeps exactly the 00:30 row of the caller's company."""
    env = fx.env
    mod = a02.MODULES[code]
    model, field = mod.HISTORY_REPORTS[name]
    rows = _plant(fx, model, field, other_company)
    mine = env(context=dict(env.context, allowed_company_ids=[env.company.id]))
    with recording() as calls, env.cr.savepoint():
        mod.REPORTS[name](mine, date_from=DAY, date_to=DAY)
    assert (model, field, DAY, DAY) in calls["period"], calls["period"]
    company = [c for c in calls["company"] if c[0] == model]
    assert company, "%s.%s: no company scope on %s" % (code, name, model)
    assert company[-1][1] == (env.company.id,)
    Model = env[model].sudo()
    domain = _scope.company_domain(company[-1][3], Model, company[-1][2])
    domain += _scope.period_domain(Model, field, DAY, DAY)
    kept = Model.search([*domain, ("id", "in", rows.ids)])
    assert kept == rows[1], (code, name, kept, rows)
