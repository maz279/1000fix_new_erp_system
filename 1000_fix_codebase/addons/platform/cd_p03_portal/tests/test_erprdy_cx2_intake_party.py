# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness round 2 (1 Dec 2026), customer journey re-test.
#
# N3: a walk-in who gave an employee's work number was attached to the
#     employee's work contact (the typed name dropped), caller ID answered
#     with the employee, and the desk could not register the customer (a
#     "duplicate" of the employee). An employee work contact is internal:
#     intake, caller ID and the entry duplicate check pass over it.
# N6: a failed intake (unknown branch, no serial, empty brand master)
#     returned from inside its savepoint, so the party it had just created
#     was kept. The refusal is raised out of the savepoint now.
# The intake runs through the real /p03/order/create controller; the desk
# registration as a contact clerk (the party checks bind people). Rolled back.
import random

import pytest
from odoo.addons.cd_p03_portal.tests.test_p03_service_order_api_behaviour import (  # noqa: F401
    INTAKE,
    ctrl,
    world,
)
from odoo.exceptions import UserError


def _free_mobile(env):
    Partner = env["res.partner"].sudo()
    for _ in range(50):
        number = "0177%07d" % random.randint(0, 9_999_999)
        if not Partner._fix_search_by_phone(number, include_internal=True):
            return number
    raise AssertionError("no free test mobile number")


def _clerk(env):
    # the walk-in desk (int5 E: the front desk reads and keeps a customer's phone)
    groups = [
        env.ref("base.group_user").id,
        env.ref("base.group_partner_manager").id,
        env.ref("cd_rbac_ext.group_ws_front_desk").id,
    ]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "CX2 Desk Clerk",
                "login": "cx2.desk@test.local",
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_n3_walk_in_on_an_employee_work_number_gets_their_own_party(ctrl, world):
    env = world.env
    mobile = _free_mobile(env)
    emp = env["hr.employee"].create({"name": "CX2 Technician Karim", "work_phone": mobile})
    work_contact = emp.work_contact_id
    assert work_contact.fix_internal_work_contact and work_contact.phone == mobile
    Conversation = env["fix.conversation"]
    # caller ID: the employee's work contact is never the caller's party
    assert not Conversation._fix_match_caller("+88" + mobile)
    result = ctrl.create_order(
        **{
            **INTAKE,
            "customer_name": "Mrs Salma Begum",
            "customer_phone": "+88" + mobile,
            "serial": "SN-CX2-WC1",
            "entitlement": "",
        }
    )
    assert result["success"] is True, result
    order = env["fix.service.order"].browse(result["order_id"])
    customer = order.customer_id
    assert customer != work_contact
    assert customer.name == "Mrs Salma Begum"
    # (the superuser intake stores the number as typed; it is the same number)
    assert env["res.partner"]._fix_search_by_phone(mobile) == customer
    assert result["customer"] == "Mrs Salma Begum"
    # the next call from that number is the customer, not the technician
    assert Conversation._fix_match_caller("+88" + mobile) == customer
    conv = Conversation.intake_hotline_call("+88" + mobile, call_sid="CX2-WC")
    assert conv.customer_id == customer
    # and the employee's contact was not touched
    assert work_contact.name == "CX2 Technician Karim"


def test_n3_desk_registers_a_customer_on_an_employee_work_number(odoo_env):
    env = odoo_env
    mobile = _free_mobile(env)
    env["hr.employee"].create(
        {"name": "CX2 Shared Line Employee", "work_phone": mobile, "work_email": "k@cx2.test"}
    )
    Partner = env["res.partner"].with_user(_clerk(env))
    customer = Partner.create({"name": "CX2 Walk-in Salma", "phone": "+88" + mobile})
    assert customer.phone == mobile
    # a second CUSTOMER on that number is still a duplicate (D1 is intact)
    with pytest.raises(UserError, match="already exists"), env.cr.savepoint():
        Partner.create({"name": "CX2 Walk-in Twin", "phone": mobile})
    # an e-mail caller ID does not resolve to the employee's work e-mail
    assert not env["fix.conversation"]._fix_match_caller("k@cx2.test")


def test_n3_an_employee_users_own_contact_is_internal_too(odoo_env):
    env = odoo_env
    mobile = _free_mobile(env)
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "CX2 Staff User",
                "login": "cx2.staff@test.local",
                "group_ids": [(6, 0, [env.ref("base.group_user").id])],
            }
        )
    )
    emp = env["hr.employee"].create({"name": "CX2 Staff User", "user_id": user.id})
    emp.write({"work_phone": mobile})
    assert user.partner_id.phone == mobile
    assert not env["fix.conversation"]._fix_match_caller(mobile)
    # once that person is a customer in their own right, they are matched
    user.partner_id.customer_rank = 1
    assert env["fix.conversation"]._fix_match_caller(mobile) == user.partner_id


@pytest.mark.parametrize(
    "broken",
    [
        {"branch_name": "NO SUCH BRANCH ZZZ"},
        {"serial": ""},
    ],
)
def test_n6_a_failed_intake_keeps_no_party(ctrl, world, broken):
    env = world.env
    mobile = _free_mobile(env)
    result = ctrl.create_order(
        **{
            **INTAKE,
            "customer_name": "CX2 Leak Probe",
            "customer_phone": mobile,
            "brand": "CX2 Leakbrand",
            "entitlement": "",
            **broken,
        }
    )
    assert result["success"] is False, result
    assert not env["res.partner"].search([("name", "=", "CX2 Leak Probe")])
    assert not env["res.partner"]._fix_search_by_phone(mobile, include_internal=True)
    assert not env["fix.brand"].search([("name", "=", "CX2 Leakbrand")])
