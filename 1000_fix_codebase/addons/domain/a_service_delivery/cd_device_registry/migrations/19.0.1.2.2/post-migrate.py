# A02 independent audit M02-N8: M02 publishes "field.order.completed"; the M17
# consumer row is noupdate, so an existing database keeps the old name
# "field_order.completed" and the field visit never reaches the timeline.
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute(
        """
        UPDATE fix_event_consumer c SET event_type = 'field.order.completed'
          FROM ir_model_data d
         WHERE d.module = 'cd_device_registry'
           AND d.name = 'consumer_field_order_completed_device'
           AND d.model = 'fix.event.consumer'
           AND d.res_id = c.id
           AND c.event_type = 'field_order.completed'
        """
    )
    _logger.info("M17 field visit consumer renamed on %s row(s)", cr.rowcount)
