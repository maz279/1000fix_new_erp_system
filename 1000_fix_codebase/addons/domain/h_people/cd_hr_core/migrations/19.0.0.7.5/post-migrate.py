# cd_hr_core 19.0.0.7.5 (folder renamed from 19.0.0.7.4 at the int5 merge so it runs) - ERP readiness round 2 (N2/N3): stamp the employee
# work contacts hr already created as internal (res.partner
# fix_internal_work_contact, cd_party_master).
#
# A work contact created before this version carries no stamp, so without this
# step the system-party context would no longer reach it (an office landline
# would be refused on the next work phone change) and a walk-in giving that
# number would still be matched to the employee. Stamped: a partner that is
# some employee's work contact, belongs to no user (a user's own partner is
# covered by the user link), and does not trade (no organisation, no customer
# or vendor rank, no external party role). Idempotent.
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Partner = env["res.partner"].with_context(active_test=False)
    employees = (
        env["hr.employee"]
        .with_context(active_test=False)
        .search([("work_contact_id", "!=", False)])
    )
    candidates = employees.mapped("work_contact_id").with_context(active_test=False)
    stamp = Partner.browse()
    for partner in candidates:
        if partner.fix_internal_work_contact or partner.user_ids:
            continue
        if partner._fix_is_trading_party():
            continue
        stamp |= partner
    if stamp:
        stamp.write({"fix_internal_work_contact": True})
    _logger.info(
        "cd_hr_core: %d employee work contacts stamped internal (%d candidates)",
        len(stamp),
        len(candidates),
    )
