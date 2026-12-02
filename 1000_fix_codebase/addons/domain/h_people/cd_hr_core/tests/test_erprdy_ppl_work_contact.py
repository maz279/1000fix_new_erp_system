# ERP readiness (cx party rules + integration): an employee whose work phone is
# an office landline, or a switchboard shared with a colleague, still saves.
# The party master refuses a non-mobile (D6) or duplicate (D1) phone for people;
# the employee work contact is a SYSTEM party kept by hr under the party
# master's system-party context (a token, not a flag). These tests run the
# REAL cd_party_master checks: a plain `fix_skip_party_dedup=True` sent by a
# caller (JSON-RPC / P03 context) does not get past them.
import random

import pytest
from odoo.exceptions import UserError, ValidationError

LANDLINE = "02-9898989"


def _user(env, login, xmlids):
    groups = [env.ref(x).id for x in xmlids if env.ref(x, raise_if_not_found=False)]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create({"name": login, "login": login, "group_ids": [(6, 0, groups)]})
    )


def _free_mobile(env):
    Partner = env["res.partner"].sudo()
    for _ in range(50):
        number = "0171%07d" % random.randint(0, 9_999_999)
        if not Partner._fix_search_by_phone(number):
            return number
    raise AssertionError("no free test mobile number")


@pytest.fixture
def hr_officer(odoo_env):
    return _user(
        odoo_env,
        "erp.workcontact.hro@test.local",
        ("base.group_user", "cd_hr_core.group_hr_officer", "hr.group_hr_user"),
    )


@pytest.fixture
def contact_clerk(odoo_env):
    return _user(
        odoo_env,
        "erp.workcontact.clerk@test.local",
        # int5 E: a party's phone is written by the party desk role (personal
        # fields by role), not by the contact-creation right alone
        ("base.group_user", "base.group_partner_manager", "cd_rbac_ext.group_ws_party_master"),
    )


def test_a_plain_flag_from_a_caller_does_not_skip_the_party_checks(odoo_env, contact_clerk):
    Partner = odoo_env["res.partner"].with_user(contact_clerk)
    forged = Partner.with_context(fix_skip_party_dedup=True)
    # D6: a person's landline is refused, flag or not
    with pytest.raises(ValidationError, match="not a Bangladesh"), odoo_env.cr.savepoint():
        forged.create({"name": "Forged Landline Person", "phone": LANDLINE})
    # D1: a second party on another party's mobile is refused, flag or not
    mobile = _free_mobile(odoo_env)
    Partner.create({"name": "Original Mobile Holder", "phone": mobile})
    with pytest.raises(UserError, match="already exists"), odoo_env.cr.savepoint():
        forged.create({"name": "Forged Duplicate Holder", "phone": "+88" + mobile})


def test_an_employee_with_a_landline_work_phone_still_saves(odoo_env, hr_officer):
    Employee = odoo_env["hr.employee"].with_user(hr_officer)
    emp = Employee.create({"name": "ERP Landline Employee", "work_phone": LANDLINE})
    # and a second employee on the same shared switchboard number
    emp2 = Employee.create({"name": "ERP Switchboard Colleague", "work_phone": LANDLINE})
    for e in (emp, emp2):
        contact = e.sudo().work_contact_id
        assert contact and contact.phone == LANDLINE


def test_a_user_employee_work_phone_change_keeps_the_contact_in_step(odoo_env):
    """An employee linked to a user: Odoo writes the user's own partner WITHOUT
    sudo, so the party checks would run on it. The system-party context lets
    a landline, and a number another party already holds, through. (Odoo
    itself needs Contact and user write for that path, hence the extra
    groups: still a non-superuser, so the party checks run.)"""
    hr_officer = _user(
        odoo_env,
        "erp.workcontact.hrpm@test.local",
        (
            "base.group_user",
            "cd_hr_core.group_hr_officer",
            "hr.group_hr_user",
            "base.group_partner_manager",
            "base.group_erp_manager",
        ),
    )
    mobile = _free_mobile(odoo_env)
    odoo_env["res.partner"].create({"name": "Someone Else On This Number", "phone": mobile})
    user = _user(odoo_env, "erp.workcontact.staff@test.local", ("base.group_user",))
    emp = odoo_env["hr.employee"].create({"name": "ERP User Employee", "user_id": user.id})
    assert emp.work_contact_id == user.partner_id
    emp.with_user(hr_officer).write({"work_phone": LANDLINE})
    assert user.partner_id.phone == LANDLINE
    emp.with_user(hr_officer).write({"work_phone": mobile})
    assert user.partner_id.phone == mobile
