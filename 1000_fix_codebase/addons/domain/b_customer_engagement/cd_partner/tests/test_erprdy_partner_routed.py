# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), owner decision 4: the three cd_partner
# approve buttons the detector found unrouted (fix.partner.audit,
# fix.partner.deal, fix.mdf.claim) are decided from the M63 inbox. Pressing
# Approve on the record is refused; the request goes to the people who hold
# the authority, never to the maker; the MDF claim is tiered by its amount.
import pytest
from odoo.addons.cd_partner.tests.m40_fixtures import inbox_approve
from odoo.addons.cd_partner.tests.test_a04_c2_c13_partner import (  # noqa: F401
    _audit,
    _deal,
    _doc,
    _mk,
    _onboarded,
    w,
)
from odoo.exceptions import UserError

TIER = "cd_entity_config.group_dofa_tier_%d"
MANAGER = "cd_partner.group_fix_channel_manager"


def _assignees(rec):
    return rec.sudo().approval_request_id.task_ids.mapped("assigned_user_id")


def test_audit_approval_is_routed_and_never_to_the_auditor(w):
    audit = _audit(w, _onboarded(w), approve=False)
    with pytest.raises(UserError, match="inbox"), w.env.cr.savepoint():
        audit.with_user(w.manager).action_approve()
    audit.with_user(w.officer).action_request_approval()
    assert w.manager in _assignees(audit) and w.officer not in _assignees(audit)
    inbox_approve(audit, w.manager)
    assert audit.state == "approved" and audit.approved_by_id == w.manager


def test_deal_approval_is_routed_and_never_to_the_registrant(w):
    deal = _deal(w, _onboarded(w), user=w.manager)
    with pytest.raises(UserError, match="inbox"), w.env.cr.savepoint():
        deal.with_user(w.manager2).action_approve()
    deal.with_user(w.manager).action_request_approval()
    assert w.manager not in _assignees(deal) and w.manager2 in _assignees(deal)
    inbox_approve(deal, w.manager2)
    assert deal.state == "approved"


def test_mdf_claim_is_tiered_by_amount_and_decided_by_a_tiered_manager(w):
    from odoo.addons.cd_partner.tests.m40_fixtures import configure_payout_accounts

    configure_payout_accounts(w.env)
    partner = _onboarded(w)
    fund = (
        w.env["fix.mdf.fund"]
        .with_user(w.officer)
        .create(
            {"name": "ER MDF", "partner_id": partner.id, "period": "2026-Q4", "allocated": 90000.0}
        )
    )
    fund.with_user(w.manager).action_open()
    claim = (
        w.env["fix.mdf.claim"]
        .with_user(w.officer)
        .create({"fund_id": fund.id, "amount": 20000.0, "description": "Dhaka fair stall"})
    )
    claim.with_user(w.officer).write({"evidence_attachment_id": _doc(w, claim, "proof.pdf").id})
    claim.with_user(w.officer).action_submit()
    assert claim.dofa_tier_required == "tier_3"  # BDT 20,000: the rebate ladder's Tier 3
    with pytest.raises(UserError, match="inbox"), w.env.cr.savepoint():
        claim.with_user(w.manager2).action_approve()
    t2_manager = _mk(w.env, "er_mdf_t2", MANAGER, TIER % 2)
    t3_manager = _mk(w.env, "er_mdf_t3", MANAGER, TIER % 2, TIER % 3)
    claim.with_user(w.officer).action_request_approval(justification="fair executed")
    routed = _assignees(claim)
    assert t3_manager in routed
    assert not routed & (w.officer | w.manager | t2_manager)  # maker, fund allocator, low tier
    with pytest.raises(UserError, match="Segregation"), w.env.cr.savepoint():
        inbox_approve(claim, w.manager)  # allocated the fund
    inbox_approve(claim, t3_manager)
    assert claim.state == "approved" and claim.dofa_approved_by == t3_manager


@pytest.mark.parametrize(
    "model",
    [
        "fix.partner.rebate",
        "fix.franchise.royalty",
        "fix.mdf.fund",
        "fix.mdf.claim",
        "fix.partner.rate.change",
        "fix.reseller.draw",
    ],
)
def test_owner_decision_2_partner_money_is_read_by_its_roles_only(w, model):
    """A basic employee (base.group_user only) no longer reads the partner
    payout registers; the channel and finance roles that work them do."""
    from odoo.exceptions import AccessError

    with pytest.raises(AccessError):
        w.env[model].with_user(w.clerk).check_access("read")
    for user in (w.officer, w.manager, w.kyc, w.approver, w.finance):
        assert w.env[model].with_user(user).has_access("read"), (model, user.login)
