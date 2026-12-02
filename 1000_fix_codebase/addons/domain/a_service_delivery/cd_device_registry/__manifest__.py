# cd_device_registry — M17 Device & Customer Asset Registry core (P04-M01, MV-05).
# Every W1 module (M01, M04) depends on this — the device IS the transacting entity.
{
    "name": "1000FiX Device Registry",
    "summary": "Device and customer asset registry: serial/IMEI uniqueness, warranty status, ownership transfer, device history (M17-core, MV-05)",
    "description": """
CD-M17-nn: the device registry core (M17, W1 per MV-05).

THE identity model: serial number and IMEI uniqueness with duplicate detection.
Warranty status (consumed by M09 in Phase 7). Ownership and transfer-of-ownership
(exposed to customers via portal P01 in Phase 5). Device history — every service
order against a device, permanently.
""",
    "version": "19.0.1.2.5",
    "license": "LGPL-3",
    "author": "1000FiX Services Ltd",
    "category": "Service Delivery/Registry",
    "depends": [
        "base",
        "mail",
        "cd_entity_config",
        "cd_catalogue",
        "cd_party_master",
        "cd_document_core",
        "cd_event_outbox",
        "cd_employee_core",
        # routed approvals (fix.approvable.mixin), owner decision 4
        "cd_workflow_engine",
    ],
    "data": [
        "security/fix_device_registry_groups.xml",
        "security/fix_isolation_rules.xml",
        "security/ir.model.access.csv",
        # A07 P1 (2026-11-04): satellite rows follow their device's scope.
        "security/fix_device_registry_rules.xml",
        # M17 capture pass 2 (2026-11-19): the new registers follow their device.
        "security/fix_device_capture_rules.xml",
        "data/ir_sequence.xml",
        # A07 P1: warranty expiry and maintenance-due jobs.
        "data/ir_cron.xml",
        # A03 audit W1: party.merged consumer (re-points are logged).
        "data/fix_party_merge_consumers.xml",
        # A02 audit B4: warranty expiry.
        "data/fix_warranty_expiry_cron.xml",
        # M17 capture pass 2: sequences and the stewardship sweep.
        "data/fix_device_capture_data.xml",
        # A07 ERP audit (2026-11-20): circular-economy, M15 and timeline
        # consumers, and the dormancy job.
        "data/fix_device_erp_data.xml",
        "views/fix_device_views.xml",
    ],
    "installable": True,
    "application": False,
    "x_cd_id": "CD-M17-01",
    "x_module_id": "M17",
    "x_wave": "W1",
    "x_owner": "Service Delivery",
    "x_category": "A_Service_Delivery_and_Operations",
    "x_tier": "T2",
}
