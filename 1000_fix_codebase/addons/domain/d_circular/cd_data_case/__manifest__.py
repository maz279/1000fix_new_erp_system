# cd_data_case — M06 (P09).
{
    "name": "1000FiX Data Services & Secure Data Handling",
    "summary": "M06: Data Services & Secure Data Handling (CD-M06-01)",
    "description": """
CD-M06-01 (P09) — Data Services & Secure Data Handling.

Built on the existing estate (the layered model: compose, never
duplicate). AS-02 chatter + AS-03 company/OU on every transactional
model; AS-10 Monetary on every money field; events registered (AS-08).
""",
    "version": "19.0.2.1.10",
    "license": "LGPL-3",
    "author": "1000FiX Services Ltd",
    "category": "Data Services & Secure Data Handling",
    "depends": [
        "base",
        "mail",
        "cd_entity_config",
        "cd_party_master",
        "cd_device_registry",
        "cd_event_outbox",
        # ERP readiness 30 Nov: the credit hand-over and the retention hold
        # are routed M63 approvals (fix.approvable.mixin)
        "cd_workflow_engine",
        # A02 lead gaps M06-N7 (FR-DTS-026): the recovery equipment is the M45 register
        "cd_equipment_register",
    ],
    "data": [
        "security/cd_data_case_groups.xml",
        "security/fix_isolation_rules.xml",
        "security/ir.model.access.csv",
        "security/fix_data_case_a02r2_rules.xml",
        # A02 independent audit (30 Nov 2026) M06-N1: the D18 reduced-fee decision
        "security/fix_data_case_a02_independent_rules.xml",
        # A02 lead gaps (1 Dec 2026) M06-N7: equipment used and direct costs per case
        "security/fix_data_case_costing_rules.xml",
        "data/ir_sequence_data.xml",
        "data/ir_cron.xml",
        "data/fix_data_case_a02r2_data.xml",
        "views/cd_data_case_views.xml",
    ],
    "installable": True,
    "application": False,
    "x_cd_id": "CD-M06-01",
    "x_module_id": "M06",
    "x_wave": "W6",
    "x_owner": "Data Services & Secure Data Handling",
    "x_category": "Phase9",
    "x_tier": "T9",
}
