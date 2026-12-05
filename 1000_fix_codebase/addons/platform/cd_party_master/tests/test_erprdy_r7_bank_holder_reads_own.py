"""ERP readiness round 7 (PPL5-2, P3): the account holder could not read their
own bank account number through search_read (and the web client's
web_search_read): the ORM checks field access on the EMPTY model before the
rows are known, where the round-6 guard's "every row is the user's own"
cannot hold. The holder now reads their own rows' numbers; a user who is not
a bank-number reader still cannot read others' numbers, nor search by one."""

import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
OWN, OTHER = "1501203345001", "2051234567890"


def _user(env):
    n = next(_SEQ)
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 Holder %d" % n,
                "login": "r7.holder.%d@r7.test" % n,
                "group_ids": [(6, 0, [env.ref("base.group_user").id])],
            }
        )
    )


@pytest.fixture
def h(odoo_env):
    env = odoo_env
    x = type("H", (), {})()
    x.env = env
    x.holder = _user(env)
    bank = env["res.bank"].create({"name": "R7 Sonali Bank"})
    x.own = env["res.partner.bank"].create(
        {"acc_number": OWN, "partner_id": x.holder.partner_id.id, "bank_id": bank.id}
    )
    supplier = env["res.partner"].create({"name": "R7 Holder Supplier", "is_company": True})
    x.other = env["res.partner.bank"].create(
        {"acc_number": OTHER, "partner_id": supplier.id, "bank_id": bank.id}
    )
    x.Bank = env["res.partner.bank"].with_user(x.holder)
    return x


def test_the_holder_reads_their_own_number_through_search_read(h):
    rows = h.Bank.search_read([("id", "=", h.own.id)], ["acc_number", "bank_id"])
    assert [r["acc_number"] for r in rows] == [OWN]
    rows = h.Bank.web_search_read([("id", "=", h.own.id)], {"acc_number": {}})["records"]
    assert [r["acc_number"] for r in rows] == [OWN]
    assert h.Bank.browse(h.own.id).read(["acc_number"])[0]["acc_number"] == OWN


def test_a_non_reader_still_cannot_read_or_search_others_numbers(h):
    # the supplier's row is listed by its bank, never by its number
    assert h.Bank.search_read([("id", "=", h.other.id)], ["bank_id"])
    with pytest.raises(AccessError):
        h.Bank.search_read([("id", "=", h.other.id)], ["acc_number"])
    with pytest.raises(AccessError):
        h.Bank.search_read([("id", "in", (h.own | h.other).ids)], ["acc_number"])
    with pytest.raises(AccessError):
        h.Bank.browse(h.other.id).read(["acc_number"])
    with pytest.raises(AccessError):
        h.Bank.search([("acc_number", "=", OTHER)])
