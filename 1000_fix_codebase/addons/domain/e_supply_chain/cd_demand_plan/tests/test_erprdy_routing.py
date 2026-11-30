# ERP readiness wave (30 Nov 2026): the M43 approvals are routed M63 requests
# (owner decision 4) and the demand records are read by the roles that work
# them (owner decision 2). Every step runs as a role user.
from __future__ import annotations

from datetime import date

import pytest
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import AccessError, UserError

CFO = "cd_entity_config.group_dofa_tier_4"
APPROVER = "cd_demand_plan.group_fix_demand_approver"

DEMAND_MODELS = (
    "fix.demand.plan",
    "fix.demand.forecast",
    "fix.demand.segment",
    "fix.demand.policy",
    "fix.demand.review",
    "fix.demand.rebalance",
    "fix.demand.scenario",
    "fix.demand.adjustment",
    "fix.demand.driver",
    "fix.demand.service.target",
    "fix.demand.lead.time",
    "fix.demand.npi",
    "fix.demand.eol",
    "fix.demand.van.par",
    "fix.demand.network.policy",
)


def _npi(m43):
    return (
        m43.env["fix.demand.npi"]
        .with_user(m43.planner)
        .create(
            {
                "product_id": m43.prod.id,
                "analogy_part_id": m43.part.id,
                "recommended_initial_qty": 5,
                "rationale": "Launch stock from the analogy part",
            }
        )
    )


def test_forecast_is_decided_in_the_inbox_and_never_by_its_preparer(m43):
    fc = m43.forecast(10, state="draft")
    # approver2 edits an input: they become a preparer of what is approved
    fc.with_user(m43.approver2).write({"override_qty": 12})
    with pytest.raises(UserError, match="approver's inbox"):
        fc.with_user(m43.approver).action_approve()
    fc.with_user(m43.planner).action_request_approval()
    routed = assigned(fc)
    assert m43.approver in routed
    assert m43.approver2 not in routed and m43.planner not in routed
    approve_via_inbox(fc, m43.approver)
    assert fc.state == "approved" and fc.approval_state == "approved"
    assert fc.approved_by_id == m43.approver


def test_last_time_buy_above_the_threshold_takes_two_inbox_keys(m43):
    cfo = m43.user("cfo", [CFO])
    eol = (
        m43.env["fix.demand.eol"]
        .with_user(m43.planner)
        .create(
            {
                "part_id": m43.part.id,
                "run_down_start": date.today(),
                "projected_remaining_demand": 600,
                "last_time_buy_qty": 600,  # 600 x BDT 1,000 > the BDT 500,000 CFO threshold
                "rationale": "Model end of life; covers the installed base",
            }
        )
    )
    assert eol.needs_cfo
    approve_via_inbox(eol, m43.approver, requester=m43.planner)
    # the first key opened the CFO request: routed at Tier 4, never to the first approver
    assert eol.state == "cfo" and eol.approval_state == "pending"
    assert eol.approval_request_id.tier == "tier_4"
    assert cfo in assigned(eol) and m43.approver not in assigned(eol)
    with pytest.raises(UserError, match="approver's inbox"):
        eol.with_user(cfo).action_approve_cfo()
    approve_via_inbox(eol, cfo)
    assert eol.state == "approved" and eol.cfo_approved_by_id == cfo
    assert eol.approved_by_id == m43.approver


def test_an_inbox_rejection_rejects_the_recommendation(m43):
    npi = _npi(m43)
    npi.with_user(m43.planner).action_request_approval()
    # the record's own reject would leave the request open beside it
    with pytest.raises(UserError, match="inbox"):
        npi.with_user(m43.approver).action_reject()
    inbox_task(npi, m43.approver).with_user(m43.approver).action_reject(comment="No analogy data")
    assert npi.state == "rejected" and npi.approval_state == "rejected"


def test_changing_the_inputs_voids_the_pending_request(m43):
    pol = (
        m43.env["fix.demand.network.policy"]
        .with_user(m43.planner)
        .create({"part_id": m43.part.id, "rationale": "Central only"})
    )
    pol.with_user(m43.planner).action_request_approval()
    request = pol.approval_request_id
    pol.with_user(m43.planner).write({"van_stock": True})
    assert pol.approval_state == "none" and request.state == "voided"
    assert not inbox_task(pol, m43.approver)


def test_rebalance_request_carries_the_stock_value(m43):
    m43.stock(10, loc=m43.loc)
    reb = (
        m43.env["fix.demand.rebalance"]
        .with_user(m43.planner)
        .create(
            {
                "product_id": m43.prod.id,
                "part_id": m43.part.id,
                "source_location_id": m43.loc.id,
                "target_location_id": m43.loc2.id,
                "qty": 3,
                "transfer_cost": 100,
                "benefit_value": 900,
                "benefit_basis": "Avoided emergency buy",
            }
        )
    )
    reb.with_user(m43.planner).action_request_approval()
    assert reb.approval_request_id.amount == pytest.approx(3000.0)
    approve_via_inbox(reb, m43.approver)
    assert reb.state == "approved" and reb.transfer_id


@pytest.mark.parametrize("model", DEMAND_MODELS)
def test_a_plain_employee_reads_no_demand_record(m43, model):
    """Owner decision 2: the demand records are read by the planners and
    approvers who work them, not by every employee."""
    with pytest.raises(AccessError):
        m43.env[model].with_user(m43.clerk).check_access("read")
    for user in (m43.planner, m43.approver):
        m43.env[model].with_user(user).check_access("read")
