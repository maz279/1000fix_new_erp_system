# ERP readiness round 4 (3 Dec 2026), owner decision 2: read scope is
# role-based. The base.group_user READ rows of 98 area-data registers (one
# area's transactional, register, log or money records) were dropped; the
# roles that work each register carry their own rows. The full
# classification of the base.group_user read rows (reference / area data /
# self-service, with the reason and the new readers) is the round-4 CSV.
#
# For every moved register, as real users through the ORM: a plain employee
# (base.group_user only) is refused read; a holder of a role that works the
# register still reads it.
import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

MOVED = [
    ("fix.bi.alert.instance", "base.group_system"),
    ("fix.bi.alert.subscription", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.dashboard", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.distribution.schedule", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.manual.pack", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.report.run", "base.group_system"),
    ("fix.attribution.model", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.capacity.check", "cd_campaign.group_capacity_override"),
    ("fix.campaign.creative", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.experiment", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.offer", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.programme", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.spend", "cd_campaign.group_marketing_manager"),
    ("fix.crm.score.factor", "sales_team.group_sale_manager"),
    ("fix.crm.score.model", "sales_team.group_sale_manager"),
    ("fix.crm.sequence", "sales_team.group_sale_manager"),
    ("fix.opportunity.team", "sales_team.group_sale_manager"),
    ("fix.cx.throttle", "cd_cx_feedback.group_cx_manager"),
    ("fix.supplier.scorecard", "cd_cx_feedback.group_cx_manager"),
    ("fix.disposal.batch", "cd_document_core.group_disposal_approver"),
    ("fix.disposal.record", "cd_document_core.group_document_records"),
    ("fix.document.distribution", "cd_document_core.group_document_controller"),
    ("fix.document.exception", "cd_document_core.group_document_records"),
    ("fix.document.integrity.check", "cd_document_core.group_document_records"),
    ("fix.evidence.pack", "cd_document_core.group_document_controller"),
    ("fix.evidence.pack.requirement", "cd_document_core.group_document_controller"),
    ("fix.external.release", "cd_document_core.group_document_controller"),
    ("fix.legal.hold", "cd_document_core.group_document_records"),
    ("fix.legal.hold.order", "cd_document_core.group_document_records"),
    ("fix.physical.record", "cd_document_core.group_document_records"),
    ("fix.retention.violation", "cd_document_core.group_document_records"),
    ("fix.dynamic.price.rule", "cd_rate_card.group_pricing_officer"),
    ("fix.ewaste.basel.pic", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.batch", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.certificate", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.certificate.exception", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.corporate.disposal", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.corporate.disposal.line", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.donation", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.event", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.obligation", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.partner", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.partner.downstream", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.registration", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.compliance.framework", "cd_grc.group_grc_control_tester"),
    ("fix.grc.data.transfer", "cd_grc.group_grc_officer"),
    ("fix.grc.policy.exception", "cd_grc.group_grc_control_tester"),
    ("fix.grc.privacy.impact", "cd_grc.group_grc_officer"),
    ("fix.grc.processing.activity", "cd_grc.group_grc_officer"),
    ("fix.risk.assessment", "cd_grc.group_grc_officer"),
    ("fix.risk.event", "cd_grc.group_grc_control_tester"),
    ("fix.risk.treatment", "cd_grc.group_grc_control_tester"),
    ("fix.hazardous.substance.register", "cd_hse.group_hse_officer"),
    ("fix.hse.drill", "cd_hse.group_hse_officer"),
    ("fix.hse.jsa", "cd_hse.group_hse_officer"),
    ("fix.ppe.register", "cd_hse.group_hse_officer"),
    ("fix.safety.committee", "cd_hse.group_hse_officer"),
    ("fix.safety.committee.member", "cd_hse.group_hse_officer"),
    ("fix.safety.inspection", "cd_hse.group_hse_officer"),
    ("fix.knowledge.capture", "cd_knowledge.group_knowledge_author"),
    ("fix.data.declassification.auth", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.purge.evidence", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.quality.rule", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.quality.test", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.retention.policy", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.run", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.source", "cd_metric_registry.group_data_governance_officer"),
    ("fix.metric.consumer", "cd_metric_registry.group_data_governance_officer"),
    ("fix.ml.ai.risk", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.bias.test", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.fallback.test", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.training.run", "cd_ml_services.group_ml_data_scientist"),
    ("fix.alliance.eligibility.check", "cd_partner.group_fix_channel_officer"),
    ("fix.alliance.scheme", "cd_partner.group_fix_channel_officer"),
    ("fix.brand.audit", "cd_partner.group_fix_channel_officer"),
    ("fix.brand.obligation", "cd_partner.group_fix_channel_officer"),
    ("fix.franchise.territory", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.audit", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.contact.role", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.deal", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.enablement", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.engagement", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.franchise", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.lead", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.onboarding", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.programme", "cd_partner.group_fix_channel_officer"),
    ("fix.referral.link", "cd_partner.group_fix_channel_officer"),
    ("fix.reseller.allocation", "cd_partner.group_fix_channel_officer"),
    ("fix.internal.audit", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.audit.finding", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.audit.programme", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.auditor", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.change.assessment", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.copq", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.evidence.release", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.rca", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.review", "cd_qms_process.group_qms_auditor"),
    ("fix.qms.review.input", "cd_qms_process.group_qms_quality_manager"),
]


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R4 Read Scope %d" % n,
                "login": "r4.read.scope.%d@scope.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def _refused(env, model, user):
    try:
        with env.cr.savepoint():
            env[model].with_user(user).search([], limit=1)
    except AccessError:
        return True
    return False


def test_r4_a_plain_employee_no_longer_reads_the_moved_registers(odoo_env):
    plain = _user(odoo_env)
    still = [model for model, _role in MOVED if not _refused(odoo_env, model, plain)]
    assert not still, "a plain employee still reads: %s" % ", ".join(still)


@pytest.mark.parametrize("model, role", MOVED)
def test_r4_the_role_that_works_the_register_still_reads_it(odoo_env, model, role):
    holder = _user(odoo_env, role)
    assert not _refused(odoo_env, model, holder), "%s lost read on %s" % (role, model)
