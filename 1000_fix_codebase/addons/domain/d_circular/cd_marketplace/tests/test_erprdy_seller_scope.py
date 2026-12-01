"""ERP readiness round 2 (1 Dec 2026): naming another seller.

N7: a seller portal user naming another seller's id got the raw AccessError
text of the record rule (an unhandled error). N6: any internal login acted for
any seller. The real controller is driven with the session users' own (non
superuser) environments.
"""

from types import SimpleNamespace

from odoo import Command
from odoo.addons.cd_marketplace.controllers import seller_api
from odoo.addons.cd_marketplace.controllers.seller_api import SellerApiController

ROUTES = ("dashboard", "orders", "awards", "quotes", "scorecard", "disputes", "stock")


def _user(env, login, groups, **vals):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": login + "@n7s.test",
                "group_ids": [Command.set(groups)],
                **vals,
            }
        )
    )


def _seller(env, name, partner):
    seller = env["fix.marketplace.seller"].create({"name": name, "partner_id": partner.id})
    seller.write({"kyc_status": "verified", "cfo_approved": True})
    return seller


def _call(monkeypatch, env, user, route, **kwargs):
    monkeypatch.setattr(
        seller_api,
        "request",
        SimpleNamespace(
            env=env(user=user.id),
            httprequest=SimpleNamespace(remote_addr="127.0.0.1", headers={}),
        ),
    )
    return getattr(SellerApiController(), route)(**kwargs)


def test_a_seller_naming_another_seller_gets_a_clean_refusal(odoo_env, monkeypatch):
    env = odoo_env
    mine = env["res.partner"].create({"name": "N7 Seller Mine"})
    theirs = env["res.partner"].create({"name": "N7 Seller Theirs"})
    _seller(env, "N7 Mine", mine)
    other = _seller(env, "N7 Theirs", theirs)
    seller_user = _user(
        env,
        "n7seller",
        [env.ref("cd_marketplace.group_fix_marketplace_seller").id],
        partner_id=mine.id,
    )
    for route in ROUTES:
        res = _call(monkeypatch, env, seller_user, route, seller_id=other.id)
        assert res["error"]["code"] == "no_seller", route
        assert "N7 Theirs" not in str(res)


def test_hidden_records_are_refused_cleanly(odoo_env, monkeypatch):
    """A session whose access rules hide the seller register (a portal user
    without the seller group) gets a structured refusal, never AccessError."""
    env = odoo_env
    partner = env["res.partner"].create({"name": "N7 No Group"})
    _seller(env, "N7 No Group", partner)
    bare = _user(env, "n7bare", [env.ref("base.group_portal").id], partner_id=partner.id)
    for route in ROUTES:
        res = _call(monkeypatch, env, bare, route)
        assert res["error"]["code"] in ("not_permitted", "no_seller"), route


def test_only_marketplace_staff_act_for_a_seller(odoo_env, monkeypatch):
    env = odoo_env
    partner = env["res.partner"].create({"name": "N6 Seller"})
    seller = _seller(env, "N6 Seller", partner)
    internal = env.ref("base.group_user").id
    plain = _user(env, "n6splain", [internal])
    operator = _user(
        env, "n6soperator", [internal, env.ref("cd_marketplace.group_marketplace_operator").id]
    )
    assert _call(monkeypatch, env, plain, "dashboard", seller_id=seller.id)["error"]["code"] in (
        "no_seller",
        "not_permitted",
    )
    res = _call(monkeypatch, env, operator, "dashboard", seller_id=seller.id)
    assert res["seller"]["id"] == seller.id
