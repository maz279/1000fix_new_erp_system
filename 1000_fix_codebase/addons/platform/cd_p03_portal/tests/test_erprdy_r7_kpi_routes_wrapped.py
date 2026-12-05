"""ERP readiness round 7 (SCM5-2, P2): `/p03/workflow/kpis` M63 raised
AccessError for finance managers (mainul / ashish): controllers/a11 built
`KPIS = {"M62": m62.kpis, "M63": m63.kpis}` at import, BEFORE
read_scope.install_resilient_kpis() wrapped `mod.kpis`, so the route called
the unwrapped function - and m63.kpis read ir.cron (an automation row's
coverage resolves its cron) in the caller's rights.

Now every area's KPI map resolves the module's function at call time (the
wrapped one), and m63.kpis resolves the catalogue's coverage as a system step
after the caller's role picked the rows."""

import importlib
import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import a11
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.addons.cd_p03_portal.models.fix_jml_event_permissions import AREAS

_SEQ = itertools.count(1)
ASHISH = (
    "account.group_account_invoice",
    "account.group_account_manager",
    "cd_workflow_engine.group_doa_administrator",
    "cd_entity_config.group_dofa_tier_4",
    "cd_metric_registry.group_data_governance_officer",
)
MAINUL = ("account.group_account_invoice", "account.group_account_manager")


class FakeRequest:
    def __init__(self, env):
        self.env = env


def _user(env, groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id]
    ids += [g.id for g in (env.ref(x, raise_if_not_found=False) for x in groups) if g]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {"name": "R7 KPI %d" % n, "login": "r7.kpi.%d@r7.test" % n, "group_ids": [(6, 0, ids)]}
        )
    )


def _resolved(pkg, code):
    """The callable an area's KPI map hands its route for `code`."""
    target = pkg.KPIS[code]
    return getattr(target, "kpis", target)


def test_every_area_kpi_map_resolves_the_wrapped_function():
    for area in AREAS:
        pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
        for code, mod in getattr(pkg, "MODULES", {}).items():
            if callable(getattr(mod, "kpis", None)):
                assert getattr(mod.kpis, read_scope._KPI_WRAPPED, False), (area, code)
        for code in getattr(pkg, "KPIS", {}) or {}:
            fn = _resolved(pkg, code)
            assert getattr(fn, read_scope._KPI_WRAPPED, False), (area, code, fn)


@pytest.mark.parametrize("groups", [ASHISH, MAINUL], ids=["ashish", "mainul"])
def test_a_finance_manager_gets_the_m63_tiles(odoo_env, groups):
    env = odoo_env
    if "fix.automation" not in env:
        pytest.skip("cd_workflow_engine is not installed")
    # a catalogue row executed by a cron (its coverage reads ir.cron.active)
    cron = env["ir.cron"].sudo().search([], limit=1)
    xmlid = cron.get_external_id().get(cron.id) if cron else None
    if not xmlid:
        pytest.skip("no cron with an XML id on this database")
    env["fix.automation"].create(
        {
            "code": "AUT-R7K",
            "trigger": "Nightly",
            "action": "R7 cron-executed automation",
            "engine": "odoo_cron",
            "engine_ref": "cron:%s" % xmlid,
            "implementation": "full",
        }
    )
    user = _user(env, groups)
    uenv = env(user=user.id)
    with mock.patch.object(a11, "request", FakeRequest(uenv)):
        res = a11.P03WorkflowApi().workflow_kpis(module="M63")
    if not read_scope.kpis_visible(uenv, "M63"):
        assert res == {}
        return
    tiles = res["M63"]
    assert "_withheld" not in tiles, tiles
    # the coverage tiles are counted (a system step), as for an administrator
    admin = a11.kpis(env, "M63")["M63"]
    for key in ("automations", "automations_partial", "automations_planned", "automations_broken"):
        assert tiles[key] == admin[key], key
