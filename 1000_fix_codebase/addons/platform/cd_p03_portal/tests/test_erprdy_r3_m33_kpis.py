# ERP readiness round-3 journeys (2 Dec 2026), D7 (P3): the M33 KPI tiles
# were blank for everyone. kpis() read the party roles and quality scores
# outside its safe() wrapper, so one AccessError (a front-desk clerk reads
# no fix.party.quality) dropped the whole tile set. Each tile is now its own
# safe read: the unreadable one shows the placeholder, the others their value.
import pytest
from odoo.addons.cd_p03_portal.controllers.a03 import m33
from odoo.exceptions import AccessError


def _user(env, *xmlids):
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 M33 tiles",
                "login": "r3.m33.tiles@kpi.test",
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_one_unreadable_register_leaves_the_other_tiles(odoo_env):
    desk = _user(odoo_env, "cd_rbac_ext.group_ws_front_desk")
    env = odoo_env(user=desk.id)
    with pytest.raises(AccessError):
        env["fix.party.quality"].search_count([])
    out = m33.kpis(env)
    assert out["golden_coverage"] is None
    assert out["active_customers"] is not None and out["new_today"] is not None
