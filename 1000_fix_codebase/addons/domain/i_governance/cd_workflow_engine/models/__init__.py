# cd_workflow_engine models.
from . import fix_workflow_engine, fix_workflow_ops

# isort: split
# The approval engine extends fix.approval.matrix and fix.workflow.task,
# so it must load after the two modules that define them.
from . import fix_approval_engine

# isort: split
# ERP readiness round 5 (owner decision 2): the record-level read scope of
# fix.approval.request / fix.approval.history (extends the engine's models).
from . import fix_approval_read_scope

# isort: split
# ERP readiness (owner decision 4): routes the cd_entity_config decisions
# (organisation change, DR drill sign-off) through the engine; needs the
# approvable mixin and the matrix above.
from . import fix_platform_routing

# isort: split
# The M63 capture audit (2026-11-18) extends fix.automation, fix.approval.matrix
# and fix.workflow.instance from the three files above, so it loads last.
from . import fix_m63_capture
