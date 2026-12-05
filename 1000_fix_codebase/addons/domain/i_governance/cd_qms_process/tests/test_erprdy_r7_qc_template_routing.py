"""ERP readiness round 7 (SETUP-3, P2): the QC template router read service
order fields that do not exist - order.category_id, order.brand,
order.repair_level - so a device-category template (the setup workbook's
"QC Release Check - Air Conditioner", "- Refrigerator", ...) was never
selected, and an order without a device raised on order.brand. It now reads
the device's type (its model's) for the category, the device's brand, and
the order's workshop jobs for the repair level.

Gates are retired in this transaction: an active gate's mandatory checklist
still comes first (ERP readiness D2), so device templates route at a
checkpoint no gate holds."""

import itertools

import pytest
from odoo import Command

_SEQ = itertools.count(1)


@pytest.fixture
def r(odoo_env):
    env = odoo_env
    env["fix.qms.gate"].search([("state", "=", "active")])._guarded().write({"state": "retired"})
    # the database's own published bench templates are not under test
    env["fix.qms.checklist"].search(
        [("state", "=", "published"), ("checklist_type", "in", ("qc", "handover"))]
    ).sudo().write({"state": "retired"})
    x = type("R", (), {})()
    x.env = env
    n = next(_SEQ)
    x.brand = env["fix.brand"].create({"name": "R7Samsung%d" % n, "code": "R7S%d" % n})
    x.other_brand = env["fix.brand"].create({"name": "R7Lenovo%d" % n, "code": "R7L%d" % n})
    x.customer = env["res.partner"].create({"name": "R7 QC Customer", "phone": "01711%06d" % n})
    ou = env["operating.unit"].create(
        {
            "name": "R7 QC OU %d" % n,
            "code": "R7QC%d" % n,
            "company_id": env.company.id,
            "partner_id": env.company.partner_id.id,
        }
    )
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create({"code": "R7QCE%d" % n, "legal_name": "R7 QC Entity", "company_id": env.company.id})
    x.branch = env["fix.branch"].create(
        {
            "name": "R7 QC Branch %d" % n,
            "code": "R7QCB%d" % n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )

    def template(name, **applies):
        t = env["fix.qms.checklist"].create(
            {
                "name": name,
                "checklist_type": "qc",
                "item_ids": [
                    Command.create({"name": "%s check" % name, "response_type": "pass_fail"})
                ],
                **applies,
            }
        )
        t.action_publish()
        return t

    def order(device_type, brand):
        model = env["fix.device.model"].create(
            {
                "name": "R7 %s %d" % (device_type, next(_SEQ)),
                "brand_id": brand.id,
                "device_type": device_type,
            }
        )
        device = env["fix.device"].create(
            {
                "device_model_id": model.id,
                "owner_id": x.customer.id,
                "serial_number": "R7-QC-%d-%d" % (n, next(_SEQ)),
            }
        )
        return env["fix.service.order"].create(
            {
                "device_id": device.id,
                "customer_id": x.customer.id,
                "branch_id": x.branch.id,
                "service_type": "walk_in",
                "fault_description": "R7 QC routing",
            }
        )

    x.template, x.order = template, order
    x.Checklist = env["fix.qc.checklist"]
    return x


def test_a_smartphone_order_picks_the_smartphone_template_and_a_laptop_the_laptop_one(r):
    generic = r.template("R7 Generic bench check")
    phone_t = r.template("R7 QC Release Check - Smartphone", applies_device_category="Smartphone")
    laptop_t = r.template("R7 QC Release Check - Laptop", applies_device_category="laptop")
    phone = r.order("smartphone", r.brand)
    laptop = r.order("laptop", r.other_brand)
    tv = r.order("tv", r.brand)
    assert r.Checklist._m23_resolve_template(phone, "qc_pass") == phone_t
    assert r.Checklist._m23_resolve_template(laptop, "qc_pass") == laptop_t
    # no category template for a television: the generic one
    assert r.Checklist._m23_resolve_template(tv, "qc_pass") == generic


def test_the_label_of_an_appliance_type_matches_and_the_brand_narrows(r):
    ac_t = r.template(
        "R7 QC Release Check - Air Conditioner", applies_device_category="Air Conditioner"
    )
    ac_brand_t = r.template(
        "R7 QC Release Check - AC brand",
        applies_device_category="Air Conditioner",
        applies_brand=r.brand.name,
    )
    branded = r.order("appliance_ac", r.brand)
    other = r.order("appliance_ac", r.other_brand)
    # the brand-specific template matches more rules: it wins for its brand
    assert r.Checklist._m23_resolve_template(branded, "qc_pass") == ac_brand_t
    assert r.Checklist._m23_resolve_template(other, "qc_pass") == ac_t


def test_an_order_without_a_device_is_routed_without_raising(r):
    generic = r.template("R7 Generic only")
    r.template("R7 Branded", applies_brand=r.brand.name)
    bare = r.env["fix.service.order"].new({"customer_id": r.customer.id})
    assert r.Checklist._m23_resolve_template(bare, "qc_pass") == generic
