# ERP readiness round-3 journeys (2 Dec 2026), PPL3-2 (P3, role holder).
#
# The Statutory Notifier sends the DIFE and Department of Labour notices of a
# reportable accident, but could not record the BLR 2015 r.69(1) instant
# notices (fix.hse.notice.recipient: HSE Officer only), so the register could
# not close until an HSE officer typed them in for the notifier. The notifier
# now records and corrects them; removing a line stays the HSE officer's.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo import fields
from odoo.addons.cd_hse.models.fix_hse_notice import NOTICE_AUTHORITIES
from odoo.addons.cd_hse.tests.test_a09_hse_controls import _serious, x  # noqa: F401
from odoo.exceptions import AccessError


def test_the_notifier_records_the_instant_notices(x):
    incident = _serious(x)
    reg = incident.statutory_record_id
    assert reg
    Recipient = x.env(user=x.notifier.id)["fix.hse.notice.recipient"]
    lines = Recipient.browse()
    for code, _label in NOTICE_AUTHORITIES:
        lines |= Recipient.create(
            {
                "register_id": reg.id,
                "authority": code,
                "notified_on": fields.Datetime.now(),
                "reference": "r.69(1) call",
            }
        )
    assert len(lines) == len(NOTICE_AUTHORITIES)
    lines[:1].write({"reference": "IG duty officer, ack 0042"})
    assert lines[:1].reference == "IG duty officer, ack 0042"
    with pytest.raises(AccessError):
        lines[:1].unlink()
    # a plain employee records none
    with pytest.raises(AccessError):
        x.env(user=x.plain.id)["fix.hse.notice.recipient"].create(
            {"register_id": reg.id, "authority": "hospital", "reference": "x"}
        )
