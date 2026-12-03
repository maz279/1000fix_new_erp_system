# ERP readiness round 4 (3 Dec 2026, fin3 ASOF-CANCEL): an invoice cancelled
# or a receipt reversed AFTER an as-of day still counts on that day's AR
# proof / ageing / snapshot. The new cancelled_date / reversed_date of the
# rows cancelled or reversed before this version is the date of the GL
# mirror they posted (ref "CANCEL INV <name> — ..." / "REVERSAL: RCT <name>
# — ..."), else the Dhaka day of their last write.
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE fix_ar_invoice i
           SET cancelled_date = COALESCE(
                 (SELECT m.date FROM account_move m
                   WHERE m.company_id = i.company_id
                     AND m.ref LIKE 'CANCEL INV ' || i.name || ' — %%'
                     AND m.state = 'posted'
                   ORDER BY m.id DESC LIMIT 1),
                 (i.write_date AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Dhaka')::date)
         WHERE i.state = 'cancelled' AND i.cancelled_date IS NULL
        """
    )
    _logger.info("cancelled_date set on %s cancelled AR invoice(s)", cr.rowcount)
    cr.execute(
        """
        UPDATE fix_ar_receipt r
           SET reversed_date = COALESCE(
                 (SELECT m.date FROM account_move m
                   WHERE m.company_id = r.company_id
                     AND m.ref LIKE 'REVERSAL: RCT ' || r.name || ' — %%'
                     AND m.state = 'posted'
                   ORDER BY m.id DESC LIMIT 1),
                 (r.write_date AT TIME ZONE 'UTC' AT TIME ZONE 'Asia/Dhaka')::date)
         WHERE r.state = 'reversed' AND r.reversed_date IS NULL
        """
    )
    _logger.info("reversed_date set on %s reversed AR receipt(s)", cr.rowcount)
