# ERP readiness round 5 (4 Dec 2026), owner decision 2: read scope is
# role-based. Round 4 left 308 base.group_user READ rows on area-data
# registers deferred (read by other areas' code, no role row yet, restored
# after a refused role holder, area folder not run, reclassified). Round 5
# moves them to the roles that work each register, or keeps a row that is a
# self-service row (an own-record rule that applies to READ narrows it) or a
# shared reference list. The per-row outcome is the round-5 CSV.
#
# As real users through the ORM:
#   * a plain employee (base.group_user only) is refused read on every moved
#     register, and a holder of a role that works it still reads it;
#   * every self-service row kept for base.group_user is narrowed by a READ
#     rule: the plain employee's computed read domain is never "everything".
import itertools

import pytest
from odoo.exceptions import AccessError
from odoo.fields import Domain
from odoo.tools.safe_eval import safe_eval

_SEQ = itertools.count(1)

MOVED = [
    ("fix.access.certification.campaign", "cd_rbac_ext.group_access_approver"),
    ("fix.asset.alert", "cd_equipment_register.group_equipment_custodian"),
    ("fix.assistant.action.authority", "cd_contact_centre.group_cc_supervisor"),
    ("fix.assistant.dataset", "cd_contact_centre.group_cc_supervisor"),
    ("fix.assistant.llm.provider", "cd_entity_config.group_dofa_tier_3"),
    ("fix.audit.finding", "cd_grc.group_grc_control_tester"),
    ("fix.automation.register", "cd_workflow_engine.group_doa_administrator"),
    ("fix.bi.annotation", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.embedded.surface", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.pricing.fact", "cd_bi_reporting.group_bi_author"),
    ("fix.bi.sync.log", "cd_bi_reporting.group_bi_operator"),
    ("fix.brand.claim.rule", "cd_warranty_claims.group_warranty_claims_officer"),
    ("fix.bridge.exception", "cd_hse.group_hse_officer"),
    ("fix.bulk.buyback", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.bulk.buyback.asset", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.calibration", "cd_equipment_register.group_calibration_technician"),
    ("fix.calibration.impact", "cd_equipment_register.group_quality_manager"),
    ("fix.calibration.reading", "cd_equipment_register.group_calibration_technician"),
    ("fix.campaign", "cd_campaign.group_marketing_manager"),
    ("fix.cc.capacity.assignment", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.contact.forecast", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.oncall.rota", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.wfm.shift", "cd_contact_centre.group_cc_supervisor"),
    ("fix.change.freeze", "cd_entity_config.group_platform_admin"),
    ("fix.compliance.obligation", "cd_grc.group_grc_control_tester"),
    ("fix.compliance.obligation.occurrence", "cd_grc.group_grc_control_tester"),
    ("fix.consignment", "cd_consignment.group_fix_logistics_hub"),
    ("fix.consignment.reconciliation", "cd_wms_structure.group_storekeeper"),
    ("fix.consignment.reconciliation.line", "cd_wms_structure.group_storekeeper"),
    ("fix.contract.amendment", "cd_contract_core.group_contract_legal"),
    ("fix.contract.amendment.line", "cd_contract_core.group_contract_officer"),
    ("fix.contract.credit.scheme", "cd_contract_core.group_contract_officer"),
    ("fix.contract.dispute", "cd_contract_core.group_contract_legal"),
    ("fix.contract.entitlement", "cd_contract_core.group_contract_officer"),
    ("fix.contract.entitlement.movement", "cd_contract_core.group_contract_officer"),
    ("fix.contract.entitlement.topup", "cd_contract_core.group_contract_officer"),
    ("fix.contract.exclusion", "cd_contract_core.group_contract_officer"),
    ("fix.contract.obligation", "cd_contract_core.group_contract_legal"),
    ("fix.contract.party", "cd_contract_core.group_contract_legal"),
    ("fix.contract.pm.plan", "cd_contract_core.group_contract_officer"),
    ("fix.contract.pm.visit", "cd_contract_core.group_contract_officer"),
    ("fix.contract.suspension", "cd_contract_core.group_contract_officer"),
    ("fix.contract.termination", "cd_contract_core.group_contract_legal"),
    ("fix.control", "cd_grc.group_grc_control_tester"),
    ("fix.courier.booking", "cd_consignment.group_fix_logistics_hub"),
    ("fix.courier.partner", "cd_consignment.group_fix_logistics_manager"),
    ("fix.custody.scan", "cd_consignment.group_fix_logistics_hub"),
    ("fix.damage.claim", "cd_consignment.group_fix_damage_claim_approver"),
    ("fix.data.backup.plan", "cd_data_case.group_data_recovery_operator"),
    ("fix.data.backup.run", "cd_data_case.group_data_recovery_operator"),
    ("fix.data.backup.test", "cd_data_case.group_data_recovery_operator"),
    ("fix.data.wipe.certificate", "cd_data_case.group_data_recovery_operator"),
    ("fix.data.wipe.request", "cd_data_case.group_data_lab_manager"),
    ("fix.device.accessory", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.bulk.line", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.bulk.load", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.condition", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.custody", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.eol.decision", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.estate.placement", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.identity", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.label", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.merge", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.ownership", "cd_device_registry.group_device_registry_user"),
    ("fix.device.pm", "cd_device_registry.group_device_branch_manager"),
    ("fix.device.population.change", "cd_device_registry.group_device_registry_user"),
    ("fix.device.quality.issue", "cd_device_registry.group_device_branch_manager"),
    ("fix.document.integrity.divergence", "cd_document_core.group_document_controller"),
    ("fix.driver", "cd_hse.group_hse_officer"),
    ("fix.equipment", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.audit", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.audit.line", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.issue", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.kit", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.kit.line", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.loss", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.oos", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.pm", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.pm.plan", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.retirement", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.transfer", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.usage", "cd_equipment_register.group_calibration_technician"),
    ("fix.equipment.verification", "cd_equipment_register.group_calibration_technician"),
    ("fix.esg.metric", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.esignature.wet.signature", "cd_contract_core.group_contract_manager"),
    ("fix.ewaste.battery", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.collection", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.manifest", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.manifest.line", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.ewaste.return", "cd_ewaste.group_ewaste_compliance_officer"),
    ("fix.graded.stock", "cd_wms_structure.group_inventory_controller"),
    ("fix.grc.control.test", "cd_grc.group_grc_control_tester"),
    ("fix.grc.ip.asset", "cd_grc.group_grc_legal"),
    ("fix.grc.licence", "cd_grc.group_grc_control_tester"),
    ("fix.grc.regulatory.change", "cd_grc.group_grc_officer"),
    ("fix.hse.hazard", "cd_hse.group_hse_officer"),
    ("fix.hse.notice.recipient", "cd_hse.group_hse_officer"),
    ("fix.iot.action", "cd_facility.group_operations_director"),
    ("fix.iot.action.part", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.adapter", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.alert", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.consent", "cd_rbac_ext.group_ws_service_orders"),
    ("fix.iot.device", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.downsample", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.file.batch", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.gap", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.health", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.retention.change", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.rule", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.stream", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.telemetry", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.telemetry.aggregate", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.telemetry.rollup", "cd_stream_registry.group_iot_admin"),
    ("fix.itsm.change", "cd_itsm.group_itsm_agent"),
    ("fix.itsm.ci", "cd_itsm.group_itsm_agent"),
    ("fix.itsm.licence", "cd_itsm.group_itsm_agent"),
    ("fix.itsm.problem", "cd_itsm.group_itsm_agent"),
    ("fix.jml.event", "cd_rbac_ext.group_access_approver"),
    ("fix.jml.permission.line", "cd_rbac_ext.group_access_approver"),
    ("fix.logistics.tariff", "cd_consignment.group_fix_logistics_manager"),
    # the one base.group_user read row declared in XML (not in a CSV)
    ("fix.loyalty.merge.transfer", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.campaign.hook", "cd_campaign.group_marketing_officer"),
    ("fix.loyalty.scheme", "cd_loyalty.group_loyalty_manager"),
    ("fix.maintenance.demand", "cd_equipment_register.group_equipment_custodian"),
    ("fix.mdm.dq.remediation", "cd_entity_config.group_mdm_domain_steward"),
    ("fix.mdm.steward", "cd_entity_config.group_mdm_domain_steward"),
    ("fix.ml.data.sufficiency", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.drift.observation", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.inference.run", "cd_field_service.group_fix_field_service_user"),
    ("fix.ml.m48.precision", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.model.version", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.performance.observation", "cd_ml_services.group_ml_data_scientist"),
    ("fix.ml.weights.revision", "cd_ml_services.group_ml_data_scientist"),
    ("fix.msp.alert.pause", "cd_msp_contract.group_msp_cab_member"),
    ("fix.msp.alert.rule", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.backup.job", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.change.record", "cd_msp_contract.group_msp_cab_member"),
    ("fix.msp.client.contact", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.cloud.subscription", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.dr.plan", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.dr.test", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.major.incident", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.onboarding", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.onboarding.step", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.oncall.shift", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.patch.policy", "cd_msp_contract.group_msp_cab_member"),
    ("fix.msp.patch.update", "cd_msp_contract.group_msp_cab_member"),
    ("fix.msp.review.action", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.roadmap.item", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.runbook", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.runbook.run", "cd_msp_contract.group_msp_engineer"),
    ("fix.msp.service.review", "cd_msp_contract.group_msp_engineer"),
    ("fix.notif.provider", "cd_contact_centre.group_cc_supervisor"),
    ("fix.partner", "cd_partner.group_fix_channel_kyc_officer"),
    ("fix.partner.authorisation", "cd_partner.group_fix_channel_officer"),
    ("fix.partner.conflict", "cd_partner.group_fix_channel_manager"),
    ("fix.platform.environment", "cd_entity_config.group_platform_admin"),
    ("fix.platform.release", "cd_entity_config.group_platform_admin"),
    ("fix.predictive.maintenance", "cd_stream_registry.group_iot_admin"),
    ("fix.project", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.benefit", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.billing", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.budget.line", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.change", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.lesson", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.milestone", "cd_ppm.group_ppm_project_manager"),
    ("fix.project.template", "cd_ppm.group_ppm_project_manager"),
    ("fix.qms.certification", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.gate", "cd_qms_process.group_qms_quality_manager"),
    ("fix.referral", "cd_partner.group_fix_channel_officer"),
    ("fix.refurb.markdown", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.refurb.qa", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.refurb.qa.test", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.refurb.return", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.refurb.writeoff", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.refurbishment", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.rental.asset", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.billing", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.charge.approval", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.condition", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.condition.photo", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.damage", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.deposit", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.deposit.reduction", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.exposure.override", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.extension", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.kit", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.loss", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.pm.plan", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.redeployment", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.reservation", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.retirement", "cd_rental_asset.group_rental_cfo"),
    ("fix.rental.swap", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.turnaround", "cd_rental_asset.group_rental_finance"),
    ("fix.rental.waiver.plan", "cd_rental_asset.group_rental_finance"),
    ("fix.reorder.rule", "cd_wms_structure.group_storekeeper"),
    ("fix.report.subscription", "base.group_system"),
    ("fix.revenue.schedule", "account.group_account_manager"),
    ("fix.rider.certification", "cd_consignment.group_fix_logistics_manager"),
    ("fix.rule.simulation", "cd_workflow_engine.group_doa_administrator"),
    ("fix.runbook", "cd_entity_config.group_platform_admin"),
    ("fix.safety.committee.meeting", "cd_hse.group_hse_officer"),
    ("fix.service.order.device.hold", "cd_device_registry.group_device_quality_manager"),
    ("fix.service.order.recheck", "cd_device_registry.group_device_quality_manager"),
    ("fix.site.asset", "cd_facility.group_branch_operations_lead"),
    ("fix.site.lease.extract", "cd_facility.group_branch_operations_lead"),
    ("fix.site.lease.schedule", "cd_facility.group_branch_operations_lead"),
    ("fix.site.licence", "cd_facility.group_branch_operations_lead"),
    ("fix.site.licence.renewal", "cd_facility.group_facility_manager"),
    ("fix.site.pm", "cd_facility.group_branch_operations_lead"),
    ("fix.site.project", "cd_facility.group_branch_operations_lead"),
    ("fix.site.risk.exception", "cd_facility.group_branch_operations_lead"),
    ("fix.site.utility", "cd_facility.group_branch_operations_lead"),
    ("fix.stamp.duty.schedule", "cd_entity_config.group_dofa_tier_3"),
    ("fix.stock.backorder", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.class.change", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.consumption", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.exposure.policy", "cd_storefront.group_fix_storefront_operator"),
    ("fix.stock.recall", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.receipt", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.receipt.line", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.reservation", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.rtv", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.transfer", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.uncosted.release", "cd_wms_structure.group_inventory_controller"),
    ("fix.stock.van.recon", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.van.recon.line", "cd_wms_structure.group_storekeeper"),
    ("fix.storefront.cart", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.cart.line", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.cod.rule", "cd_storefront.group_fix_storefront_payment_officer"),
    ("fix.storefront.corporate.account", "cd_storefront.group_fix_storefront_operator"),
    ("fix.storefront.order", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.order.change", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.order.line", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.promotion.use", "cd_storefront.group_fix_storefront_merchandiser"),
    ("fix.storefront.recovery.attempt", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.storefront.return", "cd_storefront.group_fix_storefront_operator"),
    ("fix.storefront.return.line", "cd_storefront.group_fix_storefront_operator"),
    ("fix.storefront.rma", "cd_storefront.group_fix_storefront_operator"),
    ("fix.storefront.service.booking", "cd_storefront.group_fix_storefront_assisted_sales"),
    ("fix.subscription.adjustment", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.autopay", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.autopay.attempt", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.churn", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.lifecycle", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.line", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.line.tier", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.proration", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.schedule", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.schedule.period", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.usage", "cd_subscription.group_subscription_officer"),
    ("fix.telematics.device", "fleet.fleet_group_user"),
    ("fix.tradein.harvest", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.tradein.intake.check", "cd_rbac_ext.group_ws_front_desk"),
    ("fix.tradein.price.grid", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.tradein.provenance", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.tradein.request", "cd_rbac_ext.group_ws_front_desk"),
    ("fix.tradein.valuation", "cd_tradein.group_refurb_pricing_manager"),
    ("fix.tradein.warranty", "cd_device_registry.group_warranty_officer"),
    ("fix.vehicle.assignment", "cd_vehicle_ext.group_logistics_manager"),
    ("fix.vehicle.document", "fleet.fleet_group_user"),
    ("fix.vehicle.document.renewal", "fleet.fleet_group_user"),
    ("fix.vehicle.telemetry", "fleet.fleet_group_user"),
    ("fix.wms.bin.block.log", "cd_wms_structure.group_inventory_controller"),
    ("fix.wms.carton", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.count.plan", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.crossdock", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.device", "cd_wms_structure.group_warehouse_supervisor"),
    ("fix.wms.dock", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.floor.count", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.handling.unit.line", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.move", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.operative", "cd_wms_structure.group_warehouse_supervisor"),
    ("fix.wms.outbound.demand", "cd_wms_structure.group_storekeeper"),
    ("fix.wms.productivity.run", "cd_wms_structure.group_warehouse_supervisor"),
    ("fix.wms.putaway", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.putaway.exception", "cd_wms_structure.group_storekeeper"),
    ("fix.wms.return.receipt", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.scan.event", "cd_wms_structure.group_inventory_controller"),
    ("fix.wms.slot.load", "cd_wms_structure.group_warehouse_supervisor"),
    ("fix.wms.substitution", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.task", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.wave", "cd_wms_structure.group_warehouse_operator"),
    ("fix.wms.wave.line", "cd_wms_structure.group_warehouse_operator"),
    ("fix.workflow.instance", "cd_workflow_engine.group_doa_administrator"),
    ("fix.workflow.intervention", "cd_entity_config.group_platform_admin"),
]

# base.group_user rows kept as self-service: each is narrowed by a READ rule
SELF_SERVICE = [
    "fix.purchase.order",
    "fix.purchase.order.line",
    "fix.vendor.invoice.approval",
    "fix.hse.capa",
    "fix.hse.fitness.status",
    "fix.statutory.accident.register",
    "fix.ppe.issue",
    "fix.job.requisition",
    "fix.itsm.asset",
    "fix.project.task",
    "fix.project.gate",
    "fix.bi.exploration",
    "fix.service.account",
    "fix.esignature.envelope",
    "fix.esignature.signer",
    "fix.access.certification",
    "fix.knowledge.review",
    "fix.project.risk",
    "fix.project.deliverable",
    "fix.price.explanation",
    "fix.data.contract",
]


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R5 Read Scope %d" % n,
                "login": "r5.read.scope.%d@scope.test" % n,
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


def test_r5_a_plain_employee_no_longer_reads_the_moved_registers(odoo_env):
    plain = _user(odoo_env)
    still = [model for model, _role in MOVED if not _refused(odoo_env, model, plain)]
    assert not still, "a plain employee still reads: %s" % ", ".join(still)


@pytest.mark.parametrize("model, role", MOVED)
def test_r5_the_role_that_works_the_register_still_reads_it(odoo_env, model, role):
    holder = _user(odoo_env, role)
    assert not _refused(odoo_env, model, holder), "%s lost read on %s" % (role, model)


@pytest.mark.parametrize("model", SELF_SERVICE)
def test_r5_a_self_service_row_is_narrowed_on_read(odoo_env, model):
    plain = _user(odoo_env)
    # the ACL row stays (the employee reaches their own rows) ...
    assert not _refused(odoo_env, model, plain)
    # ... and an own-record rule that applies to READ narrows it for them: for
    # the plain employee each such rule evaluates to a real filter, never to
    # "every row"
    Rule = odoo_env["ir.rule"].with_user(plain)
    rules = (
        odoo_env["ir.rule"]
        .sudo()
        .search([("model_id.model", "=", model), ("perm_read", "=", True), ("active", "=", True)])
        .filtered(lambda r: "user" in (r.domain_force or ""))
    )
    applying = rules.filtered(lambda r: not r.groups or (r.groups & plain.all_group_ids))
    assert applying, "%s carries no own-record READ rule for a plain employee" % model
    ctx = Rule._eval_context()
    for rule in applying:
        domain = Domain(safe_eval(rule.domain_force, ctx))
        assert not domain.is_true(), "%s: rule %s lets a plain employee read every row" % (
            model,
            rule.name,
        )
    narrowed = Domain(Rule._compute_domain(model, "read"))
    assert not narrowed.is_true()
