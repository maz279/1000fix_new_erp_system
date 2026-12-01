# ruff: noqa: I001 - import order is Odoo load order: a file that _inherits a
# model must import after the file defining it. Do not alphabetise.
# cd_service_order — M01 Service Order Management (P04-M03)
from . import (
    fix_device_history_ext,
    fix_estimate,
    fix_fault_code,
    fix_qc_checklist,
    fix_service_order,
    fix_service_order_fault,
    fix_sla_policy,
    fix_so_approval,
    fix_work_order,
    fix_work_order_part_m15,
)

# S9 SLA instance engine: extends fix.sla.policy, so it imports after the
# module that defines it.
from . import fix_sla_instance

# A03 audit M33-5: party.merged consumers; extends fix.service.order and
# fix.device, so it imports after them.
from . import fix_party_merge_consumer

# A02 audit B2 / M01-P2: hand-back consumers and the abandoned-device cron;
# extends fix.service.order, so it imports after it.
from . import fix_service_order_handback

# D-11: the close gate refuses billed estimate parts that never left stock;
# extends fix.service.order, so it imports after it.
from . import fix_service_order_parts_gate

# G12: the billed-part-not-fitted exemption (routed M63 approval); extends
# fix.service.order and the D-11 gate above, so it imports after them.
from . import fix_so_part_exemption

# M01 capture audit (2026-11-17): the SLA escalation matrix; extends
# fix.sla.policy and fix.sla.kpi.instance (and its breach cron) and calls
# fix.service.order._fix_branch_users, so it imports after all of them.
from . import fix_sla_escalation

# M37 capture audit, third pass (2026-11-19): the symptom / root-cause
# taxonomy and the fault <-> operation mapping; extends fix.fault.code and
# fix.catalogue.item, so it imports after fix_fault_code.
from . import fix_fault_taxonomy

# isort: split
# A02 ERP audit (2026-11-19): settlement top-up / cap / verified refund /
# B2B credit release. Overrides methods of fix_service_order, so it imports
# LAST. Keep it last.
from . import fix_so_settlement_ext

# isort: split
# A02 ERP audit pass 2 (20 Nov 2026): supervisor corrections, the close and
# uncollected-device crons, the on-site completion (D4) and the M15 part
# reservation. Reads the settlement rules above, so it imports after them.
from . import fix_so_a02r2

# isort: split
# A02 independent audit AUD1 (30 Nov 2026): cost and margin, OU stamping, the
# warranty hand-over and the estimate stock-line item rule. Imports last.
from . import fix_so_aud1

# isort: split
# A02 lead gaps (1 Dec 2026) M01-N12: the D26 estimate thresholds from the M63
# rule book; overrides fix.estimate's threshold readers, so it imports last.
from . import fix_so_d26
