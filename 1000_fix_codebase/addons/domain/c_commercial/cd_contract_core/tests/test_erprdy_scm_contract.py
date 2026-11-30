"""ERP readiness fix wave (30 Nov 2026), stream scm, M08 contracts.

D2: a quotation-sourced AMC activates in ONE approval round.
  - the stamp-duty certificate is evidence, recorded while the contract
    awaits signature (it was locked with the commercial terms);
  - the certificate stays required for a chargeable instrument (the A04
    zero-trust rule: a zero or missing rate never waives duty), and the
    refusal states the rule;
  - BRU-CTR-01 (covers nothing) refuses the approval request, while the
    coverage can still be added, not only the activation after it froze;
  - reset to draft voids the signature verified for the old terms.
Owner decision 4: the template's Legal sign-off is an M63 request.
Live ORM, rolled back; non-admin users with the roles they would hold.
"""

# ruff: noqa: F811  (the imported fixture `c` is used as a test parameter)
from __future__ import annotations

import pytest
from odoo.addons.cd_contract_core.tests.test_a04_c2_c13_contracts import (  # noqa: F401
    _approve_value,
    _contract,
    _device,
    c,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import assigned, inbox_task
from odoo.exceptions import UserError


def _pending_signature(c, **kw):
    k = _contract(c, covered_device_ids=[(6, 0, _device(c).ids)], **kw)
    _approve_value(c, k)
    assert k.state == "pending_signature"
    return k


def _wet_sign(c, k):
    att = c.env["ir.attachment"].create({"name": "signed.pdf", "raw": b"%PDF-1.4 ink"})
    k.with_user(c.officer).write(
        {"signature_method": "wet", "wet_signed_on": c.today, "wet_signed_file_id": att.id}
    )
    k.with_user(c.officer2).action_verify_wet_signature()
    assert k.wet_signature_verified_by == c.officer2


def _requests(c, k):
    return (
        c.env["fix.approval.request"]
        .sudo()
        .search([("res_model", "=", "fix.contract"), ("res_id", "=", k.id)])
    )


def test_d2_an_amc_covering_nothing_is_refused_at_the_approval_request(c):
    k = _contract(c)
    with pytest.raises(UserError, match="covers nothing"), c.env.cr.savepoint():
        k.with_user(c.officer).action_request_approval(justification="bank AMC")
    assert k.state == "draft" and not _requests(c, k)
    # still a draft: the coverage is added, then it goes forward
    k.with_user(c.officer).write({"covered_device_ids": [(6, 0, _device(c).ids)]})
    k.with_user(c.officer).action_request_approval(justification="bank AMC")
    assert k.approval_state == "pending"


def test_d2_the_stamp_certificate_is_recorded_while_awaiting_signature(c):
    k = _pending_signature(c, stamp_duty_cert_no=False, stamp_duty_amount=0.0)
    _wet_sign(c, k)
    with pytest.raises(UserError, match="Stamp Duty Certificate") as err, c.env.cr.savepoint():
        k.with_user(c.officer).action_activate()
    assert "awaits signature" in str(err.value)
    # evidence, not a term: written now ...
    k.with_user(c.officer).write({"stamp_duty_cert_no": "SD-ERP-1", "stamp_duty_amount": 300.0})
    # ... while the commercial terms stay frozen
    with pytest.raises(UserError, match="cannot be changed"), c.env.cr.savepoint():
        k.with_user(c.officer).write({"annual_value": 1.0})
    k.with_user(c.officer).action_activate()
    assert k.state == "active"
    assert len(_requests(c, k)) == 1, "one approval round"


def test_d2_without_a_confirmed_rate_the_refusal_states_the_rule(c):
    Schedule = c.env["fix.stamp.duty.schedule"].sudo()
    k = _contract(c, stamp_duty_cert_no=False, has_signed_contract_doc=True)
    if Schedule.rate_for(k.stamp_act_article, on_date=k.date_start, company=k.company_id):
        pytest.skip("this database has a confirmed Schedule I row for the article")
    with pytest.raises(UserError, match="No Schedule I rate for this article is confirmed"):
        k.sudo()._assert_stamp_duty_discharged()


def test_d2_with_a_confirmed_rate_the_refusal_names_the_row(c):
    k = _contract(c, stamp_duty_cert_no=False, stamp_duty_amount=0.0, has_signed_contract_doc=True)
    row = (
        c.env["fix.stamp.duty.schedule"]
        .sudo()
        .create(
            {
                "article": k.stamp_act_article,
                "name": "test row",
                "date_from": k.date_start,
                "exemption_floor_bdt": 1000.0,
                "statutory_reference": "test fixture SRO",
                "company_id": k.company_id.id,
            }
        )
    )
    row.action_confirm()
    with pytest.raises(UserError, match="test fixture SRO"):
        k.sudo()._assert_stamp_duty_discharged()


def test_d2_reset_to_draft_voids_the_verified_signature(c):
    k = _pending_signature(c)
    _wet_sign(c, k)
    k.with_user(c.officer).action_reset_to_draft()
    assert k.state == "draft"
    assert not k.wet_signature_verified_by and not k.wet_signature_verified_on
    _approve_value(c, k)
    with pytest.raises(UserError, match="not verified"), c.env.cr.savepoint():
        k.with_user(c.officer).action_activate()
    k.with_user(c.officer2).action_verify_wet_signature()
    k.with_user(c.officer).action_activate()
    assert k.state == "active"


# ============================================================ template sign-off
def _template(c, user):
    return (
        c.env["fix.contract.template"]
        .sudo()
        .create(
            {
                "name": "ERP AMC template",
                "code": "ERP-AMC-%s" % c.today.strftime("%j"),
                "standard_terms": "The provider maintains the listed assets.",
                "terms_bn": "সেবাদাতা তালিকাভুক্ত সম্পদ রক্ষণাবেক্ষণ করে।",
            }
        )
        .with_user(user)
    )


def test_a_template_is_signed_off_from_a_legal_reviewers_inbox(c):
    tmpl = _template(c, c.legal)
    tmpl.sudo().write({"terms_last_edited_by": c.legal.id})
    with pytest.raises(UserError, match="approver's inbox"), c.env.cr.savepoint():
        tmpl.with_user(c.legal2).action_legal_signoff()
    tmpl.with_user(c.legal).action_request_approval(justification="wording ready")
    routed = assigned(tmpl.sudo())
    assert c.legal2 in routed and c.legal not in routed, "never the last editor"
    task = inbox_task(tmpl.sudo(), c.legal2)
    task.with_user(c.legal2).action_approve(comment="clauses ok")
    assert tmpl.legal_reviewed_by == c.legal2 and tmpl.is_publishable


def test_editing_the_wording_voids_a_pending_sign_off(c):
    tmpl = _template(c, c.legal)
    tmpl.with_user(c.legal).action_request_approval(justification="wording ready")
    request = tmpl.sudo().approval_request_id
    tmpl.sudo().with_user(c.legal).write({"standard_terms": "Changed wording."})
    assert request.state == "voided" and tmpl.approval_state == "none"
