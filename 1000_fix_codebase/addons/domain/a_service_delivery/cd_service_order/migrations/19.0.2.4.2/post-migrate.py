# A02 independent audit AUD1 (30 Nov 2026).
#
# M01-N12 (FR-SRM-002): the service-order reference is a gap-free sequence.
#   The record is noupdate, so the XML change reaches only a fresh install;
#   an existing database switches here, keeping the next number it would
#   have issued (the standard sequence's actual next value, read before the
#   PostgreSQL sequence is dropped).
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    seq = env.ref("cd_service_order.seq_fix_service_order", raise_if_not_found=False)
    if seq and seq.implementation != "no_gap":
        next_number = seq.number_next_actual
        seq.write({"implementation": "no_gap", "number_next": next_number})
        _logger.info("cd_service_order: SO sequence is gap-free from %s", next_number)
    # M01-N5: the OU backfill is NOT run here: order OU scoping is an owner
    # switch (cd_service_order.order_ou_scoping); turning it on runs
    # fix.service.order._fix_backfill_operating_units().
