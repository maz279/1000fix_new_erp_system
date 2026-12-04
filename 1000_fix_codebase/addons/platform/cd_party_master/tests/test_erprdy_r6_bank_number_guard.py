"""ERP readiness round 6 (FIN4 NEW-FIN4-3, security): every employee read
every res.partner.bank account number through the stock ACL.

The number (and its sanitized twin and routing number) is now read only by
the finance, treasury, payroll, HR and procurement-steward roles and
administrators, and by the account's own holder; the company's own accounts
stay public (printed on every invoice). Everyone else reads the row's bank
and sees it named by its bank, never by its number. Proved as real role
holders through the ORM and JSON-RPC (call_kw).
"""

import itertools

import pytest
from odoo.exceptions import AccessError
from odoo.service.model import call_kw

_SEQ = itertools.count(1)


def _user(env, label, *xmlids):
    ids = [env.ref("base.group_user").id]
    for xmlid in xmlids:
        group = env.ref(xmlid, raise_if_not_found=False)
        if group is None:
            pytest.skip("%s is not installed" % xmlid)
        ids.append(group.id)
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 Bank %s %d" % (label, n),
                "login": "r6.bank.%s.%d@r6.test" % (label, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.fixture
def b(odoo_env):
    env = odoo_env
    x = type("B", (), {})()
    x.env = env
    bank = env["res.bank"].create({"name": "R6 Sonali Bank %d" % next(_SEQ)})
    supplier = env["res.partner"].create({"name": "R6 Supplier %d" % next(_SEQ)})
    x.account = env["res.partner.bank"].create(
        {
            "partner_id": supplier.id,
            "acc_number": "R6%010d" % next(_SEQ),
            "bank_id": bank.id,
        }
    )
    x.plain = _user(env, "plain")
    x.accountant = _user(env, "acct", "account.group_account_user")
    x.steward = _user(env, "steward", "cd_vendor_portal.group_fix_supplier_steward")
    x.own_account = env["res.partner.bank"].create(
        {
            "partner_id": x.plain.partner_id.id,
            "acc_number": "R6OWN%08d" % next(_SEQ),
            "bank_id": bank.id,
        }
    )
    x.bank = bank
    return x


def test_a_plain_employee_reads_no_account_number(b):
    acc = b.account.with_user(b.plain)
    with pytest.raises(AccessError):
        acc.read(["acc_number"])
    with pytest.raises(AccessError):
        call_kw(
            b.env["res.partner.bank"].with_user(b.plain),
            "search_read",
            [[("id", "=", b.account.id)]],
            {"fields": ["acc_number"]},
        )
    # the row and its bank stay readable; it is named by its bank
    row = acc.read(["bank_id", "display_name"])[0]
    assert row["bank_id"][0] == b.bank.id
    assert b.account.acc_number not in row["display_name"]
    assert b.bank.name in row["display_name"]


def test_finance_and_the_supplier_steward_read_it(b):
    for user in (b.accountant, b.steward):
        assert b.account.with_user(user).read(["acc_number"])[0]["acc_number"] == (
            b.account.acc_number
        )


def test_the_holder_reads_their_own_account(b):
    own = b.own_account.with_user(b.plain)
    assert own.read(["acc_number"])[0]["acc_number"] == b.own_account.acc_number
    assert b.own_account.acc_number in own.display_name


def test_the_companys_own_account_stays_public(b):
    company_account = b.env["res.partner.bank"].create(
        {
            "partner_id": b.env.company.partner_id.id,
            "acc_number": "R6CO%08d" % next(_SEQ),
            "bank_id": b.bank.id,
        }
    )
    plain = company_account.with_user(b.plain)
    assert plain.read(["acc_number"])[0]["acc_number"] == company_account.acc_number
