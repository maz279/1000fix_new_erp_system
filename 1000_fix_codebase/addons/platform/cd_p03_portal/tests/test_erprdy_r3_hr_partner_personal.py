# ERP readiness round-3 journeys (2 Dec 2026), CX3-6 (P3, owner decision 2).
#
# hr.group_hr_user was a personal-field reader: an HR officer read every
# customer's phone, e-mail and address. HR keeps the employees' work
# contacts (the partner hr keeps an employee's work phone / e-mail on, and an
# employee's own user partner) and reads no customer's personal fields.
# Marketing keeps its reading (the DND scrub) - unchanged.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_int5_partner_personal import (  # noqa: F401
    PERSONAL,
    _user,
    w,
)
from odoo.exceptions import AccessError


def test_hr_reads_the_employees_work_contacts_not_the_customers(w):
    env = w.env
    hr = _user(env, "HR officer", "hr.group_hr_user")
    staff = _user(env, "Staff member")
    employee = env["hr.employee"].create(
        {
            "name": "R3 HR employee",
            "user_id": staff.id,
            "work_email": "r3.hr.employee@1000fix.test",
            "work_phone": "01711005599",
        }
    )
    contact = employee.work_contact_id
    assert contact
    # the employee's work contact: HR reads it (and the employee form's
    # work phone / e-mail, computed from it)
    values = contact.with_user(hr).read(["phone", "email"])[0]
    assert (values["phone"], values["email"]) == ("01711005599", "r3.hr.employee@1000fix.test")
    assert employee.with_user(hr).work_phone == "01711005599"
    assert staff.partner_id.with_user(hr).read(["email"])
    # a customer's personal fields are not HR's
    for fname in PERSONAL:
        with pytest.raises(AccessError):
            w.customer.with_user(hr).read([fname])
    with pytest.raises(AccessError):
        (contact | w.customer).with_user(hr).read(["phone"])


def test_marketing_still_reads_them_for_the_dnd_scrub(w):
    officer = _user(w.env, "Marketing", "cd_campaign.group_marketing_officer")
    assert w.customer.with_user(officer).read(["phone"])[0]["phone"] == "01711005501"
