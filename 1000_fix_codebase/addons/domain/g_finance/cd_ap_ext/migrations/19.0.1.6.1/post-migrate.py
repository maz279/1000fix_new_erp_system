# ERP readiness wave (30 Nov 2026), fin stream D2: a payment run's payment
# never reconciled the bills it paid, so the AP proof counted paid bills as
# open. Reconcile the payable lines of every posted payment-run payment with
# the bills (and netted notes) it paid. Idempotent: reconciled lines are
# skipped by reconcile_payables.
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    from odoo.addons.cd_ap_ext.models.ap_gl import reconcile_payables

    env = api.Environment(cr, SUPERUSER_ID, {})
    lines = env["fix.payment.run.line"].search([("state", "=", "paid"), ("move_id", "!=", False)])
    done = 0
    for line in lines:
        docs = line.bill_ids.mapped("move_id") | line.note_ids.mapped("move_id")
        if not docs:
            continue
        try:
            with cr.savepoint():
                reconcile_payables(env, line.move_id, docs)
                done += 1
        except Exception as exc:  # one line must not stop the upgrade
            _logger.warning("D2: payment run line %s not reconciled: %s", line.id, exc)
    _logger.info(
        "D2: reconciled %d of %d paid payment-run lines with their bills", done, len(lines)
    )
