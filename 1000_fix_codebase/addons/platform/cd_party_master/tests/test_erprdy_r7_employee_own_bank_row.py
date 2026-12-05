"""ERP readiness round 7 (PLAT5-5, joins PPL5-2): the stock record rule
hr.ir_rule_res_partner_bank_internal_users (base.group_user: bank accounts of
partners who are NOT employees) refused an employee their own salary account
- kafi (aud_emp2) got "doesn't have 'read' access to Bank Accounts" on
read(). An own-record rule (cd_party_master, OR'ed with the stock rule; the
vendor rule is not edited) opens exactly the user's own accounts; every other
employee's account stays refused."""

import itertools

import pytest
from odoo.exceptions import AccessError, UserError

_SEQ = itertools.count(1)
KAFI_ACC, OTHER_ACC = "2702150098761", "1501203345001"


@pytest.fixture
def k(odoo_env):
    env = odoo_env
    if "hr.employee" not in env:
        pytest.skip("hr is not installed")
    x = type("K", (), {})()
    x.env = env

    def employee_user(name):
        n = next(_SEQ)
        user = (
            env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "%s %d" % (name, n),
                    "login": "r7.ownbank.%d@r7.test" % n,
                    "group_ids": [(6, 0, [env.ref("base.group_user").id])],
                }
            )
        )
        emp = env["hr.employee"].create({"name": user.name, "user_id": user.id})
        return user, emp

    x.kafi, kafi_emp = employee_user("R7 Kafi")
    _other_user, other_emp = employee_user("R7 Colleague")
    bank = env["res.bank"].create({"name": "R7 Dutch-Bangla"})
    x.own = env["res.partner.bank"].create(
        {"acc_number": KAFI_ACC, "partner_id": kafi_emp.work_contact_id.id, "bank_id": bank.id}
    )
    x.other = env["res.partner.bank"].create(
        {"acc_number": OTHER_ACC, "partner_id": other_emp.work_contact_id.id, "bank_id": bank.id}
    )
    env.invalidate_all()
    return x


def test_an_employee_reads_their_own_salary_account(k):
    Bank = k.env["res.partner.bank"].with_user(k.kafi)
    assert Bank.browse(k.own.id).read(["acc_number", "bank_id"])[0]["acc_number"] == KAFI_ACC
    rows = Bank.search_read([("id", "=", k.own.id)], ["acc_number"])
    assert [r["acc_number"] for r in rows] == [KAFI_ACC]


def test_a_colleagues_salary_account_stays_refused(k):
    Bank = k.env["res.partner.bank"].with_user(k.kafi)
    assert not Bank.search([("id", "=", k.other.id)])
    with pytest.raises(AccessError):
        Bank.browse(k.other.id).read(["bank_id"])
    # the own-record rule grants reading only (the number is also governed)
    with pytest.raises((AccessError, UserError)):
        Bank.browse(k.own.id).write({"acc_number": "999"})
