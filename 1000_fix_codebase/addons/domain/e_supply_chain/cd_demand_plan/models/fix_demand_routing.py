# fix_demand_routing - the M43 approvals go through the M63 approval engine
# (ERP readiness wave, 30 Nov 2026, owner decision 4: every approve button is
# a routed request).
#
# Before this, a Demand Plan Approver pressed Approve on a forecast, a plan, a
# rebalance, an NPI or EOL recommendation, a van par, a network policy or a
# provisional demand directly: no request, no named approver, no SLA, no
# delegate, no history. Now the planner requests the approval, the engine
# routes it to the coded approver group (minus the creator, the requester and
# whoever last prepared the inputs), and the approver decides it from the M63
# inbox. The record's own approve method still runs, in the approver's
# environment, so every role and segregation-of-duties check stays.
#
# None of these records carries a DOFA amount ladder in the specification, so
# the request is single-tier (the coded group). The EOL last-time buy keeps its
# own two-key rule (BRU-DPL-14): above the value threshold the first approval
# opens a second request at the CFO tier.
from odoo import models

from .fix_demand_common import APPROVER


class FixDemandRoutedMixin(models.AbstractModel):
    """An M43 record whose approval is a routed M63 request."""

    _name = "fix.demand.routed.mixin"
    _description = "M43 Routed Approval"
    _inherit = ["fix.scm.routed.mixin"]

    _approval_group = APPROVER

    def _approval_excluded(self):
        """Nor whoever last prepared or proposed the inputs: the record's own
        two-person rule refuses them, so a task routed to them is dead."""
        excluded = super()._approval_excluded()
        for fname in ("prepared_by_id", "proposed_by_id"):
            if fname in self._fields:
                excluded |= self[fname]
        return excluded.sudo()
