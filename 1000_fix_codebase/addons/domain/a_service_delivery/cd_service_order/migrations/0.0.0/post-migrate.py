# M01-N12 (FR-SRM-002) guard: the service-order reference stays gap-free.
#
# Odoo runs a 0.0.0 script on every version increase of the module, whatever
# the number. The switch in migrations/19.0.2.4.2 runs only for databases
# upgraded from below 2.4.2. A database built on the 30 Nov readiness branch,
# which had already moved the module to 2.4.2 without that script, skipped it
# and kept a standard (gappy) sequence. This guard closes that hole for every
# database and every future version number. It is idempotent: a no_gap
# sequence is left alone. The switch keeps the next number the standard
# sequence would have issued.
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
        _logger.info(
            "cd_service_order: SO sequence made gap-free from %s (0.0.0 guard)", next_number
        )
