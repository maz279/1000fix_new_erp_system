# ERP readiness wave (30 Nov 2026), owner decision 4: IFRS 9 loss rates,
# on-account refunds, warranty claim write-offs and credit-limit changes are
# decided from the M63 inbox. Real methods, real role users.
from datetime import date

import pytest
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    CFO_BAND_PARAM,
    assert_routed_models,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError

from . import test_a08_m20_controls as _base

c = _base.c
c_raw = _base.c_raw

pytestmark = [pytest.mark.financial]


def test_every_billing_approval_is_routed_and_refuses_a_direct_approve(c):
    assert_routed_models(c.env, "cd_billing_engine")


def test_loss_rates_go_to_a_second_administrator_never_to_the_preparer(c):
    rates = _base.as_(c, c.mgr)["fix.ar.ecl.rate"].create(
        {
            "name": "ECL routed %s" % c.tag,
            "company_id": c.company.id,
            "date_from": date(2019, 1, 1),
            "rate_current": 0.5,
            "rate_1_30": 2.0,
            "rate_31_60": 10.0,
            "rate_61_90": 25.0,
            "rate_90_plus": 50.0,
            "basis_note": "routing suite",
        }
    )
    with pytest.raises(UserError, match="approver's inbox"):
        rates.with_user(c.mgr2).action_approve()
    rates.with_user(c.mgr).action_request_approval()
    routed = assigned(rates)
    assert c.mgr2 in routed and c.mgr not in routed
    inbox_task(rates, c.mgr2).with_user(c.mgr2).action_approve()
    assert rates.state == "approved" and rates.approved_by_id == c.mgr2


def test_the_refund_tier_follows_the_direct_band(c):
    """Up to the refund direct band an Accountant authorises (tier 1); above it
    the Accounting Administrator; above the CFO band DOFA Tier 4."""
    icp = c.env["ir.config_parameter"].sudo()
    icp.set_param("cd_billing_engine.refund_direct_max", "10000")
    icp.set_param(CFO_BAND_PARAM, "1000000")
    Refund = c.env["fix.ar.refund"]
    assert Refund.new({"amount": 5000.0})._approval_tier() == "tier_1"
    assert Refund.new({"amount": 50000.0})._approval_tier() == "tier_2"
    assert Refund.new({"amount": 5_000_000.0})._approval_tier() == "tier_4"
    low = Refund.new({"amount": 5000.0})._fin_groups_for("tier_1")
    assert c.env.ref("account.group_account_user") in low
    high = Refund.new({"amount": 50000.0})._fin_groups_for("tier_2")
    assert high == c.env.ref("account.group_account_manager")


def test_a_credit_limit_tier_reads_the_increase_only(c):
    Change = c.env["fix.credit.limit.change"]
    rec = Change.new({"proposed_limit": 300000.0})
    rec.current_limit = 100000.0
    assert rec._approval_amount() == 200000.0
    rec.proposed_limit = 50000.0
    assert rec._approval_amount() == 0.0
