# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness round 3 (2 Dec 2026), customer journey CX3-1.
#
# Decision 2 made the catalogue master (fix.brand / fix.device.model) read-only
# for desk roles. The intake registers a brand or model the master lacks from
# the clerk's own form, so after the ACL wave every intake of a new model was
# refused ("not allowed to create Device Model") - on fix_real the model master
# is empty, so every intake failed. The registration is now a system step that
# runs only for a caller who may open a service order. Runs as the real desk
# clerk through the real /p03/order/create controller. Rolled back.
from odoo.addons.cd_p03_portal.tests.test_p03_service_order_api_behaviour import (  # noqa: F401
    INTAKE,
    _controller,
    world,
)


def _user(env, login, xmlids):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": login,
                "group_ids": [(6, 0, [env.ref(x).id for x in xmlids])],
            }
        )
    )


def test_cx3_1_desk_clerk_intake_registers_a_new_brand_and_model(world):
    env = world.env
    clerk = _user(
        env,
        "r3.desk@test.local",
        ["base.group_user", "base.group_partner_manager", "cd_rbac_ext.group_ws_front_desk"],
    )
    Model = env["fix.device.model"].with_user(clerk)
    # the master stays read-only for the clerk (decision 2)
    assert not Model.has_access("create")
    patcher, ctrl = _controller(env(user=clerk))
    try:
        result = ctrl.create_order(
            **{
                **INTAKE,
                "customer_phone": "01810000931",
                "brand": "Quorvex",
                "model": "QV Slate 9",
                "serial": "SN-R3-CX31",
                "entitlement": "",
            }
        )
    finally:
        patcher.stop()
    assert result["success"] is True, result
    order = env["fix.service.order"].browse(result["order_id"])
    assert order.create_uid == clerk
    assert order.device_id.brand_id.name == "Quorvex"
    assert order.device_id.device_model_id.name == "QV Slate 9"


def test_cx3_1_a_plain_employee_still_cannot_open_an_intake(world):
    env = world.env
    plain = _user(env, "r3.plain@test.local", ["base.group_user"])
    patcher, ctrl = _controller(env(user=plain))
    try:
        result = ctrl.create_order(
            **{
                **INTAKE,
                "customer_phone": "01810000932",
                "brand": "Quorvex Two",
                "model": "QV2",
                "serial": "SN-R3-CX32",
                "entitlement": "",
            }
        )
    finally:
        patcher.stop()
    assert result.get("success") is not True, result
    assert not env["fix.brand"].search([("name", "=", "Quorvex Two")])
    assert not env["fix.device.model"].search([("name", "=", "QV2")])
