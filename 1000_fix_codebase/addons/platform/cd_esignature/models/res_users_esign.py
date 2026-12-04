# ERP readiness round 5 (owner decision 2, read scope role-based): an
# envelope and its signer rows are self-service. The document and the
# commercial roles that send envelopes read every one; anyone else reads the
# envelopes they are asked to sign (their partner is a signer) or raised.
from odoo import models

ESIGN_ALL_READERS = (
    "base.group_system",
    "cd_document_core.group_document_controller",
    "cd_document_core.group_document_records",
    # soft: the commercial roles that send contract / quotation envelopes
    "cd_contract_core.group_contract_officer",
    "cd_contract_core.group_contract_manager",
    "cd_quotation.group_quotation_user",
    "cd_quotation.group_quotation_manager",
)


class ResUsers(models.Model):
    _inherit = "res.users"

    def fix_esign_reads_all(self):
        """True for the roles that work the envelope register. Used by the
        GLOBAL read rules in fix_esignature_r5_rules.xml (a group rule would be
        OR-ed with the operating-unit rule of base.group_user)."""
        self.ensure_one()
        groups = [self.env.ref(x, raise_if_not_found=False) for x in ESIGN_ALL_READERS]
        return any(g and g in self.sudo().all_group_ids for g in groups)
