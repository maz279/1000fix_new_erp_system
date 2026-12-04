# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
"""ERP readiness round 6 (SVC4 NEW-4): approvals routed to every DOFA tier
holder company-wide, not the record's branch.

A Head Office manager-key request went to 39 branch managers (every Tier-2
holder of the company): the engine preferred the record's unit by each
user's *computed* operating units (an operating-unit manager "sits" in
every unit), and with nobody at the unit it fell back to every same-tier
peer of every branch. Now the holders are those whose OWN units include the
record's unit; with none there the request goes to the next tier up
company-wide (a director), not another branch's manager, and the task says
so. Real role holders: Tier-2 branch managers of Head Office and Jashore,
a Tier-3 director, front-desk clerks.
"""

import itertools

import pytest
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox

from .test_a02_p0_m01 import FRONT_DESK, device, estimate, so_request, w  # noqa: F401

_SEQ = itertools.count(1)
T2 = ["cd_entity_config.group_dofa_tier_2", "cd_front_desk.group_fd_branch_manager"]


def _unit_user(env, login, units, groups):
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 %s %d" % (login, next(_SEQ)),
                "login": "r6keys.%s.%d@r6.test" % (login, next(_SEQ)),
                "group_ids": [(6, 0, ids)],
                "assigned_operating_unit_ids": [(6, 0, units.ids)],
                "default_operating_unit_id": units[:1].id,
            }
        )
    )


@pytest.fixture
def k(w):
    env = w.env
    entity = w.branch.entity_id
    units, branches = {}, {}
    for code in ("HO", "JSR", "NRL"):
        n = next(_SEQ)
        units[code] = env["operating.unit"].create(
            {
                "name": "R6 %s %d" % (code, n),
                "code": "R6%s%d" % (code, n),
                "company_id": env.company.id,
                "partner_id": env.company.partner_id.id,
            }
        )
        branches[code] = env["fix.branch"].create(
            {
                "name": "R6 %s branch %d" % (code, n),
                "code": "R6-%s-%d" % (code, n),
                "entity_id": entity.id,
                "operating_unit_id": units[code].id,
            }
        )
    w.units, w.branches = units, branches
    every = units["HO"] | units["JSR"] | units["NRL"]
    w.clerk_all = _unit_user(env, "clerk", every, [FRONT_DESK])
    w.ho_bm = _unit_user(env, "ho_bm", units["HO"], T2)
    w.jsr_bm = _unit_user(env, "jsr_bm", units["JSR"], T2)
    # an operating-unit manager "sits" in every unit by the computed field
    w.ou_manager_bm = _unit_user(
        env, "ou_mgr_bm", units["JSR"], [*T2, "operating_unit.group_manager_operating_unit"]
    )
    w.director = _unit_user(env, "director", units["HO"], ["cd_entity_config.group_dofa_tier_3"])
    return w


def _key(k, branch_code):
    o = (
        k.env["fix.service.order"]
        .with_user(k.clerk_all)
        .create(
            {
                "device_id": device(k).id,
                "customer_id": k.customer.id,
                "branch_id": k.branches[branch_code].id,
                "service_type": "walk_in",
                "order_category": "standard",
                "fault_description": "R6 manager key",
            }
        )
    )
    est = estimate(k, o, 30000, user=k.clerk_all)
    est.action_send()
    k.env["fix.estimate"].browse(est.id).write({"customer_approval_ref": "portal-OTP"})
    est.with_user(k.clerk_all).action_request_manager_key("30k board repair")
    req = so_request(k, "manager_key", est)
    return est, req, req.approval_request_id.task_ids.mapped("assigned_user_id")


def test_a_jashore_branch_manager_gets_no_head_office_key(k):
    est, req, assignees = _key(k, "HO")
    assert k.ho_bm in assignees
    assert k.jsr_bm not in assignees and k.ou_manager_bm not in assignees
    assert k.director not in assignees
    approve_via_inbox(req, k.ho_bm, requester=k.clerk_all)
    assert est.manager_approval_uid == k.ho_bm


def test_the_jashore_key_goes_to_the_jashore_manager(k):
    _est, _req, assignees = _key(k, "JSR")
    assert k.jsr_bm in assignees and k.ho_bm not in assignees


def test_no_tier2_at_the_branch_goes_to_a_director_and_the_task_says_so(k):
    _est, req, assignees = _key(k, "NRL")
    assert assignees == k.director, assignees.mapped("name")
    task = req.approval_request_id.task_ids
    assert any("routed beyond the unit" in (m.body or "") for m in task.message_ids)
