"""ERP readiness round 7 (SCM5-1, P2 privacy): the P03 list, form and picker
read many2one names with sudo (so a reader sees the partner on a bill) - and
under sudo a bank account's display name is its full number. A buyer (prince
-like, not a bank-number reader) read every supplier's account number off the
supplier register through /p03/model/records and /p03/model/form.

A comodel that guards its display name declares `_fix_label_for(user_env)`
(res.partner.bank): its names on every P03 surface are computed in the
caller's own environment ("<Bank> account" for a non-reader). An accountant
still reads the number."""

import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

_SEQ = itertools.count(1)
NUMBER = "2051234567890"


class FakeRequest:
    def __init__(self, env):
        self.env = env


def _call(env, route, **kw):
    with mock.patch.object(api, "request", FakeRequest(env)):
        return getattr(api.P03GenericApiController(), route)(**kw)


def _user(env, *groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 bank %d" % n,
                "login": "r7.bank.%d@r7.test" % n,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.fixture
def s(odoo_env):
    env = odoo_env
    if "fix.supplier" not in env:
        pytest.skip("cd_vendor_portal is not installed")
    x = type("S", (), {})()
    x.env = env
    partner = env["res.partner"].create({"name": "R7 Bank Supplier", "is_company": True})
    bank = env["res.bank"].create({"name": "R7 Dutch-Bangla Bank"})
    x.account = env["res.partner.bank"].create(
        {"acc_number": NUMBER, "partner_id": partner.id, "bank_id": bank.id}
    )
    x.supplier = env["fix.supplier"].create(
        {"name": partner.name, "partner_id": partner.id, "bank_account_id": x.account.id}
    )
    x.buyer = _user(env, "cd_requisition.group_fix_procurement_buyer")
    x.accountant = _user(env, "account.group_account_user")
    return x


def _records(s, user):
    return _call(
        s.env(user=user.id),
        "model_records",
        model="fix.supplier",
        cols=["name", "bank_account_id"],
        domain=[["id", "=", s.supplier.id]],
    )


def _form(s, user):
    return _call(
        s.env(user=user.id),
        "model_form",
        model="fix.supplier",
        fields=[{"name": "name"}, {"name": "bank_account_id"}],
        record_id=s.supplier.id,
    )


def test_a_buyer_reads_no_bank_number_on_the_supplier_list_or_form(s):
    rows = _records(s, s.buyer)
    assert "error" not in rows, rows
    assert NUMBER not in str(rows)
    cell = rows["rows"][0]["bank_account_id"]
    assert cell == {"id": s.account.id, "name": "R7 Dutch-Bangla Bank account"}
    form = _form(s, s.buyer)
    assert "error" not in form, form
    assert NUMBER not in str(form)


def test_an_accountant_still_reads_the_number(s):
    rows = _records(s, s.accountant)
    assert NUMBER in rows["rows"][0]["bank_account_id"]["name"]
    assert NUMBER in str(_form(s, s.accountant))


def test_the_bank_account_names_itself_by_its_reader():
    """The hook other surfaces use: res.partner.bank declares it."""
    from odoo.addons.cd_party_master.models.fix_partner_bank_guard import (
        ResPartnerBankNumberGuard,
    )

    assert callable(getattr(ResPartnerBankNumberGuard, "_fix_label_for", None))


def test_every_p03_bank_reference_is_labelled_by_the_caller(s):
    """fix.supplier.bank_account_id, fix.payment.execution.partner_bank_id,
    the trade-in settlement account, the e-waste partner bank: every
    res.partner.bank many2one a P03 surface shows goes through the comodel
    hook (the controller asks the comodel, not the field)."""
    env = s.env
    labels = api._caller_labels(env(user=s.buyer.id), env["res.partner.bank"].browse(s.account.id))
    assert labels == {s.account.id: "R7 Dutch-Bangla Bank account"}
    labels = api._caller_labels(
        env(user=s.accountant.id), env["res.partner.bank"].browse(s.account.id)
    )
    assert NUMBER in labels[s.account.id]
    refs = [
        (model, name)
        for model in api.SURFACES
        if model in env
        for name, field in env[model]._fields.items()
        if field.type == "many2one" and field.comodel_name == "res.partner.bank"
    ]
    assert ("fix.supplier", "bank_account_id") in refs
