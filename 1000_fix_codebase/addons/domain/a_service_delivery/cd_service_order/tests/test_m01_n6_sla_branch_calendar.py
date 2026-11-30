"""A02 independent audit M01-N6 (P2, the code part): the SLA clock ran 24/7.

The default SLA policy has no calendar, and _effective_calendar knew only the
item and the policy, so every service order's clock counted nights, Fridays and
holidays. The clock now falls back to the working calendar of the order's
branch before treating time as 24/7; the policy (and item) calendar still wins.
Creating the Dhaka calendar and its holidays is the owner's data: these tests
create their own.

``odoo_env``: superuser environment on fix_test, rolled back after every test.
"""

from datetime import datetime
from types import SimpleNamespace

import pytest
from odoo import Command

KPI = "n6_resolution"  # a KPI of its own: no clock the order may start itself
# Sunday 22 Nov 2026, 11:00 UTC = 17:00 in Dhaka, one hour before closing
START = datetime(2026, 11, 22, 11, 0)


def _calendar(env, name, hours=(9.0, 18.0), days=("sat", "sun", "mon", "tue", "wed", "thu")):
    return env["fix.working.calendar"].create(
        {
            "name": name,
            "line_ids": [
                Command.create({"weekday": d, "hour_from": hours[0], "hour_to": hours[1]})
                for d in days
            ],
        }
    )


@pytest.fixture
def n6(odoo_env):
    env = odoo_env
    ou = env["operating.unit"].search([], limit=1)
    entity = env["fix.entity"].create(
        {"code": "M01N6", "legal_name": "M01 N6 Entity", "company_id": env.company.id}
    )
    branch = env["fix.branch"].create(
        {
            "name": "M01 N6 Branch",
            "code": "M01N6",
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    brand = env["fix.brand"].create({"name": "M01N6Brand", "code": "M01N6B"})
    model = env["fix.device.model"].create({"name": "N6 Phone", "brand_id": brand.id})
    customer = env["res.partner"].create({"name": "M01 N6 Customer", "phone": "01711999606"})
    device = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": customer.id, "serial_number": "SN-M01N6-1"}
    )
    policy = env["fix.sla.policy"].create(
        {
            "code": "M01N6",
            "name": "N6 policy without a calendar",
            "service_type": "walk_in",
            "priority": "normal",
            "response_hours": 1,
            "resolution_hours": 2,
        }
    )
    order = env["fix.service.order"].create(
        {
            "device_id": device.id,
            "customer_id": customer.id,
            "branch_id": branch.id,
            "fault_description": "N6 no power",
        }
    )
    return SimpleNamespace(env=env, branch=branch, policy=policy, order=order)


def _start(n6):
    return n6.env["fix.sla.kpi.instance"].start_for(n6.order, n6.policy, KPI, started_at=START)


def test_n6_a_policy_without_calendar_runs_on_the_branch_calendar(n6):
    cal = _calendar(n6.env, "N6 Dhaka 9-18, Friday closed")
    n6.branch.calendar_id = cal
    assert not n6.policy.calendar_id
    inst = _start(n6)
    assert inst.calendar_id == cal
    # 17:00 Dhaka + 2 business hours: 1 h today, 1 h from 09:00 Monday = 04:00 UTC
    assert inst.target_at == datetime(2026, 11, 23, 4, 0)


def test_n6_the_policy_calendar_still_comes_first(n6):
    n6.branch.calendar_id = _calendar(n6.env, "N6 branch 9-18")
    round_the_clock = _calendar(
        n6.env,
        "N6 policy 0-24",
        hours=(0.0, 24.0),
        days=("mon", "tue", "wed", "thu", "fri", "sat", "sun"),
    )
    n6.policy.calendar_id = round_the_clock
    inst = _start(n6)
    assert inst.calendar_id == round_the_clock
    assert inst.target_at == datetime(2026, 11, 22, 13, 0)


def test_n6_a_branch_calendar_with_no_working_hours_is_not_used(n6):
    """A calendar with no working line has no working time at all: used, it
    would refuse to start every clock. Its template's hours are used instead;
    with neither, the clock stays 24/7 (as before)."""
    empty = n6.env["fix.working.calendar"].create({"name": "N6 empty branch calendar"})
    n6.branch.calendar_id = empty
    inst = _start(n6)
    assert not inst.calendar_id and inst.target_at == datetime(2026, 11, 22, 13, 0)
    inst.sudo()._guarded().write({"state": "cancelled"})
    template = _calendar(n6.env, "N6 national template")
    empty.template_id = template
    inst = _start(n6)
    assert inst.calendar_id == template
    assert inst.target_at == datetime(2026, 11, 23, 4, 0)
