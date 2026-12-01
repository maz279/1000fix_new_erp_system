# ERP readiness round 2 (1 Dec 2026), N6: the Bangladesh Statutory Workforce
# Master standard (AGENTS.md) asks every employee master for the emergency
# next-of-kin's relation and address as `emergency_relation` and
# `emergency_address`. They are aliases of the Emergency tab's
# emergency_contact_relation / emergency_contact_address: one stored value,
# readable and writable under either name, with the address kept to HR.
import pytest
from odoo.exceptions import AccessError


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


def test_the_statutory_emergency_relation_and_address_are_on_the_master(odoo_env):
    hro = _user(
        odoo_env,
        "ppl2.emergency.hro@test.local",
        ("base.group_user", "cd_hr_core.group_hr_officer", "hr.group_hr_user"),
    )
    Employee = odoo_env["hr.employee"].with_user(hro)
    emp = Employee.create(
        {
            "name": "PPL2 Emergency Master",
            "emergency_contact": "Rahima Begum",
            "emergency_phone": "01711000222",
            "emergency_relation": "mother",
            "emergency_address": "House 12, Road 4, Dhanmondi, Dhaka",
        }
    )
    # written under the statutory names, held once in the Emergency tab fields
    assert emp.emergency_contact_relation == "mother"
    assert emp.emergency_contact_address == "House 12, Road 4, Dhanmondi, Dhaka"
    # and the tab's own edits read back under the statutory names
    emp.write({"emergency_contact_relation": "spouse", "emergency_contact_address": "Mirpur 10"})
    emp.invalidate_recordset()
    assert (emp.emergency_relation, emp.emergency_address) == ("spouse", "Mirpur 10")
    fields_ = Employee.fields_get(["emergency_relation", "emergency_address"])
    assert set(fields_) == {"emergency_relation", "emergency_address"}


def test_the_emergency_address_stays_with_hr(odoo_env):
    plain = _user(odoo_env, "ppl2.emergency.plain@test.local", ("base.group_user",))
    emp = (
        odoo_env["hr.employee"]
        .sudo()
        .create({"name": "PPL2 Emergency Private", "emergency_address": "Uttara"})
    )
    with pytest.raises(AccessError):
        odoo_env["hr.employee"].with_user(plain).browse(emp.id).read(["emergency_address"])
