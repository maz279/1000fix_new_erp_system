"""ERP readiness round 7 (PLAT5-2, P2): two more KPI routes escaped the
round-6 resilient wrapper. controllers/a12 built its KPIS map from the
unwrapped functions at import (like a11), and `/p03/ml/kpis` called
m26._ml_kpis - never wrapped, reading fix.ml.inference.run unguarded - so a
branch manager (abm.muntakim-like) or a finance manager (ashish-like) got an
AccessError instead of tiles. Now the a12 map resolves the wrapped function
at call time, and M26's tiles are `m26.kpis` (wrapped), each register read
through read_scope ("—" for an unreadable one)."""

import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import a12
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.addons.cd_p03_portal.controllers.a11 import m26

_SEQ = itertools.count(1)
ABM = (
    "cd_entity_config.group_dofa_tier_2",
    "cd_facility.group_branch_operations_lead",
    "cd_facility.group_facility_manager",
    "cd_front_desk.group_fd_branch_manager",
    "cd_quotation.group_quotation_manager",
    "cd_wms_structure.group_inventory_approver_branch",
)
ASHISH = (
    "account.group_account_manager",
    "cd_workflow_engine.group_doa_administrator",
    "cd_entity_config.group_dofa_tier_4",
    "cd_metric_registry.group_data_governance_officer",
    "cd_ml_services.group_ml_reviewer",
    "cd_bi_reporting.group_bi_finance",
)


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
            {"name": "R7 ML %d" % n, "login": "r7.ml.%d@r7.test" % n, "group_ids": [(6, 0, ids)]}
        )
    )


def test_the_ml_and_platform_kpi_functions_are_the_wrapped_ones():
    assert getattr(m26.kpis, read_scope._KPI_WRAPPED, False)
    for code in a12.KPIS:
        target = a12.KPIS[code]
        fn = getattr(target, "kpis", target)
        assert getattr(fn, read_scope._KPI_WRAPPED, False), code


@pytest.mark.parametrize("groups", [ABM, ASHISH], ids=["abm", "ashish"])
def test_ml_and_platform_kpis_never_raise_for_real_role_holders(odoo_env, groups):
    env = odoo_env
    uenv = env(user=_user(env, groups).id)
    with mock.patch.object(m26, "request", FakeRequest(uenv)):
        ml = m26.P03MlApi().ml_kpis()
    assert isinstance(ml, dict)
    if ml:
        tiles = ml["M26"]
        if not uenv["fix.ml.inference.run"].has_access("read"):
            # an unreadable register is withheld, never an error
            assert tiles.get("runs_7d") is None or "_withheld" in tiles
    with mock.patch.object(a12, "request", FakeRequest(uenv)):
        platform = a12.P03PlatformApi().platform_kpis()
    assert isinstance(platform, dict)


def test_an_unreadable_inference_register_withholds_only_its_tiles(odoo_env):
    env = odoo_env
    uenv = env(user=_user(env, ABM).id)
    if uenv["fix.ml.inference.run"].has_access("read"):
        pytest.skip("this role reads the inference runs")
    tiles = m26.kpis(uenv)
    assert "_withheld" not in tiles
    assert tiles["runs_7d"] is None and tiles["override_rate"] is None
