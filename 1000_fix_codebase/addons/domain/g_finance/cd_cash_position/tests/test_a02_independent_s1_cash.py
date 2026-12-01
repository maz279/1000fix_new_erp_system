"""A02 independent audit (30 Nov 2026), stream S1: branch cash in treasury.

M04-N3  a cash voucher paid from the branch cash journal (the drawer's
        account, CSHB / 100108 on fix_real) leaves the branch's open drawer:
        a refund movement, never a credit to the drawer account alone
M03-N3  a rider's "cash to branch" COD remittance is counted into the
        receiving branch's open drawer, or refused

Finance users and a front-desk cashier act (not the superuser); the ledger is
read back. ``odoo_env`` rolls back.
"""

# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.exceptions import UserError

from .test_a02r2_service_order_cod import so  # noqa: F401 - fixture
from .test_a05_treasury_i3 import _dims, k  # noqa: F401 - fixture
from .test_a08_m50_controls import _cod, bal, c  # noqa: F401 - fixture
from .test_treasury_a08 import _balance

pytestmark = [pytest.mark.financial]


def _open_drawer(env, branch, unit, operator, opening):
    return env["fix.cash.shift"].create(
        {
            "branch_id": branch.id,
            "operating_unit_id": unit.id,
            "operator_id": operator.id,
            "opening_float": opening,
        }
    )


# ------------------------------------------------------------------ M04-N3
def test_n3_a_cash_voucher_from_the_drawer_account_leaves_the_open_drawer(k):
    env = k.env
    drawer = k.accounts["branch_cash"]
    k.cash.write({"default_account_id": drawer.id})  # the branch cash journal (CSHB)
    pay = k.request(k.shift(), amount=300.0, method="cash", user=k.requester)
    assert pay.journal_id == k.cash and pay.branch_id == k.branch2
    k.release(pay)
    # no drawer open at the branch: the cash is not paid from nowhere
    with pytest.raises(UserError, match="no open cash shift"), env.cr.savepoint():
        pay.with_user(k.cashier).action_pay_cash_voucher(received_by="Customer")
    assert pay.state == "sent"
    # the drawer opens with what the last close left (nothing) and takes 1,000
    shift = _open_drawer(env, k.branch2, k.ou2, k.employee, 0.0)
    shift._post_cash_movement("cash_payments", 1000.0, reference="S1 takings")
    pay.with_user(k.cashier).action_pay_cash_voucher(received_by="Customer")
    shift.invalidate_recordset()
    assert pay.state == "executed" and pay.cash_shift_id == shift
    assert shift.cash_refunds == 300.0 and shift.expected_closing == 700.0
    movement = env["fix.cash.movement"].search(
        [("shift_id", "=", shift.id), ("movement_type", "=", "refund")]
    )
    assert movement.amount == 300.0 and pay.name in movement.reference
    # the ledger and the drawer agree: Cr drawer 300 / Dr the liability
    assert _balance(env, drawer) == -300.0 and _balance(env, k.liability) == 300.0
    lines = sorted((ln.account_id.code, ln.debit, ln.credit) for ln in pay.move_id.line_ids)
    assert lines == sorted([(drawer.code, 0.0, 300.0), (k.liability.code, 300.0, 0.0)])
    assert set(_dims(env, pay.move_id).mapped("operating_unit_id")) == {k.ou2}
    # more than the drawer holds is refused (M04-N4)
    big = k.request(k.shift(), amount=2000.0, method="cash", user=k.requester)
    k.release(big)
    with pytest.raises(UserError, match="holds BDT 700.00"), env.cr.savepoint():
        big.with_user(k.cashier).action_pay_cash_voucher()
    assert big.state == "sent"


def test_n3_a_head_office_cash_journal_moves_no_drawer(k):
    env = k.env
    pay = k.request(k.shift(), amount=300.0, method="cash", user=k.requester)
    assert pay.journal_id.default_account_id != k.accounts["branch_cash"]
    k.release(pay)
    pay.with_user(k.cashier).action_pay_cash_voucher()
    assert pay.state == "executed" and not pay.cash_shift_id
    assert not env["fix.cash.movement"].search([("reference", "ilike", pay.name)])


# ------------------------------------------------------------------ M03-N3
def test_m03_n3_rider_cash_to_branch_is_counted_into_the_open_drawer(so):
    c = so
    env = c.env
    drawer = c.acc["branch_cash"]
    branch_cash = env["account.journal"].create(
        {
            "name": "S1 Branch cash %s" % c.n,
            "type": "cash",
            "code": "S1C%s" % (c.n % 100),
            "default_account_id": drawer.id,
        }
    )
    o = c.order()
    due = o._fix_amount_due()
    c.leg(o, due)
    s = _cod(c, c.acct)
    s.with_user(c.acct).write(
        {
            "remittance_journal_id": branch_cash.id,
            "remittance_method": "cash",
            "remittance_ref": False,
        }
    )
    s.with_user(c.acct).action_load_orders()
    s.with_user(c.acct).write({"remitted_amount": due})
    s.with_user(c.acct).action_submit()
    # no drawer open at the receiving branch: refused (it posted anyway)
    with pytest.raises(UserError, match="no open cash shift"), env.cr.savepoint():
        s.with_user(c.mgr).action_settle()
    assert s.state == "submitted" and not s.move_id and bal(c, drawer) == 0.0
    shift = _open_drawer(env, c.branch, c.ou, c.custodian, 0.0)
    s.with_user(c.mgr).action_settle()
    shift.invalidate_recordset()
    assert s.state == "settled" and s.cash_shift_id == shift
    assert shift.cash_payments == due and shift.expected_closing == due
    movement = env["fix.cash.movement"].search([("shift_id", "=", shift.id)])
    assert movement.movement_type == "receipt" and s.name in movement.reference
    # GL drawer = drawer cash; COD clearing relieved
    assert bal(c, drawer) == due and bal(c, c.acc["cod_clearing"]) == 0.0
    lines = sorted((ln.account_id.code, ln.debit, ln.credit) for ln in s.move_id.line_ids)
    assert lines == sorted([(drawer.code, due, 0.0), (c.acc["cod_clearing"].code, 0.0, due)])


def test_m03_n3_a_bank_remittance_touches_no_drawer(so):
    c = so
    env = c.env
    o = c.order()
    due = o._fix_amount_due()
    c.leg(o, due)
    shift = _open_drawer(env, c.branch, c.ou, c.custodian, 0.0)
    s = _cod(c, c.acct)  # a bank deposit with its slip reference
    s.with_user(c.acct).action_load_orders()
    s.with_user(c.acct).write({"remitted_amount": due})
    s.with_user(c.acct).action_submit()
    s.with_user(c.mgr).action_settle()
    shift.invalidate_recordset()
    assert s.state == "settled" and not s.cash_shift_id and shift.cash_payments == 0.0
