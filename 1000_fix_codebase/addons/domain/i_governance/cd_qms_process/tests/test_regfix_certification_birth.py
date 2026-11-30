"""Regression 1 Dec 2026: the certificate number and validity of a new
certification row.

A1-F08 (22 Nov) froze certificate_no and valid_until after creation, but the
guard refused them AT creation as well: the M23 form offered two inputs the
server never accepted, and a Quality Manager could record neither on the
workspace. They are now recorded on the new row by the Quality Manager only and
stay frozen afterwards.
"""

from datetime import timedelta

import pytest
from odoo import fields
from odoo.exceptions import AccessError, UserError

from .test_a10_q1_q2_q3_controls import _MW, p03, w  # noqa: F401

MODEL = "fix.qms.certification"


def _vals(env, **kw):
    today = fields.Date.context_today(env[MODEL])
    vals = {
        "name": "REGFIX ISO 9001 surveillance",
        "audit_type": "surveillance",
        "audit_date": str(today),
        "certificate_no": "BD-QMS-2026-117",
        "valid_until": str(today + timedelta(days=365)),
    }
    vals.update(kw)
    return vals


def test_the_quality_manager_records_number_and_validity_on_the_new_row(w):  # noqa: F811
    out = p03(w, _MW, user=w.qm, model=MODEL, values=_vals(w.env))
    assert "error" not in out, out
    cert = w.env[MODEL].browse(out["id"])
    assert cert.certificate_no == "BD-QMS-2026-117"
    assert cert.valid_until == cert.audit_date + timedelta(days=365)
    assert cert.result == "pending"
    # frozen once the row exists (A1-F08): through the screen and the ORM
    out = p03(
        w,
        _MW,
        user=w.qm,
        model=MODEL,
        record_id=cert.id,
        values={"valid_until": str(cert.audit_date + timedelta(days=3650))},
    )
    assert "error" in out, out
    with pytest.raises(UserError), w.env.cr.savepoint():
        cert.with_user(w.qm).write({"certificate_no": "FORGED"})
    cert.invalidate_recordset()
    assert cert.certificate_no == "BD-QMS-2026-117"


def test_nobody_else_records_them_and_the_form_offers_them_only_at_birth(w):  # noqa: F811
    Cert = w.env[MODEL]
    # the certification register is the Quality Manager's (ACL and the
    # creation check behind it)
    with pytest.raises((UserError, AccessError)), w.env.cr.savepoint():
        Cert.with_user(w.clerk).create(_vals(w.env))
    # the result is never typed at creation either, by anyone
    with pytest.raises(UserError), w.env.cr.savepoint():
        Cert.with_user(w.qm).create(_vals(w.env, result="passed"))
    # a row without them is created as before; empty inputs record nothing
    plain = Cert.with_user(w.qm).create(_vals(w.env, certificate_no=False, valid_until=False))
    assert not plain.certificate_no and not plain.valid_until
    # the form: open on a new row, locked on a saved one
    birth = {"certificate_no", "valid_until"}
    assert not birth & Cert.browse()._fix_form_locked_fields()
    assert birth <= plain._fix_form_locked_fields()
