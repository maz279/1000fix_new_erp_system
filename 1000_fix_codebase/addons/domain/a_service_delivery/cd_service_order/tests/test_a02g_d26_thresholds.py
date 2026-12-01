# ruff: noqa: F811  (the base fixture is imported and used as a parameter)
"""A02 lead gaps (1 Dec 2026), M01-N12: the D26 estimate thresholds come from
the M63 rule book.

Owner decision D26: "The M63 DoA register is the single source; code values
are only the fallback when no register row exists." BRU-SRM-07 (customer
approval) and BRU-SRM-08 (branch-manager key) read their rule-book rows; the
parameter and the coded default apply only while no rule is in force. Both
paths are proved, on the threshold readers, on the estimate approval gate and
on the Approval Thresholds report. ``odoo_env`` rolls back.
"""

from datetime import timedelta

import pytest
from odoo import fields
from odoo.exceptions import UserError

from .test_m01_extensions import _estimate, _order, _refused, base  # noqa: F401

CUSTOMER_PARAM = "cd_service_order.estimate_threshold_customer"
DUAL_PARAM = "cd_service_order.estimate_threshold_dual"


@pytest.fixture
def clean(base):
    """No rule rows of the two domains and no parameters, whatever the copied
    estate holds; the parameter cache is cleared after the test."""
    env = base.env
    env["fix.approval.matrix"].sudo().search(
        [
            (
                "decision_domain",
                "in",
                ("estimate_customer_approval", "estimate_manager_approval"),
            )
        ]
    ).unlink()
    P = env["ir.config_parameter"].sudo()
    P.set_param(CUSTOMER_PARAM, "")
    P.set_param(DUAL_PARAM, "")
    yield base
    env.registry.clear_cache("stable")


def _rule(env, domain, threshold, **vals):
    return (
        env["fix.approval.matrix"]
        .sudo()
        .create(
            {
                "name": "D26 %s %s" % (domain, threshold),
                "decision_domain": domain,
                "threshold": threshold,
                "approver_role": "R-BM" if domain == "estimate_manager_approval" else "Customer",
                "company_id": env.company.id,
                **vals,
            }
        )
    )


def test_no_rule_falls_back_to_the_parameter_then_the_coded_default(clean):
    env = clean.env
    Estimate = env["fix.estimate"]
    assert Estimate._threshold_customer() == 5000.0
    assert Estimate._threshold_dual() == 25000.0
    assert "coded default" in Estimate._d26_threshold("dual")[1]
    env["ir.config_parameter"].sudo().set_param(CUSTOMER_PARAM, "7000")
    value, source = Estimate._d26_threshold("customer")
    assert value == 7000.0 and CUSTOMER_PARAM in source and "no M63 rule" in source


def test_the_rule_book_decides_over_the_parameter(clean):
    env = clean.env
    Estimate = env["fix.estimate"]
    env["ir.config_parameter"].sudo().set_param(CUSTOMER_PARAM, "7000")
    env["ir.config_parameter"].sudo().set_param(DUAL_PARAM, "25000")
    _rule(env, "estimate_customer_approval", 3000.0)
    _rule(env, "estimate_manager_approval", 40000.0)
    assert Estimate._threshold_customer() == 3000.0
    value, source = Estimate._d26_threshold("dual")
    assert value == 40000.0 and source.startswith("M63 rule book")
    # a row naming the model beats the domain-wide row
    _rule(env, "estimate_customer_approval", 2500.0, res_model="fix.estimate")
    assert Estimate._threshold_customer() == 2500.0
    # a threshold row is not reported as a dead rule
    rows = (
        env["fix.approval.matrix"]
        .sudo()
        .search([("decision_domain", "=", "estimate_customer_approval")])
    )
    assert all(rows.mapped("matches_any_model"))


def test_a_rule_out_of_force_is_ignored(clean):
    env = clean.env
    today = fields.Date.context_today(env["fix.estimate"])
    _rule(
        env,
        "estimate_manager_approval",
        90000.0,
        date_from=today - timedelta(days=30),
        date_to=today - timedelta(days=1),
    )
    _rule(env, "estimate_customer_approval", 1000.0, active=False)
    assert env["fix.estimate"]._threshold_dual() == 25000.0
    assert env["fix.estimate"]._threshold_customer() == 5000.0
    # the latest version in force wins
    _rule(env, "estimate_manager_approval", 30000.0, date_from=today - timedelta(days=10))
    _rule(env, "estimate_manager_approval", 35000.0, date_from=today)
    assert env["fix.estimate"]._threshold_dual() == 35000.0


def test_the_approval_gate_follows_the_rule_book(clean):
    """BDT 4,000 is below the default customer threshold (5,000); a rule of
    3,000 makes the customer's documented approval mandatory."""
    env = clean.env
    order = _order(clean)
    est = _estimate(clean, order, [("part", 1, 4000.0)])
    est.action_send()
    _rule(env, "estimate_customer_approval", 3000.0)
    with _refused(env, UserError, match="BRU-SRM-07"):
        est.action_approve()
    est.customer_approval_ref = "SMS-OTP-D26"
    est.action_approve()
    assert est.state == "approved"


def test_the_manager_key_follows_the_rule_book(clean):
    env = clean.env
    order = _order(clean)
    est = _estimate(clean, order, [("part", 1, 30000.0)])
    est.customer_approval_ref = "SMS-OTP-D26K"
    Estimate = env["fix.estimate"]
    # no rule: 25,000 coded - the key is due
    assert Estimate._fix_check_manager_key_due(est, est._threshold_dual())
    # the rule book raises it above this estimate: no key
    _rule(env, "estimate_manager_approval", 50000.0)
    assert not Estimate._fix_check_manager_key_due(est, est._threshold_dual())


def test_the_thresholds_report_names_the_source(clean):
    from odoo.addons.cd_p03_portal.controllers.a02 import m01 as m01ctl

    env = clean.env
    rows = m01ctl.approval_thresholds_report(env)["rows"]
    assert rows[0]["threshold_bdt"] == 5000.0 and "fallback" in rows[0]["source"]
    _rule(env, "estimate_customer_approval", 3000.0)
    rows = m01ctl.approval_thresholds_report(env)["rows"]
    assert rows[0]["threshold_bdt"] == 3000.0 and rows[0]["source"].startswith("M63 rule book")
