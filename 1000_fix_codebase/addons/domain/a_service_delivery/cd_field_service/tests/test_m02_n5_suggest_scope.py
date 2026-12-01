"""A02 independent audit M02-N5 (P2): the dispatch suggestion engine.

The audit found the engine ranked all 140 field users of the company for every
order (zone and branch ignored), counted every active job ever as load, and
scored everyone 0 because fix_test/fix_real hold no roster slot and no van.
Each test pins one of those: the scope, the Dhaka business-day load, the van
stock of the order's parts, and the scoring (with its reasons) when roster,
van and skill data are missing.

``odoo_env`` (addons/conftest.py): superuser environment, rolled back per test.
The orders here sit in an operating unit of their own, so the technicians
already in the database (tied to other branches and units) are out of scope
and each ranking holds only the people the test creates.
"""

from datetime import datetime, time, timedelta

import pytz
from odoo import Command

from .test_field_dispatch_ext import (
    _certify,
    _field_order,
    fx,  # noqa: F401 - the shared fixture
)

DHAKA = pytz.timezone("Asia/Dhaka")


def _order(fx, **vals):  # noqa: F811
    ou = fx.env["operating.unit"].create(
        {"name": "N5 OU", "code": "N5OU", "partner_id": fx.env.company.partner_id.id}
    )
    return _field_order(fx, operating_unit_id=ou.id, **vals)


def _tech(fx, name, **vals):  # noqa: F811
    """A technician (by default based at the order's branch) in the Field
    Service Technician group, so the engine knows him as a field technician
    (a work order would need a certification first)."""
    env = fx.env
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": name,
                "login": "%s@n5.test" % name.lower().replace(" ", "."),
                "group_ids": [
                    Command.link(env.ref("cd_field_service.group_fix_field_service_user").id)
                ],
            }
        )
    )
    vals.setdefault("branch_id", fx.branch.id)
    return env["hr.employee"].create({"name": name, "user_id": user.id, **vals})


def _dhaka_utc(day, hour):
    """Naive UTC of ``hour``:00 on the Dhaka date ``day``."""
    local = DHAKA.localize(datetime.combine(day, time(hour)))
    return local.astimezone(pytz.utc).replace(tzinfo=None)


def _row(ranked, emp):
    return next(r for r in ranked if r["employee_id"] == emp.id)


def test_n5_a_technician_of_another_zone_is_not_offered(fx):  # noqa: F811
    env = fx.env
    fo = _order(fx)
    far_zone = env["fix.zone"].create({"name": "N5 Far Zone", "code": "N5FZ"})
    far_branch = env["fix.branch"].create(
        {
            "name": "N5 Far Branch",
            "code": "N5FB",
            "entity_id": fx.branch.entity_id.id,
            "operating_unit_id": fo.operating_unit_id.id,
            "zone_id": far_zone.id,
        }
    )
    near = _tech(fx, "N5 Near Tech")
    # same operating unit as the order, but based in another zone
    far = _tech(
        fx, "N5 Far Tech", branch_id=far_branch.id, operating_unit_id=fo.operating_unit_id.id
    )
    ranked = fo.action_suggest_technicians(limit=50)
    ids = [r["employee_id"] for r in ranked]
    assert near.id in ids
    assert far.id not in ids
    why = {e: w for e, _n, w in ranked.excluded}[far.id]
    assert "outside" in why and "N5 Far Branch" in why


def test_n5_nobody_in_scope_gives_an_empty_explained_ranking(fx):  # noqa: F811
    fo = _order(fx)
    # no branch and no roster slot; his login's home unit is another one
    loose = _tech(fx, "N5 Loose Tech", branch_id=False)
    ranked = fo.action_suggest_technicians(limit=500)
    assert list(ranked) == []  # never the whole company
    assert ranked.notes and "No technician serves this order" in ranked.notes[0]
    why = {e: w for e, _n, w in ranked.excluded}[loose.id]
    assert "not this order's" in why and "N5 OU" in why


def test_n5_load_is_the_orders_dhaka_business_day(fx):  # noqa: F811
    env = fx.env
    tech = _tech(fx, "N5 Loaded Tech")
    _certify(env, tech)  # the dispatch gate (M22) needs it
    today = datetime.now(DHAKA).date()
    for day in (today, today + timedelta(days=1)):
        job = _field_order(fx, scheduled_start=_dhaka_utc(day, 10))
        job.action_request_dispatch()
        job.action_dispatch(technician_id=tech.id)
    fo = _order(fx, scheduled_start=_dhaka_utc(today, 15))
    row = _row(fo.action_suggest_technicians(limit=50), tech)
    # today's job counts; tomorrow's (active, but another day) does not
    assert row["open_jobs"] == 1
    assert "1 job(s) on %s" % today in row["reasons"]


def test_n5_van_stock_is_whether_the_van_holds_the_orders_parts(fx):  # noqa: F811
    env = fx.env
    fo = _order(fx)
    stocked = _tech(fx, "N5 Stocked Van Tech")
    empty = _tech(fx, "N5 Empty Van Tech")
    product = env["product.product"].create({"name": "N5 relay", "standard_price": 100.0})
    part = env["fix.spare.part"].create(
        {
            "name": "N5 relay",
            "part_number": "N5-RELAY",
            "unit_cost": 100.0,
            "product_id": product.id,
        }
    )
    vans = {}
    for tech in (stocked, empty):
        vans[tech] = env["fix.stock.location"].create(
            {
                "name": "N5 Van %s" % tech.name,
                "code": "N5V%s" % tech.id,
                "location_type": "van",
                "technician_id": tech.id,
            }
        )
    env["fix.stock.onhand"]._apply(part, vans[stocked], "van", 2.0, 100.0)
    env["fix.field.order.part"].create(
        {"field_order_id": fo.id, "product_id": product.id, "quantity": 1.0}
    )
    ranked = fo.action_suggest_technicians(limit=50)
    good, bad = _row(ranked, stocked), _row(ranked, empty)
    assert good["has_van_stock"] is True and bad["has_van_stock"] is False
    assert any(r.startswith("van holds all 1 part(s)") for r in good["reasons"])
    assert bad["factor_notes"]["van_stock"].startswith("van holds none")
    assert good["score"] > bad["score"]


def test_n5_missing_roster_van_and_skill_data_still_ranks_and_says_why(fx):  # noqa: F811
    fo = _order(fx)  # no site coordinates, no part, nobody rostered or certified
    at_branch = _tech(fx, "N5 Branch Tech")
    in_unit = _tech(fx, "N5 Unit Tech", branch_id=False, operating_unit_id=fo.operating_unit_id.id)
    ranked = fo.action_suggest_technicians(limit=50)
    a, b = _row(ranked, at_branch), _row(ranked, in_unit)
    # the factors that exist still separate them: the order's branch and zone
    assert a["score"] > b["score"]
    assert a["zone_match"] is True and b["zone_match"] is False
    notes = " ".join(ranked.notes)
    assert "Roster scored 0 for everyone" in notes
    assert "Van stock scored 0 for everyone" in notes
    assert "GPS proximity scored 0 for everyone" in notes
    assert {"roster", "zone", "van_stock", "gps"} <= set(b["factor_notes"])
    assert "operating unit" in b["factor_notes"]["zone"]
