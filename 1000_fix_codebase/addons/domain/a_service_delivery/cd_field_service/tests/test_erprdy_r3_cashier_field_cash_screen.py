"""ERP readiness round-3 journeys (2 Dec 2026), D1 (P1, role holder refused).

"Accept Field Cash (cashier)" lives only on the M02 Collect & Hand Over and
field-order screens, whose lists are fix.field.order (and the field cash
reconciliation): a branch cashier holding only cd_front_desk.group_fd_cashier
got an AccessError on the list and never reached the button, although the
action itself was allowed. The cashier now READS the field orders and the
field cash reconciliation (their operating units' rows, by the existing
rules) and accepts the declared cash end to end from the screen.
"""

# ruff: noqa: F811  (fixtures are imported and used as parameters)
from odoo.addons.cd_field_service.tests.test_a02_erp_m02 import (  # noqa: F401 (fixture)
    _completed_cash,
    _open_shift,
    _user,
    w,
)
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import call  # noqa: F401

COLLECT_COLS = [
    "name",
    "order_id",
    "technician_id",
    "state",
    "onsite_collection_amount",
    "onsite_payment_state",
    "cash_declared_by_id",
    "cash_shift_id",
    "cash_accepted_by_id",
]


def test_a_branch_cashier_opens_collect_and_accepts_the_field_cash(w, call):
    so = w.so()
    rec = _completed_cash(w, so)
    shift = _open_shift(w)
    rec.with_user(w.ua).action_handover_field_cash()
    cashier = _user(w, "r3_d1_fd_cashier", "cd_front_desk.group_fd_cashier")
    assert not cashier.has_group("cd_service_order.group_so_cashier")
    env = w.env(user=cashier.id)
    listed = call(
        env,
        "model_records",
        model="fix.field.order",
        cols=COLLECT_COLS,
        domain=[["state", "in", ["arrived", "in_progress", "completed"]]],
    )
    assert "error" not in listed, listed
    assert rec.id in [row["id"] for row in listed["rows"]]
    recon = call(env, "model_records", model="fix.field.cash.recon", cols=["id"])
    assert "error" not in recon, recon
    done = call(
        env,
        "model_action",
        model="fix.field.order",
        ids=[rec.id],
        method="action_accept_field_cash",
    )
    assert done.get("success"), done
    w.env.invalidate_all()
    assert rec.onsite_payment_state == "settled" and rec.cash_accepted_by_id == cashier
    assert shift.field_cash_deposited == 3000.0
