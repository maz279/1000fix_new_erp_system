# ruff: noqa: F401, F811 (the m5 / call fixtures are imported, and named as test parameters)
"""A02 independent audit (30 Nov 2026), stream S4, M05.

  M05-N4 (P0)  a plain internal user read MSP fees, SLA credits, service
               reports, amendments and the session recording link. The
               commercial models are now read by the M05 roles only, and the
               recording link only through the logged action (BRU-RMS-12).
  M05-N1       an MSP layer only on a contract billed by M39; entitlement
               needs exactly one live subscription (D8).
  M05-N2       auto-subscription bills the MSP fee; go-live refuses a mismatch.
  M05-N3       a gated (suspended / paused / ended) subscription ends entitlement.
  M05-N6       one client e-mail per service report, with its figures.
  M05-N7       the SLA credit approver does not apply it.
  M05-N11      the M22 certification gate for a specialist environment.

Real non-superuser users (the m5 fixture); ``odoo_env`` rolls back.
"""

from datetime import timedelta

import pytest
from odoo import fields
from odoo.addons.cd_msp_contract.tests.test_a02_p0_m05 import call
from odoo.addons.cd_msp_contract.tests.test_a02_p1p2_cd_msp_contract import (
    _as,
    _credit,
    _report,
    m5,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox
from odoo.exceptions import AccessError, UserError, ValidationError

SWITCH = "cd_msp_contract.subscription_required"
COMMERCIAL = (
    "fix.msp.contract",
    "fix.remote.session",
    "fix.msp.sla.credit",
    "fix.msp.service.report",
    "fix.msp.terms.amendment",
)


def _session(m5, **vals):
    base = {
        "msp_contract_id": m5.msp.id,
        "asset_id": m5.asset.id,
        "technician_id": m5.tech.id,
        "operating_unit_id": m5.ou.id,
    }
    base.update(vals)
    return _as(m5.env["fix.remote.session"], m5.eng).create(base)


def _subscription(m5, amount=10000.0, **vals):
    return (
        m5.env["fix.subscription"]
        .sudo()
        .create(
            {
                "name": "S4 M05 sub %s" % m5.n,
                "operating_unit_id": m5.ou.id,
                "customer_id": m5.customer.id,
                "contract_id": m5.term.id,
                "billing_cycle": "monthly",
                "recurring_amount": amount,
                **vals,
            }
        )
    )


def _needs_m39(m5):
    if "fix.subscription" not in m5.env:
        pytest.skip("cd_subscription is not installed")


# ===================================================================== M05-N4


def test_n4_a_plain_user_reads_no_m05_commercial_record(m5):
    plain_env = m5.env(user=m5.plain.id, su=False)
    session = _session(m5)
    session.sudo()._guarded().write({"recording_url": "mesh://rec/SECRET-%s" % m5.n})
    _report(m5, "2026-05", 0.5)
    for model in COMMERCIAL:
        with pytest.raises(AccessError):
            plain_env[model].search([], limit=1)
    with pytest.raises(AccessError):
        plain_env["fix.msp.contract"].browse(m5.msp.id).read(["per_device_monthly"])
    # round-3 SVC3-2 (owner decision 2): the monitored estate (alerts,
    # assets) is the MSP roles' too; a plain user reads none of it
    with pytest.raises(AccessError):
        plain_env["fix.monitored.asset"].browse(m5.asset.id).read(["msp_contract_id"])
    asset = (
        m5.env(user=m5.eng.id, su=False)["fix.monitored.asset"]
        .browse(m5.asset.id)
        .read(["msp_contract_id"])[0]
    )
    assert asset["msp_contract_id"][0] == m5.msp.id
    # every M05 role still reads the contract and its fee
    for user in (m5.eng, m5.cab, m5.cm, m5.fin):
        row = (
            m5.env(user=user.id, su=False)["fix.msp.contract"]
            .browse(m5.msp.id)
            .read(["per_device_monthly", "monthly_value"])[0]
        )
        assert row["monthly_value"] == 10000.0


def test_n4_the_recording_link_shows_only_through_the_logged_action(m5):
    session = _session(m5)
    session.sudo()._guarded().write({"recording_url": "mesh://rec/SECRET-%s" % m5.n})
    eng_env = m5.env(user=m5.eng.id, su=False)
    with pytest.raises(AccessError):
        eng_env["fix.remote.session"].browse(session.id).read(["recording_url"])
    with pytest.raises(AccessError):
        eng_env["fix.remote.session"].search([("recording_url", "!=", False)])
    assert "recording_url" not in eng_env["fix.remote.session"].fields_get()
    out = eng_env["fix.remote.session"].browse(session.id).action_open_recording()
    assert out["secret"] == "mesh://rec/SECRET-%s" % m5.n
    assert session.recording_access_count == 1
    assert "recording opened by" in session.message_ids[:1].body
    # a role without the engineer's duty may not open it
    with pytest.raises(UserError, match="MSP Engineer"):
        m5.env(user=m5.cab.id, su=False)["fix.remote.session"].browse(
            session.id
        ).action_open_recording()


def test_n4_p03_screens_serve_the_roles_and_refuse_a_plain_user(m5, call):
    cols = ["name", "device_count", "per_device_monthly", "monthly_value"]
    ok = call(
        m5.env(user=m5.eng.id, su=False), "model_records", model="fix.msp.contract", cols=cols
    )
    assert "error" not in ok, ok
    assert any(r["id"] == m5.msp.id and r["monthly_value"] == 10000.0 for r in ok["rows"])
    refused = call(
        m5.env(user=m5.plain.id, su=False), "model_records", model="fix.msp.contract", cols=cols
    )
    assert "error" in refused or not refused.get("rows"), refused
    session = _session(m5)
    session.sudo()._guarded().write({"recording_url": "mesh://rec/P03-%s" % m5.n})
    listed = call(
        m5.env(user=m5.eng.id, su=False),
        "model_records",
        model="fix.remote.session",
        cols=["msp_contract_id", "recording_url", "recording_access_count"],
    )
    assert "error" not in listed, listed
    assert all("recording_url" not in row for row in listed["rows"]), listed["rows"][:1]


# ===================================================================== M05-N1


def test_n1_an_msp_layer_sits_only_on_a_contract_m39_bills(m5):
    walker = m5.contract(family="amc", name="S4 AMC %s" % m5.n)
    assert walker.billing_engine == "walker"
    with pytest.raises(ValidationError, match="Billed By = Subscription"):
        m5.env["fix.msp.contract"].create(
            {
                "name": "S4 MSP on AMC",
                "contract_id": walker.id,
                "operating_unit_id": m5.ou.id,
                "device_count": 4,
                "per_device_monthly": 2500.0,
            }
        )
    with pytest.raises(ValidationError, match="cannot move to"):
        m5.term.sudo().write({"billing_engine": "walker"})


def test_n1_n3_entitlement_needs_one_live_ungated_subscription(m5):
    _needs_m39(m5)
    m5.env["ir.config_parameter"].sudo().set_param(SWITCH, "1")
    m5.msp.invalidate_recordset()
    assert "no live M39 subscription" in m5.msp._msp_entitlement_denial()
    with pytest.raises(UserError, match="no live M39 subscription"):
        _as(m5.msp, m5.eng)._msp_assert_entitled("Opening a ticket")
    sub = _subscription(m5)
    assert m5.msp._msp_entitlement_denial() == ""
    assert m5.msp.entitled
    # M05-N3: the subscription suspended for non-payment gates the service
    sub.sudo()._guarded().write(
        {"service_gate": "closed", "service_gate_reason": "suspended for non-payment"}
    )
    m5.msp.invalidate_recordset()
    assert "gated" in m5.msp._msp_entitlement_denial()
    assert not m5.msp.entitled
    session = _session(m5)
    with pytest.raises(UserError, match="gated"):
        _as(session, m5.eng).action_request_consent()
    sub.sudo()._guarded().write({"service_gate": "open"})
    two = _subscription(m5, name="second")
    assert "exactly one" in m5.msp._msp_entitlement_denial()
    two.sudo()._guarded().write({"state": "cancelled"})
    assert m5.msp._msp_entitlement_denial() == ""


# ===================================================================== M05-N2


def test_n2_the_activation_bills_the_msp_fee_and_go_live_refuses_a_mismatch(m5):
    _needs_m39(m5)
    Sub = m5.env["fix.subscription"].sudo()
    out = Sub.consume_contract_activated({"aggregate_id": m5.term.id})
    sub = Sub.browse(out["created"])
    # 4 devices x 2,500 a month, not the annual value 240,000 / 12
    assert sub.recurring_amount == 10000.0
    assert m5.msp._msp_fee_mismatch() == ""
    sub._guarded().write({"recurring_amount": 20000.0})
    assert "BDT 20000.00 a month" in m5.msp._msp_fee_mismatch()
    project = _as(m5.env["fix.msp.onboarding"], m5.eng).create({"msp_contract_id": m5.msp.id})
    with pytest.raises(UserError, match="cannot go live: its M39 subscription bills"):
        _as(project, m5.eng).action_go_live()


# ===================================================================== M05-N6


def test_n6_the_client_gets_one_report_email_with_its_figures(m5):
    report = _report(m5, "2026-05", 0.8)
    m5.customer.write({"email": "client-%s@example.test" % m5.n})
    event = {"aggregate_id": report.id, "event_id": "evt-s4-n6-%s" % report.id}
    Delivery = m5.env.get("fix.notif.delivery")
    if Delivery is None:
        pytest.skip("cd_contact_centre is not installed")
    # both consumers of msp.service_report_published run, as the relay does
    m5.env["fix.msp.service.report"].sudo().consume_service_report_published(event)
    out = Delivery.sudo().consume_msp_service_report_published(event)
    assert out["queued"] is False and "M05" in out["reason"]
    rows = Delivery.sudo().search(
        [
            "|",
            ("dedup_key", "=like", "msp-report:%s:%%" % report.id),
            "&",
            ("source_model", "=", report._name),
            ("source_id", "=", report.id),
        ]
    )
    assert len(rows) == 1, rows.mapped("subject")
    assert "SLA attainment: 80.0 %" in rows.body
    assert "ask your account manager" not in rows.body


# ===================================================================== M05-N7


def test_n7_the_approver_of_an_sla_credit_does_not_apply_it(m5):
    _report(m5, "2026-05", 0.5)
    _as(m5.msp, m5.eng).action_compute_sla_credits()
    credit = _credit(m5, "2026-05")
    _as(credit, m5.eng).action_request_approval()
    approve_via_inbox(credit, m5.fin2)
    assert credit.approved_by_id == m5.fin2
    with pytest.raises(UserError, match="Segregation of duties"):
        _as(credit, m5.fin2).action_apply()
    _as(credit, m5.fin).action_apply()
    assert credit.state == "applied" and credit.applied_by_id == m5.fin


# ===================================================================== M05-N11


def test_n11_a_specialist_environment_needs_the_certified_engineer(m5):
    session = _session(m5)
    m5.msp.sudo().write({"specialist_competency_code": "S4-NOSUCH-%s" % m5.n})
    with pytest.raises(UserError, match="M22"):
        _as(session, m5.eng).action_start()
    if "fix.certification" not in m5.env:
        return
    competency = m5.env["fix.competency"].sudo().search([], limit=1)
    if not competency:
        pytest.skip("no M22 competency on this database")
    m5.msp.sudo().write({"specialist_competency_code": competency.code})
    denial = m5.msp._msp_certification_denial(m5.tech)
    assert "holds no valid M22 certification" in denial
    m5.msp.sudo().write({"specialist_competency_code": False})
    assert m5.msp._msp_certification_denial(m5.tech) == ""
