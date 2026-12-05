"""ERP readiness round 7 (SVC5-3, P3): the M09 warranty KPIs logged an ERROR
traceback ("M09 KPIs failed") on every page load for every role outside
warranty claims - the tiles blanked correctly, but the log filled with false
alarms. A role that may not read the claims (or the appeals) now gets its
tiles withheld through the read scope, and nothing is logged at ERROR."""

import logging

from odoo.addons.cd_p03_portal.controllers.a04 import m09


def test_a_role_outside_warranty_claims_gets_blank_tiles_and_no_error(odoo_env, caplog):
    env = odoo_env
    clerk = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 M09 outsider",
                "login": "r7.m09.outsider@r7.test",
                "group_ids": [(6, 0, [env.ref("base.group_user").id])],
            }
        )
    )
    uenv = env(user=clerk.id)
    assert not uenv["fix.warranty.claim"].has_access("read")
    with caplog.at_level(logging.DEBUG, logger=m09._logger.name):
        tiles = m09.kpis(uenv)
    assert set(tiles.values()) == {None}
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not errors, [r.getMessage() for r in errors]


def test_a_claims_reader_still_gets_figures(odoo_env):
    tiles = m09.kpis(odoo_env)
    assert tiles["claims_submitted_mtd"] is not None
    assert tiles["appeals_open"] is not None
