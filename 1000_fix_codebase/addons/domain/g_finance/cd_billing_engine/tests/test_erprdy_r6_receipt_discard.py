# ERP readiness round 6 (FIN4 NEW-FIN4-2): a draft AR receipt captured in
# error could not be got rid of - no cancel action, and no group may delete
# a receipt. The AR accountant now discards a DRAFT, unposted, unallocated
# receipt with a reason (the round-3 vendor-bill discard, mirrored); it stays
# on record as Discarded. A confirmed receipt is reversed through its own
# path, and a basic employee or a billing clerk cannot discard.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_billing_engine.tests.test_a08_m20_controls import (  # noqa: F401 (fixture)
    as_,
    c,
    c_raw,
    rcpt,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


def test_the_ar_accountant_discards_a_draft_receipt_with_a_reason(c):
    r = rcpt(c, c.acct, 1500.0, confirm=False)
    assert r.state == "draft"
    with pytest.raises(UserError, match="Say why"):
        r.with_user(c.acct).action_discard_draft("  ")
    r.with_user(c.acct).action_discard_draft("duplicate of the counter receipt")
    assert r.state == "discarded" and r.discard_reason == "duplicate of the counter receipt"
    assert not r.posted_move_id
    assert any("discarded" in (m.body or "") for m in r.message_ids)
    # a discarded receipt can no longer be confirmed
    with pytest.raises(UserError):
        r.with_user(c.acct).action_confirm()


def test_a_confirmed_receipt_is_not_discarded(c):
    r = rcpt(c, c.acct, 900.0)
    assert r.state == "confirmed"
    with pytest.raises(UserError, match="only a draft"):
        r.with_user(c.acct2).action_discard_draft("wrong customer")
    assert r.state == "confirmed"


def test_only_the_ar_accountant_discards(c):
    r = rcpt(c, c.acct, 700.0, confirm=False)
    for user in (c.plain, c.billing):
        with pytest.raises((AccessError, UserError)):
            as_(c, user)["fix.ar.receipt"].browse(r.id).action_discard_draft("duplicate")
    assert r.state == "draft"
