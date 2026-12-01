"""ERP readiness round 2 (1 Dec 2026), N6: the agent console is a role.

/contact/portal/* treated any internal login as "staff": a plain employee
(base.group_user only) read the live queue. The real controller is driven as a
plain employee, a contact-centre supervisor and a portal user.
"""

from types import SimpleNamespace

from odoo import Command
from odoo.addons.cd_contact_centre.controllers import portal_api
from odoo.addons.cd_contact_centre.controllers.portal_api import ContactPortalApiController

ROUTES = ("portal_queue", "portal_summary", "portal_dispositions", "portal_conversation")


def _user(env, login, groups):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create({"name": login, "login": login + "@n6c.test", "group_ids": [Command.set(groups)]})
    )


def _call(monkeypatch, env, user, route):
    monkeypatch.setattr(portal_api, "request", SimpleNamespace(env=env(user=user.id)))
    return getattr(ContactPortalApiController(), route)()


def test_plain_employee_is_refused_the_console(odoo_env, monkeypatch):
    plain = _user(odoo_env, "n6cplain", [odoo_env.ref("base.group_user").id])
    portal = _user(odoo_env, "n6cportal", [odoo_env.ref("base.group_portal").id])
    for route in ROUTES:
        assert _call(monkeypatch, odoo_env, plain, route)["error"]["code"] == "not_permitted"
        assert _call(monkeypatch, odoo_env, portal, route)["error"]["code"] == "staff_only"
    for route in ("portal_reply", "portal_wrapup"):
        assert _call(monkeypatch, odoo_env, plain, route)["error"]["code"] == "not_permitted"


def test_contact_centre_roles_use_the_console(odoo_env, monkeypatch):
    internal = odoo_env.ref("base.group_user").id
    for xmlid in ("cd_contact_centre.group_cc_supervisor", "cd_contact_centre.group_cc_agent"):
        group = odoo_env.ref(xmlid, raise_if_not_found=False)
        if not group:
            continue
        holder = _user(odoo_env, "n6c" + xmlid.split(".")[1], [internal, group.id])
        summary = _call(monkeypatch, odoo_env, holder, "portal_summary")
        assert "error" not in summary and "active" in summary, xmlid
        queue = _call(monkeypatch, odoo_env, holder, "portal_queue")
        assert "conversations" in queue, xmlid
