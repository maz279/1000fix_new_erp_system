# ERP readiness round-3 journeys (2 Dec 2026), finance (P3).
#
# An accountant who keyed a vendor bill twice could not get rid of the draft
# duplicate: the bill has no cancel, and only an Accounting Administrator may
# delete one. AP (the AP clerk, the accountant) now discards a DRAFT,
# unposted bill with a reason; it stays on record as Discarded, the duplicate
# check no longer counts it, and posted / submitted bills are unchanged.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_ap_ext.tests.test_a08_m52_controls import bill, c  # noqa: F401
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


@pytest.mark.parametrize("who", ["acc1", "bill"])
def test_ap_discards_a_draft_duplicate_bill(c, who):
    first = bill(c, 5000.0, ref="R3-DUP-%s" % who)
    dup = bill(c, 5000.0, ref="R3-DUP-%s" % who)
    assert first in dup._duplicates()
    actor = getattr(c, who)
    with pytest.raises(UserError, match="Say why"):
        dup.with_user(actor).action_discard_draft("")
    dup.with_user(actor).action_discard_draft(reason="duplicate of the first keying")
    assert dup.approval_state == "cancelled" and dup.discard_reason
    assert dup not in first._duplicates()
    assert dup.approval_log_ids.filtered(lambda r: r.action == "discard").user_id == actor


def test_only_a_draft_bill_is_discarded_and_only_by_ap(c):
    b = bill(c, 5000.0, ref="R3-DISC-SUB")
    with pytest.raises(AccessError):
        b.with_user(c.plain).action_discard_draft(reason="not mine")
    b.with_user(c.acc1).action_submit_approval()
    with pytest.raises(UserError, match="only a draft"):
        b.with_user(c.acc1).action_discard_draft(reason="too late")
    assert b.approval_state == "to_approve"
