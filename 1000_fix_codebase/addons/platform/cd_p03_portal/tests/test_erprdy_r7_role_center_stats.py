"""ERP readiness round 7 (PLAT5-3, P2): the Role Center / M01 board
(`/p03/stats`) raised AccessError on fix.qc.checklist - the landing page
failed - for everyone who reads service orders but not QC checklists: the
contract officers (38 holders), the CX / loyalty officer, the party
registration admin. Every figure on the page is now read through the read
scope; a register the role may not read is None ("-")."""

import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_service_order_api as so_api

_SEQ = itertools.count(1)
BASAR = (
    "base.group_partner_manager",
    "cd_contract_core.group_contract_officer",
    "cd_quotation.group_quotation_user",
    "cd_rbac_ext.group_fix_portal_user",
    "cd_rbac_ext.group_ws_party_master",
)
FAISAL = (*BASAR, "cd_cx_feedback.group_cx_officer", "cd_loyalty.group_loyalty_officer")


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
            {"name": "R7 RC %d" % n, "login": "r7.rc.%d@r7.test" % n, "group_ids": [(6, 0, ids)]}
        )
    )


def _stats(env):
    with mock.patch.object(so_api, "request", FakeRequest(env)):
        return so_api.P03ServiceOrderApiController().stats()


@pytest.mark.parametrize("groups", [BASAR, FAISAL], ids=["basar", "faisal"])
def test_the_role_center_loads_for_service_readers_outside_qc(odoo_env, groups):
    env = odoo_env
    uenv = env(user=_user(env, groups).id)
    if not uenv["fix.service.order"].has_access("read"):
        pytest.skip("this role set reads no service order on this database")
    assert not uenv["fix.qc.checklist"].has_access("read")
    stats = _stats(uenv)
    assert stats["open_orders"] is not None  # the service figures are served
    assert stats["first_time_fix"] is None  # the QC figure is withheld
    for key in ("unassigned_wos", "awaiting_approval", "sla_at_risk"):
        assert key in stats["worklist"]


def test_an_administrator_still_gets_every_figure(odoo_env):
    stats = _stats(odoo_env)
    assert stats["revenue_mtd"] is not None
    assert stats["worklist"]["unassigned_wos"] is not None
