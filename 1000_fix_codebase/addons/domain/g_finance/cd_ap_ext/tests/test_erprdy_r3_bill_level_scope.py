# ERP readiness round-3 journeys (2 Dec 2026), NEW-1 (P2, owner decision 2).
#
# A plain employee read every vendor-bill approval level of their operating
# units (bill reference, gross, state): the "routed to or raised by me" rule
# was a base.group_user rule, OR-ed with the generated operating-unit rule of
# the same group, which cancelled it; and base.group_user could write the
# levels. A plain employee now reads only the levels routed to or raised by
# them and writes none; AP, finance and the routed approvers keep working.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_ap_ext.tests.bill_routing_helpers import bill_level, bill_task
from odoo.addons.cd_ap_ext.tests.test_a08_m52_controls import bill, c  # noqa: F401
from odoo.exceptions import AccessError

pytestmark = [pytest.mark.financial]

LEVEL = "fix.vendor.invoice.approval"


def test_a_plain_employee_reads_no_level_of_another_bill(c):
    b = bill(c, 10000.0)
    b.with_user(c.acc1).action_submit_approval()
    b.with_user(c.acc1).action_request_approval(justification="month-end spares")
    level = bill_level(b)
    assert level
    assert not c.env[LEVEL].with_user(c.plain).search([("id", "=", level.id)])
    with pytest.raises(AccessError):
        level.with_user(c.plain).read(["bill_id", "state"])
    with pytest.raises(AccessError):
        c.env[LEVEL].with_user(c.plain).check_access("write")
    # the AP / finance roles read it, and the routed approver decides it
    assert c.env[LEVEL].with_user(c.acc1).search([("id", "=", level.id)])
    assert c.env[LEVEL].with_user(c.mgr).search([("id", "=", level.id)])
    bill_task(b, c.acc2).with_user(c.acc2).action_approve()
    b.invalidate_recordset()
    assert level.state == "approved" and b.approval_state == "approved"
