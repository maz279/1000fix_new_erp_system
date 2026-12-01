"""A02 lead gaps (1 Dec 2026), M04-N9 leftovers: the blind count is blind at
the API, not only on the screen.

While a drawer is open or being counted, its own cashier (not an independent
Branch Manager) can no longer learn the expected closing:
  (a) the Drawer Movements list hides each movement's amount (his own
      cash-outs excepted);
  (b) the raw expected_closing / variance / running totals read as False
      through read, search_read and the workspace's sudo list and form reads;
      grouping, filtering and exporting by them is refused; the running
      totals no longer print in the chatter;
S1's own "*_shown" screen fields are blind in the workspace list too (they
were computed under its sudo read, where S1's check answered "not blind"),
and the S1 report change (Branch Daily Cash Summary) plus the variance
register, the open/close checklist and the KPI tiles hide the figures too.

Front-desk users act; ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (the m04 fixture is imported and used as a parameter)
from types import SimpleNamespace
from unittest import mock

import pytest
from odoo import SUPERUSER_ID
from odoo.addons.cd_front_desk.tests.test_a02_p0_m04 import m04  # noqa: F401
from odoo.exceptions import AccessError

RAW = ["expected_closing", "variance", "cash_payments", "cash_refunds", "cash_advances"]
BLIND = "Hidden until the count is confirmed"


def _open_with_takings(m):
    """A drawer of 5,000 float + a 1,000 cash sale (expected 6,000), and a
    cash-out the cashier recorded himself (expected 5,900)."""
    shift = m.shift(opening=5000.0)
    m.sale(shift, price=1000.0).action_confirm()
    petty = (
        m.env["fix.cash.movement"]
        .with_user(m.cashier)
        .create(
            {
                "shift_id": shift.id,
                "movement_type": "petty_expense",
                "amount": 100.0,
                "reason": "tea",
            }
        )
    )
    petty.action_post()
    shift.invalidate_recordset()
    assert shift.expected_closing == 5900.0  # the code itself reads the truth
    return shift, petty


def _api(env):
    from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

    return mock.patch.object(api, "request", SimpleNamespace(env=env)), api


def test_raw_figures_are_not_readable_by_the_counting_cashier(m04):
    m = m04
    shift, _petty = _open_with_takings(m)
    shift.invalidate_recordset()
    mine = shift.with_user(m.cashier)
    seen = mine.read(RAW)[0]
    assert all(seen[f] is False for f in RAW), seen
    found = m.env["fix.cash.shift"].with_user(m.cashier).search_read([("id", "=", shift.id)], RAW)
    assert all(found[0][f] is False for f in RAW)
    # web_read (the Odoo client) goes the same way
    web = mine.web_read({f: {} for f in RAW})[0]
    assert all(web[f] is False for f in RAW)
    # an independent Branch Manager reads them; the system always does
    shift.invalidate_recordset()
    assert shift.with_user(m.manager).read(["expected_closing"])[0]["expected_closing"] == 5900.0
    assert shift.with_user(SUPERUSER_ID).read(["expected_closing"])[0]["expected_closing"] == 5900.0
    # nor can the cashier bisect, group or export them
    Shift = m.env["fix.cash.shift"].with_user(m.cashier)
    with pytest.raises(AccessError, match="blind count"):
        Shift.search([("id", "=", shift.id), ("expected_closing", ">", 5000)])
    with pytest.raises(AccessError, match="blind count"):
        Shift._read_group([("id", "=", shift.id)], [], ["expected_closing:sum"])
    with pytest.raises(AccessError, match="blind count"):
        mine.export_data(["name", "expected_closing"])
    # the manager may filter by them
    assert (
        m.env["fix.cash.shift"]
        .with_user(m.manager)
        .search([("id", "=", shift.id), ("expected_closing", ">", 5000)])
        == shift
    )
    # the running totals are no longer printed in the chatter
    tracked = (
        m.env["mail.tracking.value"]
        .sudo()
        .search(
            [
                ("mail_message_id.model", "=", "fix.cash.shift"),
                ("mail_message_id.res_id", "=", shift.id),
                ("field_id.name", "in", ["cash_payments", "cash_advances"]),
            ]
        )
    )
    assert not tracked
    # once the count is confirmed the cashier reads them again
    m.count(mine, _1000=5, _500=1, _100=4)
    mine.action_confirm_closed()
    shift.invalidate_recordset()
    assert shift.state == "closed"
    assert mine.read(["expected_closing"])[0]["expected_closing"] == 5900.0


def test_the_workspace_list_and_form_reads_are_blind_too(m04):
    m = m04
    shift, _petty = _open_with_takings(m)
    patch, api = _api(m.env(user=m.cashier))
    with patch:
        ctrl = api.P03GenericApiController()
        res = ctrl.model_records(
            model="fix.cash.shift",
            cols=["expected_closing", "cash_payments", "expected_closing_shown", "count_is_blind"],
            domain=[("id", "=", shift.id)],
        )
        assert not res.get("error"), res
        (row,) = res["rows"]
        # S1's screen fields were computed under the list's sudo read, where
        # its check answered "not blind": the M04 drawer list showed 5,900.00
        assert row["expected_closing_shown"] == BLIND and row["count_is_blind"] is True
        assert row["expected_closing"] in (False, None, 0, "") and row["cash_payments"] in (
            False,
            None,
            0,
            "",
        )
        res = ctrl.model_records(
            model="fix.cash.shift", cols=["name"], domain=[("expected_closing", ">", 5000)]
        )
        assert "blind count" in (res.get("error") or "")
        form = ctrl.model_form(
            model="fix.cash.shift",
            fields=[{"name": "expected_closing"}, {"name": "opening_float"}],
            record_id=shift.id,
        )
        assert not form.get("error"), form
        assert form["record"]["expected_closing"] is None
        assert form["record"]["opening_float"] == 5000.0
    patch, api = _api(m.env(user=m.manager))
    with patch:
        form = api.P03GenericApiController().model_form(
            model="fix.cash.shift", fields=[{"name": "expected_closing"}], record_id=shift.id
        )
        assert form["record"]["expected_closing"] == 5900.0


def test_the_movements_list_hides_the_takings_but_not_his_own_cash_out(m04):
    m = m04
    shift, petty = _open_with_takings(m)
    moves = m.env["fix.cash.movement"].sudo().search([("shift_id", "=", shift.id)])
    receipt = moves.filtered(lambda mv: mv.movement_type == "receipt")
    assert receipt and receipt.amount == 1000.0
    mine = moves.with_user(m.cashier)
    mine.invalidate_recordset()
    rows = {r["id"]: r for r in mine.read(["amount", "amount_shown"])}
    assert rows[receipt.id]["amount"] is False and rows[receipt.id]["amount_shown"] == BLIND
    assert rows[petty.id]["amount"] == 100.0 and rows[petty.id]["amount_shown"] == "100.00"
    with pytest.raises(AccessError, match="blind count"):
        m.env["fix.cash.movement"].with_user(m.cashier)._read_group(
            [("shift_id", "=", shift.id)], [], ["amount:sum"]
        )
    with pytest.raises(AccessError, match="blind count"):
        m.env["fix.cash.movement"].with_user(m.cashier).search([("amount", ">", 500)])
    # the workspace list reads sudo on his behalf: still hidden
    patch, api = _api(m.env(user=m.cashier))
    with patch:
        res = api.P03GenericApiController().model_records(
            model="fix.cash.movement",
            cols=["amount", "amount_shown"],
            domain=[("shift_id", "=", shift.id)],
        )
        assert not res.get("error"), res
        by_id = {r["id"]: r for r in res["rows"]}
        assert by_id[receipt.id]["amount_shown"] == BLIND
        assert by_id[receipt.id]["amount"] in (False, None, 0, "")
    # the manager sees every amount
    moves.invalidate_recordset()
    rows = {r["id"]: r for r in moves.with_user(m.manager).read(["amount", "amount_shown"])}
    assert rows[receipt.id]["amount"] == 1000.0 and rows[receipt.id]["amount_shown"] == "1,000.00"


def test_the_drawer_reports_and_tiles_hide_the_figures_while_blind(m04):
    """S1's Branch Daily Cash Summary change, and the variance register, the
    open/close checklist and the KPI tiles, which still showed the variance
    of a drawer being counted."""
    from odoo.addons.cd_p03_portal.controllers.a02 import m04 as m04ctl

    m = m04
    shift, _petty = _open_with_takings(m)
    cashier_env = m.env(user=m.cashier)
    manager_env = m.env(user=m.manager)
    day = {"date_from": str(shift.shift_date), "date_to": str(shift.shift_date)}

    def row_of(env):
        rows = m04ctl._daily_cash_report(env, **day)["rows"]
        return next(r for r in rows if r["operator"] == shift.operator_id.name and r["opening"])

    blind = row_of(cashier_env)
    for col in ("sales", "settlements", "field", "refunds", "cash_outs", "expected", "variance"):
        assert blind[col] is None, (col, blind)
    seen = row_of(manager_env)
    assert seen["expected"] == 5900.0 and seen["sales"] == 1000.0
    # counted short: the counter does not learn the variance from the register,
    # the checklist or the tiles
    m.count(shift.with_user(m.cashier), _1000=5, _500=1)
    assert shift.state == "counting" and shift.variance == -400.0

    def in_register(env):
        return [
            r
            for r in m04ctl._variance_register_report(env, **day)["rows"]
            if r["shortage"] == -400.0
        ]

    assert not in_register(cashier_env)
    assert in_register(manager_env)
    checklist = [
        r
        for r in m04ctl._shift_checklists_report(cashier_env, **day)["rows"]
        if r["operator"] == shift.operator_id.name
    ]
    assert checklist and all(r["variance"] is None for r in checklist)
    assert all(r["variance_approved"] == BLIND for r in checklist)
    blind_tiles = m04ctl.kpis(cashier_env)
    seen_tiles = m04ctl.kpis(manager_env)
    assert (
        round(seen_tiles["cash_shortage_today"] - blind_tiles["cash_shortage_today"], 2) == -400.0
    )
