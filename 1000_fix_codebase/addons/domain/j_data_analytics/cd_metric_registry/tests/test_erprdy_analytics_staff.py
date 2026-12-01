"""ERP readiness round 2 (1 Dec 2026), N6: the analytics estate is a role.

/analytics/* treated any internal login as "staff": a plain employee
(base.group_user only) read the executive KPIs, the KPI register and the
governance catalogue. The real controller is driven as a plain employee, a BI
reader and a portal user.
"""

from types import SimpleNamespace

from odoo import Command
from odoo.addons.cd_metric_registry.controllers import analytics_api
from odoo.addons.cd_metric_registry.controllers.analytics_api import AnalyticsApiController

ROUTES = (
    "dashboards",
    "kpis",
    "kpi_register",
    "governance_catalogue",
    "governance_lineage",
    "governance_dq",
    "governance_residency",
    "stt_dashboard",
)


def _user(env, login, groups):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create({"name": login, "login": login + "@n6a.test", "group_ids": [Command.set(groups)]})
    )


def _call(monkeypatch, env, user, route):
    monkeypatch.setattr(analytics_api, "request", SimpleNamespace(env=env(user=user.id)))
    return getattr(AnalyticsApiController(), route)()


def test_routes_are_the_ones_probed():
    names = {
        name
        for name, member in vars(AnalyticsApiController).items()
        if hasattr(member, "original_routing")
    }
    assert set(ROUTES) <= names


def test_plain_employee_and_portal_user_are_refused(odoo_env, monkeypatch):
    plain = _user(odoo_env, "n6aplain", [odoo_env.ref("base.group_user").id])
    portal = _user(odoo_env, "n6aportal", [odoo_env.ref("base.group_portal").id])
    for route in ROUTES:
        refused = _call(monkeypatch, odoo_env, plain, route)
        assert refused["error"]["code"] == "not_permitted", route
        assert _call(monkeypatch, odoo_env, portal, route)["error"]["code"] == "staff_only"


def test_bi_reader_and_management_read_the_analytics(odoo_env, monkeypatch):
    internal = odoo_env.ref("base.group_user").id
    for xmlid in ("cd_bi_reporting.group_bi_company_wide", "cd_entity_config.group_dofa_tier_3"):
        group = odoo_env.ref(xmlid, raise_if_not_found=False)
        if not group:
            continue
        reader = _user(odoo_env, "n6a" + xmlid.split(".")[1], [internal, group.id])
        res = _call(monkeypatch, odoo_env, reader, "kpis")
        assert "error" not in res and "kpis" in res, xmlid
