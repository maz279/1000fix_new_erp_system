# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
"""ERP readiness round 7 (SVC5-1, P2 approval control): on fix_real every
user is assigned the head-office unit ("Main Operating Unit") besides their
own branch, so round 6's "the holder's assigned units include the record's
unit" sent a Head Office manager key to 39 branch managers, and a Jashore
manager decided it.

Now a holder sits at a unit when it is their DEFAULT unit; only when no
holder's default is the record's unit do the holders who have it among their
assigned units count - the head-office unit only for head-office staff; then
the higher-tier company-wide fallback (with the note). Real role holders:
Tier-2 branch managers of Head Office, Jashore and Shewrapara (a farhan-like
manager), each assigned the head office too, and a Tier-3 director.
"""

import itertools

import pytest
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox

from .test_a02_p0_m01 import FRONT_DESK, device, estimate, so_request, w  # noqa: F401

_SEQ = itertools.count(1)
T2 = ["cd_entity_config.group_dofa_tier_2", "cd_front_desk.group_fd_branch_manager"]


def _unit_user(env, login, default, assigned, groups):
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 %s %d" % (login, next(_SEQ)),
                "login": "r7keys.%s.%d@r7.test" % (login, next(_SEQ)),
                "group_ids": [(6, 0, ids)],
                "assigned_operating_unit_ids": [(6, 0, (assigned | default).ids)],
                "default_operating_unit_id": default.id,
            }
        )
    )


@pytest.fixture
def k(w):
    env = w.env
    entity = w.branch.entity_id
    units, branches = {}, {}
    for code in ("HO", "JSR", "SWP", "NRL"):
        n = next(_SEQ)
        units[code] = env["operating.unit"].create(
            {
                "name": "R7 %s %d" % (code, n),
                "code": "R7%s%d" % (code, n),
                "company_id": env.company.id,
                "partner_id": env.company.partner_id.id,
            }
        )
        branches[code] = env["fix.branch"].create(
            {
                "name": "R7 %s branch %d" % (code, n),
                "code": "R7-%s-%d" % (code, n),
                "entity_id": entity.id,
                "operating_unit_id": units[code].id,
            }
        )
    # the head office is the branch cd_gl_ext.default_branch_code names
    env["ir.config_parameter"].sudo().set_param(
        "cd_gl_ext.default_branch_code", branches["HO"].code
    )
    w.units, w.branches = units, branches
    ho = units["HO"]
    every = ho | units["JSR"] | units["SWP"] | units["NRL"]
    w.clerk_all = _unit_user(env, "clerk", ho, every, [FRONT_DESK])
    w.ho_bm = _unit_user(env, "ho_bm", ho, ho, T2)
    # every branch manager is also assigned the head office (real data)
    w.jsr_bm = _unit_user(env, "jsr_bm", units["JSR"], ho, T2)
    w.swp_bm = _unit_user(env, "farhan_swp_bm", units["SWP"], ho, T2)
    w.director = _unit_user(env, "director", ho, ho, ["cd_entity_config.group_dofa_tier_3"])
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
                "fault_description": "R7 manager key",
            }
        )
    )
    est = estimate(k, o, 30000, user=k.clerk_all)
    est.action_send()
    k.env["fix.estimate"].browse(est.id).write({"customer_approval_ref": "portal-OTP"})
    est.with_user(k.clerk_all).action_request_manager_key("30k board repair")
    req = so_request(k, "manager_key", est)
    return est, req, req.approval_request_id.task_ids.mapped("assigned_user_id")


def test_a_head_office_key_goes_only_to_head_office_staff(k):
    est, req, assignees = _key(k, "HO")
    assert k.ho_bm in assignees
    assert not (assignees & (k.jsr_bm | k.swp_bm | k.director)), assignees.mapped("name")
    approve_via_inbox(req, k.ho_bm, requester=k.clerk_all)
    assert est.manager_approval_uid == k.ho_bm


def test_the_shewrapara_key_goes_only_to_the_shewrapara_manager(k):
    _est, _req, assignees = _key(k, "SWP")
    assert assignees == k.swp_bm, assignees.mapped("name")


def test_with_no_head_office_manager_the_key_goes_up_not_to_the_branches(k):
    k.ho_bm.sudo().write(
        {
            "assigned_operating_unit_ids": [(6, 0, k.units["NRL"].ids)],
            "default_operating_unit_id": k.units["NRL"].id,
        }
    )
    _est, _req, assignees = _key(k, "HO")
    # the head-office director (Tier 3), never a branch's Tier-2 manager
    assert assignees == k.director, assignees.mapped("name")


def test_a_branch_with_no_manager_goes_to_a_director_and_the_task_says_so(k):
    _est, req, assignees = _key(k, "NRL")
    assert assignees == k.director, assignees.mapped("name")
    task = req.approval_request_id.task_ids
    assert any("routed beyond the unit" in (m.body or "") for m in task.message_ids)


def test_a_holder_assigned_a_branch_but_homed_elsewhere_decides_when_nobody_is_homed_there(k):
    """Second rank: a manager homed at Jashore who also covers Shewrapara
    decides the Shewrapara key when Shewrapara has no manager of its own."""
    k.swp_bm.sudo().write(
        {
            "assigned_operating_unit_ids": [(6, 0, k.units["NRL"].ids)],
            "default_operating_unit_id": k.units["NRL"].id,
        }
    )
    k.jsr_bm.sudo().write({"assigned_operating_unit_ids": [(4, k.units["SWP"].id)]})
    _est, _req, assignees = _key(k, "SWP")
    assert assignees == k.jsr_bm, assignees.mapped("name")
