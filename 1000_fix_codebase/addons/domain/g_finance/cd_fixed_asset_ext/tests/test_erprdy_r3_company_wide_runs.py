"""ERP readiness round-3 journeys (2 Dec 2026), RH-1 code side (P2, finance).

The company's monthly depreciation run (M49) charged only the running
accountant's operating unit(s) and still reported "N asset(s) charged" as
if it were complete (8 of 23 due assets on the copy: the finance users hold
only OU1). The M49 dual book showed 664 of 1,130 assets for the same reason,
and the M19 legacy AR control reconciliation crashed on the branch rule for
accountants and finance managers. A company-wide run covers every due asset
of the company and posts each on its own branch, after the caller's role
check; the dual book is company-wide for the finance roles; the legacy AR
control report gives them the company figure and anyone else a clean
refusal. The OU assignment of the real finance users is data (the owner's).
"""

# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
from datetime import date

import pytest
from odoo.addons.cd_fixed_asset_ext.tests.test_a08_m49_controls import (  # noqa: F401
    ACC,
    MGR,
    c,
    seam_asset,
)
from odoo.addons.cd_p03_portal.controllers.a08 import m19, m49
from odoo.exceptions import AccessError


def _one_unit_user(c, login, group):
    env = c.env
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": "%s-%s" % (login, c.co.id),
                "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref(group).id])],
                "company_id": c.co.id,
                "company_ids": [(6, 0, c.co.ids)],
                "assigned_operating_unit_ids": [(6, 0, c.ou.ids)],
                "default_operating_unit_id": c.ou.id,
            }
        )
    )


def test_a_company_run_charges_every_due_asset_not_only_the_callers_unit(c):
    mine = seam_asset(c)
    other = seam_asset(c, operating_unit_id=c.ou2.id)
    accountant = _one_unit_user(c, "r3_rh1_acc", ACC)
    run = c.as_(accountant)["fix.asset.depreciation.run"].create(
        {"period_start": date(2026, 3, 1), "book": "book"}
    )
    run.action_compute()
    run.invalidate_recordset()
    charged = run.sudo().line_ids.mapped("asset_id")
    assert mine in charged and other in charged, run.sudo().note
    assert "2 asset(s) charged" in run.sudo().note
    run.action_post()
    moves = run.sudo().move_ids
    assert run.sudo().state == "posted" and moves
    labels = " ".join(moves.line_ids.mapped("name"))
    assert c.ou.name in labels and c.ou2.name in labels  # each asset on its own branch


def test_the_dual_book_is_company_wide_for_finance(c):
    mine = seam_asset(c)
    other = seam_asset(c, operating_unit_id=c.ou2.id)
    for group in (ACC, MGR):
        user = _one_unit_user(c, "r3_rh1_db_%s" % group.split("_")[-1], group)
        pack = m49.dual_book(c.as_(user), date_from="2026-01-01", date_to="2026-12-31")
        names = " ".join(row["asset"] for row in pack["rows"])
        assert mine.name in names and str(other.code or other.name) in names


def test_the_legacy_ar_control_report_refuses_cleanly_outside_finance(c):
    plain = _one_unit_user(c, "r3_rh1_plain", "cd_entity_config.group_dofa_tier_1")
    with pytest.raises(AccessError, match="company-wide finance report"):
        m19.legacy_ar_control(c.as_(plain))
    manager = _one_unit_user(c, "r3_rh1_fm", MGR)
    pack = m19.legacy_ar_control(c.as_(manager))
    assert "rows" in pack
