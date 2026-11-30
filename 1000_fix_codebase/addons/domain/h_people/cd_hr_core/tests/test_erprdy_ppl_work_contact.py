# ERP readiness (cx party rules): an employee whose work phone is an office
# landline still saves. The party master refuses a non-mobile or duplicate
# phone unless the `fix_skip_party_dedup` flag is set; the work contact is a
# system record created with that flag. The cx check itself lives on another
# branch, so it is stood in here exactly as the lead specified it.
import re
from unittest import mock

import pytest
from odoo.exceptions import ValidationError

BD_MOBILE = re.compile(r"^01[3-9]\d{8}$")


def _party_check(original):
    def create(self, vals_list):
        if not self.env.context.get("fix_skip_party_dedup"):
            for vals in vals_list if isinstance(vals_list, list) else [vals_list]:
                phone = re.sub(r"\D", "", vals.get("phone") or "")
                if phone.startswith("880"):
                    phone = "0" + phone[3:]
                if phone and not BD_MOBILE.match(phone):
                    raise ValidationError("Stand-in cx rule: %s is not a BD mobile." % phone)
        return original(self, vals_list)

    return create


@pytest.fixture
def hr_officer(odoo_env):
    groups = [odoo_env.ref(x).id for x in ("base.group_user", "cd_hr_core.group_hr_officer")]
    if odoo_env.ref("hr.group_hr_user", raise_if_not_found=False):
        groups.append(odoo_env.ref("hr.group_hr_user").id)
    return (
        odoo_env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ERP work contact HR officer",
                "login": "erp.workcontact.hro@test.local",
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_an_employee_with_a_landline_work_phone_still_saves(odoo_env, hr_officer):
    Partner = type(odoo_env["res.partner"])
    with mock.patch.object(Partner, "create", _party_check(Partner.create)):
        # the stand-in rule refuses a landline party created the ordinary way
        with pytest.raises(ValidationError, match="not a BD mobile"), odoo_env.cr.savepoint():
            odoo_env["res.partner"].create({"name": "Switchboard", "phone": "02-9898989"})
        emp = (
            odoo_env["hr.employee"]
            .with_user(hr_officer)
            .create({"name": "ERP Landline Employee", "work_phone": "02-9898989"})
        )
        # and a second employee on the same shared switchboard number
        emp2 = (
            odoo_env["hr.employee"]
            .with_user(hr_officer)
            .create({"name": "ERP Switchboard Colleague", "work_phone": "02-9898989"})
        )
    for e in (emp, emp2):
        contact = e.sudo().work_contact_id
        assert contact and contact.phone == "02-9898989"
