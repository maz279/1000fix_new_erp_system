"""ERP readiness round 6, P3 small items.

* A desk-registered device model was always typed "laptop": the intake
  form's device type is used (else a category / model-name mapping); laptop
  only when nothing says otherwise.
* The M49 asset take-on reconciliation raised a raw AccessError for a one-OU
  accountant (a batch spans every branch): its rows now count only the lines
  and entries of the caller's operating units.
"""

import itertools

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_service_order_api as so_api
from odoo.addons.cd_p03_portal.controllers.a08 import m49

_SEQ = itertools.count(1)


@pytest.mark.parametrize(
    ("device_type", "category", "model_name", "expected"),
    [
        ("smartphone", None, "Latitude 5420", "smartphone"),  # the form wins
        ("", "Washing Machine", "WM-8kg", "appliance_washer"),
        (None, None, "Galaxy A54", "smartphone"),
        ("", "", "Split AC 1.5 ton", "appliance_ac"),
        ("bogus", None, "XR-100", "laptop"),  # unknown: laptop
    ],
)
def test_the_intake_device_type_comes_from_the_form(
    odoo_env, device_type, category, model_name, expected
):
    assert so_api._intake_device_type(odoo_env, device_type, category, model_name) == expected


def test_the_takeon_reconciliation_serves_a_one_ou_accountant(odoo_env):
    env = odoo_env
    if "fix.asset.takeon.batch" not in env:
        pytest.skip("cd_fixed_asset_ext is not installed")
    company = env.company
    units = [
        env["operating.unit"].create(
            {
                "name": "R6 TKO OU %d" % next(_SEQ),
                "code": "R6TKO%d" % next(_SEQ),
                "company_id": company.id,
                "partner_id": company.partner_id.id,
            }
        )
        for _ in range(2)
    ]
    batch = (
        env["fix.asset.takeon.batch"]
        .sudo()
        .create({"import_ref": "R6-TKO-%d" % next(_SEQ), "takeon_date": "2026-10-31"})
    )
    Line = env["fix.asset.takeon.line"].sudo()
    for unit, cost in zip(units, (1000.0, 2500.0), strict=True):
        Line.create(
            {"batch_id": batch.id, "operating_unit_id": unit.id, "cost": cost, "state": "staged"}
        )
    # the batch's posted entry of the OTHER branch (what a one-OU accountant
    # may not read: the raw AccessError of the final finance journey)
    Move = env["account.move"].sudo()
    if "operating_unit_id" in Move._fields:
        journal = (
            env["account.journal"]
            .sudo()
            .search([("type", "=", "general"), ("company_id", "=", company.id)], limit=1)
        )
        other = Move.create(
            {"move_type": "entry", "journal_id": journal.id, "operating_unit_id": units[1].id}
        )
        batch.sudo().write({"move_ids": [(4, other.id)]})
    n = next(_SEQ)
    accountant = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 TKO Accountant %d" % n,
                "login": "r6.tko.%d@r6.test" % n,
                "group_ids": [
                    (
                        6,
                        0,
                        [env.ref("base.group_user").id, env.ref("account.group_account_user").id],
                    )
                ],
                "assigned_operating_unit_ids": [(6, 0, units[0].ids)],
                "default_operating_unit_id": units[0].id,
            }
        )
    )
    result = m49.asset_takeon_reconciliation(env(user=accountant.id))
    row = next(r for r in result["rows"] if r["batch"] == batch.name)
    assert row["rows"] == 1 and row["source_cost"] == 1000.0
    assert not row["entries"]
