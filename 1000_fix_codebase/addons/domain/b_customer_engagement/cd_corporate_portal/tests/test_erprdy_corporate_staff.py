"""ERP readiness round 2 (1 Dec 2026), N6: the corporate support view is a role.

/corporate/estate gave a plain employee (base.group_user only) every corporate
device: "staff" meant any internal login and staff had no tenant fence. These
tests drive the real controller as a plain employee, a role holder and a
corporate portal user.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from odoo import Command
from odoo.addons.cd_corporate_portal.controllers import corporate_api
from odoo.addons.cd_corporate_portal.controllers.corporate_api import CorporateApiController

ROUTES = (
    "estate",
    "consolidated_invoices",
    "contracts",
    "tenders",
    "profile",
    "reports_summary",
    "service_requests",
)


@contextmanager
def _as(env, user):
    with patch.object(corporate_api, "request", SimpleNamespace(env=env(user=user.id))):
        yield CorporateApiController()


@pytest.fixture
def world(odoo_env):
    env = odoo_env
    brand = env["fix.brand"].create({"name": "N6Brand", "code": "N6BR"})
    model = env["fix.device.model"].create({"name": "N6 Laptop", "brand_id": brand.id})
    acme = env["res.partner"].create({"name": "N6 ACME Ltd", "is_company": True})
    other = env["res.partner"].create({"name": "N6 Other Ltd", "is_company": True})
    acme_laptop = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": acme.id, "serial_number": "SN-N6-ACME"}
    )
    other_laptop = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": other.id, "serial_number": "SN-N6-OTHER"}
    )
    users = env["res.users"].with_context(no_reset_password=True)
    internal = env.ref("base.group_user")

    def user(login, groups, **vals):
        return users.create(
            {"name": login, "login": login + "@n6.test", "group_ids": [Command.set(groups)], **vals}
        )

    plain = user("n6plain", [internal.id])
    agent = user(
        "n6agent",
        [internal.id, env.ref("cd_device_registry.group_device_registry_user").id],
    )
    buyer = env["res.partner"].create({"name": "N6 ACME Buyer", "parent_id": acme.id})
    tenant = user(
        "n6tenant",
        [env.ref("cd_corporate_portal.group_fix_corporate_portal").id],
        partner_id=buyer.id,
    )
    return SimpleNamespace(
        env=env,
        plain=plain,
        agent=agent,
        tenant=tenant,
        acme_laptop=acme_laptop,
        other_laptop=other_laptop,
    )


def test_plain_employee_is_refused_every_corporate_route(world):
    with _as(world.env, world.plain) as ctrl:
        for route in ROUTES:
            res = getattr(ctrl, route)()
            assert res["error"]["code"] == "not_permitted", route
            assert "devices" not in res


def test_b2b_role_holder_keeps_the_support_view(world):
    with _as(world.env, world.agent) as ctrl:
        estate = ctrl.estate()
    ids = {d["id"] for d in estate["devices"]}
    assert {world.acme_laptop.id, world.other_laptop.id} <= ids


def test_corporate_tenant_sees_its_own_estate_only(world):
    with _as(world.env, world.tenant) as ctrl:
        estate = ctrl.estate()
    ids = {d["id"] for d in estate["devices"]}
    assert world.acme_laptop.id in ids and world.other_laptop.id not in ids
