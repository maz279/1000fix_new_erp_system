# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
"""ERP readiness round 6 (PPL4 NEW-2 + NEW-3): treasury clears the payroll
payable.

NEW-2: when no company bank journal carries the payroll file's originating
account, the settled BEFTN execution waits in Sent with no journal and its
note says "Set it and press Confirm Bank": the finance holder names the
paying journal and confirms.

NEW-3: the payroll accrual credits the net salary payable once per EMPLOYEE
(ERP readiness D9); the bank confirmation debited it with ONE partnerless
line, so every employee's payable stayed open beside a partnerless debit.
The clearing debit now carries each employee's partner, so per-employee
balances net to zero.
"""

from collections import defaultdict

from .test_a09_payroll_treasury import (  # noqa: F401
    balance,
    executions,
    lines_on,
    paid,
    relay,
    settle,
    w,
)


def _per_partner(w, account):
    out = defaultdict(float)
    for line in lines_on(w, account):
        out[line.partner_id] += line.balance
    return {p: round(v, 2) for p, v in out.items()}


def test_the_clearing_debit_names_each_employee_so_each_payable_nets_to_zero(w):
    p = paid(w)
    w.as_(w.manager2)["fix.payroll.period"].browse(p.id).action_post()
    relay(w)
    settle(w, p.beftn_batch_id)
    relay(w)
    pay = executions(w)
    assert pay.state == "executed"
    debits = pay.move_id.line_ids.filtered(lambda ln: ln.account_id == w.payable)
    assert set(debits.mapped("partner_id")) == {
        w.karim.work_contact_id,
        w.nasrin.work_contact_id,
    }
    per_partner = _per_partner(w, w.payable)
    assert all(v == 0.0 for v in per_partner.values()), per_partner
    assert balance(w, w.payable) == 0.0


def test_with_no_matching_journal_finance_names_it_and_confirms(w):
    w.bank.bank_account_id.sudo().write({"acc_number": "9990001112223"})
    p = paid(w)
    w.as_(w.manager2)["fix.payroll.period"].browse(p.id).action_post()
    relay(w)
    settle(w, p.beftn_batch_id)
    relay(w)
    pay = executions(w)
    assert pay.state == "sent" and not pay.journal_id and not pay.move_id
    mine = w.as_(w.releaser)["fix.payment.execution"].browse(pay.id)
    mine.write({"journal_id": w.bank.id})
    mine.action_confirm_bank()
    assert mine.state == "executed"
    assert all(v == 0.0 for v in _per_partner(w, w.payable).values())
