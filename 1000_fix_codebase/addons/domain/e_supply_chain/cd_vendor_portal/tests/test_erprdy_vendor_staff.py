"""ERP readiness round 2 (1 Dec 2026), N6: the vendor support view is a role.

/vendor/purchase-orders listed every vendor's POs to a plain employee
(base.group_user only) and took any vendor_id from them: "staff" meant any
internal login. These tests drive the real controller as a plain employee, a
procurement role holder and a vendor portal user.
"""

from types import SimpleNamespace

from odoo import Command
from odoo.addons.cd_vendor_portal.controllers import portal_api, vendor_api

# the PO fixture (suppliers, POs, the approved-and-sent helper) of the live suite
from odoo.addons.cd_vendor_portal.tests.test_vendor_api_live import api  # noqa: F401


def _user(env, login, groups, **vals):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": login + "@n6v.test",
                "group_ids": [Command.set(groups)],
                **vals,
            }
        )
    )


def _act_as(monkeypatch, env, user):
    fake = SimpleNamespace(env=env(user=user.id))
    monkeypatch.setattr(vendor_api, "request", fake)
    monkeypatch.setattr(portal_api, "request", fake)


def test_plain_employee_is_refused_the_vendor_support_view(api, monkeypatch):  # noqa: F811
    api.po()
    api.po(vendor_rec=api.other_vendor)
    plain = _user(api.env, "n6vplain", [api.env.ref("base.group_user").id])
    _act_as(monkeypatch, api.env, plain)
    for res in (
        api.ctl.purchase_orders(),
        api.ctl.purchase_orders(vendor_id=api.vendor.id),
        api.ctl.purchase_orders(po_id=1, action="acknowledge"),
        api.ctl.invoices(),
    ):
        assert res["error"]["code"] == "not_permitted"
        assert "purchase_orders" not in res
    # a member of staff is not a vendor: the vendor desk refuses too
    desk = portal_api.VendorPortalApiController().portal_summary()
    assert desk["error"]["code"] == "no_supplier_profile"


def test_procurement_role_keeps_the_support_view(api, monkeypatch):  # noqa: F811
    mine = api.po()
    theirs = api.po(vendor_rec=api.other_vendor)
    env = api.env
    buyer = _user(
        env,
        "n6vbuyer",
        [env.ref("base.group_user").id, env.ref("cd_requisition.group_fix_procurement_buyer").id],
        company_ids=[Command.set(env.companies.ids)],
    )
    _act_as(monkeypatch, env, buyer)
    filtered = api.ctl.purchase_orders(vendor_id=api.vendor.id)
    assert mine.id in {o["id"] for o in filtered["purchase_orders"]}
    assert theirs.id not in {o["id"] for o in filtered["purchase_orders"]}


def test_vendor_sees_its_own_purchase_orders_only(api, monkeypatch):  # noqa: F811
    mine = api.send(api.po())
    theirs = api.send(api.po(vendor_rec=api.other_vendor))
    env = api.env
    vendor_user = _user(
        env,
        "n6vvendor",
        [env.ref("cd_vendor_portal.group_fix_vendor_portal").id],
        partner_id=api.vendor.id,
    )
    _act_as(monkeypatch, env, vendor_user)
    own = api.ctl.purchase_orders()
    named = api.ctl.purchase_orders(vendor_id=api.other_vendor.id)
    ids = {o["id"] for o in own["purchase_orders"]}
    assert mine.id in ids and theirs.id not in ids
    assert theirs.id not in {o["id"] for o in named["purchase_orders"]}
