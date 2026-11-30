# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), stream cx, D5: an opportunity whose
# customer Finance has put on credit hold (fix.credit.profile, M20) must not
# convert into a service order. The conversion read party_status only.
import pytest
from odoo.addons.cd_crm_ext.tests.test_crm_conversion import (  # noqa: F401
    _lead,
    _won,
    branch,
    env,
    phone_model,
)
from odoo.exceptions import ValidationError


def _customer_with_device(env, branch, phone_model, name):
    customer = env["res.partner"].create({"name": name})
    env["fix.device"].create(
        {
            "device_model_id": phone_model.id,
            "owner_id": customer.id,
            "serial_number": "SN-%s" % name.replace(" ", "-"),
            "branch_id": branch.id,
        }
    )
    return customer


def test_d5_credit_held_customer_does_not_convert(env, branch, phone_model):
    customer = _customer_with_device(env, branch, phone_model, "D5 Held Customer")
    profile = env["fix.credit.profile"].create({"customer_id": customer.id})
    profile.action_toggle_hold(reason="90 days overdue")
    assert customer.party_status != "credit_hold"  # the party status does not mirror it
    lead = _won(_lead(env, customer))
    with pytest.raises(ValidationError, match="credit hold"):
        lead.action_convert_to_service_order()
    assert not lead.converted_service_order_id
    # once Finance releases the hold the deal converts
    profile.action_toggle_hold()
    lead.action_convert_to_service_order()
    assert lead.converted_service_order_id


def test_d5_hold_on_the_company_binds_its_contact(env, branch, phone_model):
    company = env["res.partner"].create({"name": "D5 Held Ltd", "is_company": True})
    contact = _customer_with_device(env, branch, phone_model, "D5 Held Contact")
    contact.parent_id = company
    profile = env["fix.credit.profile"].create({"customer_id": company.id})
    profile.action_toggle_hold(reason="dishonoured cheque")
    lead = _won(_lead(env, contact))
    with pytest.raises(ValidationError, match="credit hold"):
        lead.action_convert_to_service_order()


def test_d5_a_seller_is_told_of_the_hold_without_reading_credit(env, branch, phone_model):
    customer = _customer_with_device(env, branch, phone_model, "D5 Seller View")
    profile = env["fix.credit.profile"].create({"customer_id": customer.id})
    profile.action_toggle_hold(reason="over limit")
    seller = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "D5 Seller",
                "login": "d5-seller@erprdy.invalid",
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            env.ref("base.group_user").id,
                            env.ref("sales_team.group_sale_salesman").id,
                        ],
                    )
                ],
            }
        )
    )
    lead = _lead(env, customer).with_user(seller)
    assert not seller.has_group("account.group_account_invoice")
    assert lead._fix_credit_hold_profile().hold_reason == "over limit"
