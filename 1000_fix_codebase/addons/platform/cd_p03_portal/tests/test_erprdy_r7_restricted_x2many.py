"""ERP readiness round 7 (PLAT5-4, P3): round 6 made a many2one picker of an
unreadable register "restricted" instead of failing the form - but a
many2many / one2many list of such a register still failed the WHOLE form:
M22 learning path id 2 returned "Failed to read field
fix.learning.path.requirement_ids" (fix.role.competency) for abm /
ahmed.zubair / ashish. A child grid or x2many field of a register the
caller's role may not read is now served empty and marked restricted."""

from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api

ZUBAIR = (
    "cd_entity_config.group_dofa_tier_3",
    "cd_facility.group_branch_operations_lead",
    "cd_facility.group_facility_manager",
    "cd_facility.group_operations_director",
    "cd_rbac_ext.group_fix_portal_user",
    "cd_rbac_ext.group_ws_administration",
    "cd_requisition.group_fix_procurement_approver",
    "cd_vendor_portal.group_fix_supplier_approver",
)
PATH_FIELDS = ["name", "target_role", "position_ids", "competency_ids", "course_ids", "min_level"]
GRID = {
    "field": "requirement_ids",
    "fields": [{"name": n} for n in ("competency_id", "min_level", "mandatory", "effective_from")],
}


class FakeRequest:
    def __init__(self, env):
        self.env = env


@pytest.fixture
def p(odoo_env):
    env = odoo_env
    if "fix.role.competency" not in env:
        pytest.skip("cd_competency is not installed")
    x = type("P", (), {})()
    x.env = env
    ids = [env.ref("base.group_user").id]
    ids += [g.id for g in (env.ref(n, raise_if_not_found=False) for n in ZUBAIR) if g]
    x.zubair = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create({"name": "R7 Zubair", "login": "r7.zubair@r7.test", "group_ids": [(6, 0, ids)]})
    )
    comp = env["fix.competency"].sudo().create({"name": "R7 Soldering", "code": "R7SOL"})
    x.path = env["fix.learning.path"].sudo().create({"name": "R7 Bench path"})
    level = env["fix.role.competency"]._fields["min_level"].get_values(env)[0]
    env["fix.role.competency"].sudo().create(
        {"path_id": x.path.id, "competency_id": comp.id, "min_level": level}
    )
    return x


def _form(p, user):
    p.env.invalidate_all()  # as on a fresh HTTP request: nothing read in sudo is cached
    with mock.patch.object(api, "request", FakeRequest(p.env(user=user.id))):
        return api.P03GenericApiController().model_form(
            model="fix.learning.path",
            fields=[{"name": n} for n in PATH_FIELDS],
            record_id=p.path.id,
            grids=[GRID],
        )


def test_an_unreadable_child_grid_is_restricted_not_a_failed_form(p):
    uenv = p.env(user=p.zubair.id)
    assert uenv["fix.learning.path"].has_access("read")
    assert not uenv["fix.role.competency"].has_access("read")
    res = _form(p, p.zubair)
    assert "error" not in res, res.get("error")
    grid = res["grids"]["requirement_ids"]
    assert grid["rows"] == [] and grid["restricted"] is True
    assert res["record"]["name"] == "R7 Bench path"


def test_a_reader_of_the_register_still_gets_the_rows(p):
    res = _form(p, p.env.user)
    grid = res["grids"]["requirement_ids"]
    assert len(grid["rows"]) == 1 and not grid.get("restricted")
