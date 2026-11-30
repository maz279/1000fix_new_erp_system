# ruff: noqa: F811 (the m fixture is imported, and named as test parameters)
# ERP readiness wave (30 Nov 2026), owner decision 4: the M14 grid price, the
# valuation override and the parts-only write-off were approved by pressing
# Approve on the record. Each is now a routed M63 request: the override and the
# write-off tiered on their amount (the XC-24 ladder already in the module),
# decided from the inbox by a holder of the role AND the tier, never the maker.
from odoo.addons.cd_tradein.models.fix_tradein_ops import _ladder_tier
from odoo.addons.cd_tradein.tests.test_a05_m14_controls import (  # noqa: F401
    _user,
    graded,
    m,
    refused,
    request,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)

VM = "cd_tradein.group_tradein_valuation_manager"
WO = "cd_tradein.group_refurb_writeoff_approver"
T1 = "cd_entity_config.group_dofa_tier_1"
T3 = "cd_entity_config.group_dofa_tier_3"


def test_the_ladder_maps_amounts_to_engine_tiers():
    assert _ladder_tier(0) is False
    assert _ladder_tier(50000) == "tier_1"
    assert _ladder_tier(50000.01) == "tier_2"
    assert _ladder_tier(250001) == "tier_3"
    assert _ladder_tier(2000000) == "tier_4"


def test_a_grid_price_is_requested_and_decided_by_another_valuation_manager(m):
    vm2 = _user(m.env, "erprdy-vm2", [VM], m.ou)
    row = (
        m.env["fix.tradein.price.grid"]
        .with_user(m.valmgr)
        .create({"device_model_id": m.model.id, "market_ref_price": 26000})
    )
    refused(lambda: row.with_user(vm2).action_approve(), "inbox")
    row.with_user(m.valmgr).action_request_approval()
    assert vm2 in assigned(row) and m.valmgr not in assigned(row)
    approve_via_inbox(row, vm2)
    assert row.state == "approved" and row.approved_by_id == vm2
    # the previous approved row of the model is retired by the approval
    assert m.grid.state == "retired"


def test_an_override_is_routed_to_valuation_managers_holding_its_tier(m):
    rec = request(m, offered_value=50000)
    val = (
        m.env["fix.tradein.valuation"]
        .with_user(m.clerk)
        .create(
            {
                "tradein_id": rec.id,
                "market_ref_price": 60000,
                "resale_estimate": 400000,
                "final_offer": 300000,
                "override_reason": "Collector's edition",
            }
        )
    )
    vm_t1 = _user(m.env, "erprdy-vmt1", [VM, T1], m.ou)
    vm_t3 = _user(m.env, "erprdy-vmt3", [VM, T3], m.ou)
    val.with_user(m.clerk).action_request_override_approval()
    assert val.override_state == "pending" and val.approval_request_id.tier == "tier_3"
    routed = assigned(val)
    # BDT 300,000 is tier 3: a tier-1 or tier-2 valuation manager is not asked
    assert vm_t3 in routed and vm_t1 not in routed and m.valmgr not in routed
    assert m.clerk not in routed
    approve_via_inbox(val, vm_t3)
    assert val.override_state == "approved" and val.override_approved_by_id == vm_t3


def test_a_rejected_override_is_rejected_on_the_valuation_and_a_recall_reopens_it(m):
    rec = request(m, offered_value=50000)
    Val = m.env["fix.tradein.valuation"].with_user(m.clerk)
    val = Val.create(
        {
            "tradein_id": rec.id,
            "market_ref_price": 60000,
            "resale_estimate": 120000,
            "override_reason": "Sealed box",
        }
    )
    val.action_request_override_approval()
    refused(lambda: val.with_user(m.valmgr).action_reject_override(), "inbox")
    inbox_task(val, m.valmgr).with_user(m.valmgr).action_reject(comment="no evidence of seal")
    assert val.override_state == "rejected" and val.approval_state == "rejected"
    again = Val.create(
        {
            "tradein_id": rec.id,
            "market_ref_price": 60000,
            "resale_estimate": 120000,
            "override_reason": "Sealed box",
        }
    )
    again.action_request_override_approval()
    again.action_recall_approval()
    assert again.override_state == "none" and again.approval_state == "none"
    again.write({"market_ref_price": 61000})  # its inputs are open again


def test_a_write_off_is_requested_by_routing_and_tiered_on_its_cost(m):
    unit = graded(m, grade="e")
    row = (
        m.env["fix.refurb.writeoff"]
        .with_user(m.supervisor)
        .create(
            {
                "tradein_id": unit.id,
                "cause": "qa_failed",
                "cause_notes": "Board failed QA twice",
                "destination": "recycle",
            }
        )
    )
    row.action_request()
    assert row.state == "pending" and row.approval_state == "pending"
    expected = _ladder_tier(max(unit.sudo()._tradein_landed_cost(), row.accumulated_cost))
    assert row.approval_request_id.tier == expected
    routed = assigned(row)
    assert m.woapprover in routed and m.supervisor not in routed
    assert not routed.filtered(lambda u: not u.has_group(WO))
    refused(lambda: row.with_user(m.woapprover).action_approve(), "inbox")
    # a recall puts the routing back to draft
    row.action_recall_approval()
    assert row.state == "draft" and row.approval_state == "none"
    row.action_request()
    inbox_task(row, m.woapprover).with_user(m.woapprover).action_reject(comment="harvest it")
    assert row.state == "rejected" and row.rejection_reason == "harvest it"
    row.action_request()
    approve_via_inbox(row, m.woapprover)
    assert row.state == "approved" and unit.state == "parts_only"
