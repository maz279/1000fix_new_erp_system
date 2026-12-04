"""ERP readiness round 6 (SVC4 NEW-2): the part hold placed at estimate
approval was never adopted by the bench.

M01 holds the approved estimate's parts in M15 under the ORDER's name
(`_fix_reserve_estimate_parts`); the workshop part line looked only for
holds under the JOB's name. With the last unit held for the order the bench
could not reserve it ("Only 0.0 ... available"); with stock to spare a
second unit was held and the first stayed active after the order closed.

Now the bench line adopts the order's hold of the same part (it moves to
the job and the line) and a closed order gives back whatever is still held
under its name. Uses the A02 M31 fixture as the technician; `odoo_env`
rolls back.
"""

from . import test_a02_p0_m31 as a02
from .test_a06_m15_workshop_issue import _bucket_qty, _job_in_repair, _m15

m31 = a02.m31
_line = a02._line


def _order_hold(m, job, qty):
    """The approved estimate's parts held for the order, by M01's own code."""
    so = job.order_id
    est = m.env["fix.estimate"].create(
        {
            "order_id": so.id,
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "line_type": "part",
                        "product_id": m.product.id,
                        "description": "Board",
                        "quantity": qty,
                        "unit_price": 400.0,
                    },
                )
            ],
        }
    )
    so._fix_reserve_estimate_parts(est)
    held = m.env["fix.stock.reservation"].search(
        [("service_order_ref", "=", so.name), ("state", "=", "active")]
    )
    assert len(held) == 1 and held.qty == qty
    return held


def _active(m, ref):
    return m.env["fix.stock.reservation"].search(
        [("service_order_ref", "=", ref), ("state", "=", "active")]
    )


def test_the_bench_adopts_the_orders_hold_of_the_last_unit(m31):
    part, store = _m15(m31, qty=1.0)
    job = _job_in_repair(m31)
    hold = _order_hold(m31, job, 1.0)
    line = _line(m31, job, qty=1.0, cost=400.0)
    line.action_reserve()  # used to refuse: the only unit was held for the order
    assert line.m15_reservation_id == hold
    assert hold.service_order_ref == job.name and hold.state == "active"
    line.action_consume_part()
    assert line.m15_consumption_id.reservation_id == hold and hold.state == "consumed"
    assert _bucket_qty(m31, part, store) == 0.0
    assert not _active(m31, job.order_id.name)


def test_no_second_unit_is_held_and_the_close_releases_what_is_left(m31):
    part, store = _m15(m31, qty=3.0)
    job = _job_in_repair(m31)
    hold = _order_hold(m31, job, 1.0)
    line = _line(m31, job, qty=1.0, cost=400.0)
    line.action_reserve()
    assert line.m15_reservation_id == hold  # adopted, not a second hold
    m31.env.invalidate_all()
    assert m31.env["fix.stock.onhand"]._bucket(part, store, "owned").reserved == 1.0
    # a hold the bench never used (a second part of the estimate) is given
    # back when the order closes
    leftover = m31.env["fix.stock.reservation"].create(
        {
            "company_id": job.company_id.id,
            "part_id": part.id,
            "location_id": store.id,
            "qty": 1.0,
            "service_order_ref": job.order_id.name,
        }
    )
    leftover.action_reserve()
    so = job.order_id
    so.env.flush_all()
    so.env.cr.execute("UPDATE fix_service_order SET state = 'delivered' WHERE id = %s", [so.id])
    so.invalidate_recordset(["state"])
    so.sudo().action_close()
    assert so.state == "closed"
    assert leftover.state == "released"
    assert not _active(m31, so.name)
