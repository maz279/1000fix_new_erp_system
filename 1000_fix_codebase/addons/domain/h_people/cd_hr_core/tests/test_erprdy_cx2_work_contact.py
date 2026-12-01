# ERP readiness round 2 (1 Dec 2026), N2: the HR path overwrote customer data.
#
# The round-2 journey (cx2 j1b 1d6) had an HR officer point an employee's
# work_contact_id at customer 17475 and then write the work phone and e-mail:
# the customer's phone and e-mail were overwritten. hr writes the work contact
# as superuser when the employee has no user, and the system-party context
# (which waives the D6 phone rule and the D1 duplicate check) was applied to
# whatever partner the field pointed at.
#
# Now the bypass and the sudo apply only to the employee's own internal work
# contact (the one hr created for it, or its own internal user's partner);
# pointing the work contact at any other party is refused; and a legacy link
# to another party is written under the caller's own rights (party ACL and
# party checks apply). Run as an HR officer; rolled back.
import random

import pytest
from odoo.exceptions import AccessError, UserError, ValidationError

REFUSED = (UserError, ValidationError, AccessError)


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
        number = "0176%07d" % random.randint(0, 9_999_999)
        if not Partner._fix_search_by_phone(number, include_internal=True):
            return number
    raise AssertionError("no free test mobile number")


@pytest.fixture
def hr_officer(odoo_env):
    return _user(
        odoo_env,
        "erp.cx2.hro@test.local",
        ("base.group_user", "cd_hr_core.group_hr_officer", "hr.group_hr_user"),
    )


@pytest.fixture
def customer(odoo_env):
    return odoo_env["res.partner"].create(
        {
            "name": "CX2 Customer AO Smith",
            "phone": _free_mobile(odoo_env),
            "email": "irfana@cx2-customer.test",
            "customer_rank": 1,
        }
    )


def test_n2_hr_created_work_contact_is_stamped_internal(odoo_env, hr_officer):
    emp = (
        odoo_env["hr.employee"]
        .with_user(hr_officer)
        .create({"name": "CX2 Technician Karim", "work_phone": _free_mobile(odoo_env)})
    )
    contact = emp.sudo().work_contact_id
    assert contact.fix_internal_work_contact
    assert emp.sudo()._fix_owns_work_contact()
    # the stamp is system-only: an HR officer cannot put it on a customer
    other = odoo_env["res.partner"].create({"name": "CX2 Someone"})
    with pytest.raises(REFUSED), odoo_env.cr.savepoint():
        other.with_user(hr_officer).write({"fix_internal_work_contact": True})
    assert not other.fix_internal_work_contact


def test_n2_hr_officer_cannot_point_a_work_contact_at_a_customer(odoo_env, hr_officer, customer):
    emp = (
        odoo_env["hr.employee"]
        .with_user(hr_officer)
        .create({"name": "CX2 Employee Repoint", "work_phone": _free_mobile(odoo_env)})
    )
    phone, email = customer.phone, customer.email
    with pytest.raises(UserError, match="not an employee work contact"), odoo_env.cr.savepoint():
        emp.with_user(hr_officer).write({"work_contact_id": customer.id})
    with pytest.raises(UserError, match="not an employee work contact"), odoo_env.cr.savepoint():
        odoo_env["hr.employee"].with_user(hr_officer).create(
            {"name": "CX2 Employee Born Pointed", "work_contact_id": customer.id}
        )
    # the j1b 1d6 sequence: repoint, then write the work phone and e-mail
    with pytest.raises(REFUSED), odoo_env.cr.savepoint():
        emp.with_user(hr_officer).write({"work_contact_id": customer.id})
        emp.with_user(hr_officer).write({"work_phone": "999", "work_email": "x@evil.invalid"})
    customer.invalidate_recordset()
    assert (customer.phone, customer.email) == (phone, email)
    assert emp.sudo().work_contact_id != customer


def test_n2_a_legacy_link_to_a_customer_is_not_written_with_privilege(
    odoo_env, hr_officer, customer
):
    """An employee (no user) already linked to a customer, e.g. by an import:
    the HR path no longer writes that party as superuser under the
    system-party context. The HR officer holds no Contact write right, so the
    work phone change is refused and the customer is untouched."""
    emp = odoo_env["hr.employee"].create({"name": "CX2 Legacy Linked"})
    emp.work_contact_id = customer  # superuser: a data load
    assert not emp.sudo()._fix_owns_work_contact()
    phone, email = customer.phone, customer.email
    with pytest.raises(REFUSED), odoo_env.cr.savepoint():
        emp.with_user(hr_officer).write({"work_phone": "999", "work_email": "x@evil.invalid"})
    customer.invalidate_recordset()
    assert (customer.phone, customer.email) == (phone, email)


def test_n2_a_legacy_link_meets_the_party_checks(odoo_env, customer):
    """Even an officer who may edit contacts writes a non-own work contact
    under the party rules: a landline on a person is refused (D6)."""
    officer = _user(
        odoo_env,
        "erp.cx2.hropm@test.local",
        (
            "base.group_user",
            "cd_hr_core.group_hr_officer",
            "hr.group_hr_user",
            "base.group_partner_manager",
        ),
    )
    emp = odoo_env["hr.employee"].create({"name": "CX2 Legacy Linked PM"})
    emp.work_contact_id = customer
    phone = customer.phone
    with pytest.raises(ValidationError, match="not a Bangladesh"), odoo_env.cr.savepoint():
        emp.with_user(officer).write({"work_phone": "02-9898989"})
    customer.invalidate_recordset()
    assert customer.phone == phone


def test_n2_own_work_contact_still_takes_a_landline(odoo_env, hr_officer):
    """The system path is kept for the employee's own contact (regression of
    the cx party rules: an office landline / shared switchboard)."""
    emp = odoo_env["hr.employee"].with_user(hr_officer).create({"name": "CX2 Own Contact"})
    emp.with_user(hr_officer).write({"work_phone": "02-9898989"})
    assert emp.sudo().work_contact_id.phone == "02-9898989"
