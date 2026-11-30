# ruff: noqa: F811 (the c / p03 fixtures are imported, and named as test parameters)
# ERP readiness wave (30 Nov 2026).
#
# M13 (P2): the Condition Inspection Report form never opened. The workspace
# form declares the outbound photographs as a read-only child grid, and the
# engine serves a grid only from a one2many; `outbound_photo_ids` was a
# computed Many2many, so /p03/model/form refused the WHOLE form ("This form's
# child grid is not a one2many") and no condition report could be captured.
#
# Also: the exposure override is already a routed M63 approval (proved here),
# and owner decision 2 keeps a customer's credit exposure to finance.
import base64
import types

import pytest
from odoo.addons.cd_rental_asset.tests.test_a05_m13_controls import (  # noqa: F401
    _PNG,
    _user,
    c,
    p03,
    res,
    sign,
    walk,
)
from odoo.exceptions import AccessError, UserError

COND = "fix.rental.condition"
PHOTO = "fix.rental.condition.photo"
# what M13-form-condition (cd_p03_portal/static/src/a05/m13.js) asks for
FORM_FIELDS = [
    {"name": "name"},
    {"name": "reservation_id"},
    {"name": "report_type"},
    {"name": "grade"},
    {"name": "notes", "type": "text"},
    {"name": "reported_on"},
]
GRIDS = [
    {
        "field": "photo_ids",
        "fields": [
            {"name": "view_code"},
            {"name": "captured_by"},
            {"name": "captured_at"},
            {"name": "sha256"},
            {"name": "integrity_ok"},
        ],
    },
    {
        "field": "outbound_photo_ids",
        "fields": [{"name": "view_code"}, {"name": "captured_at"}, {"name": "sha256"}],
    },
]


def _form(c, user, record_id=None):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    endpoint = getattr(g.P03GenericApiController.model_form, "original_endpoint", None)
    endpoint = endpoint or g.P03GenericApiController.model_form
    saved = getattr(g, "request", None)
    g.request = types.SimpleNamespace(env=c.env(user=user.id))
    try:
        return endpoint(
            g.P03GenericApiController(),
            model=COND,
            fields=FORM_FIELDS,
            record_id=record_id,
            status_field="report_type",
            grids=GRIDS,
        )
    finally:
        g.request = saved


def test_m13_the_condition_report_form_opens_with_its_outbound_grid(c):
    blank = _form(c, c.clerk)
    assert not blank.get("error"), blank
    assert set(blank["grids"]) == {"photo_ids", "outbound_photo_ids"}
    r = walk(c, res(c), "post")
    pre = r.condition_ids.filtered(lambda x: x.report_type == "pre_delivery")
    post = r.condition_ids.filtered(lambda x: x.report_type == "post_return")
    out = _form(c, c.clerk, record_id=post.id)
    assert not out.get("error"), out
    outbound = out["grids"]["outbound_photo_ids"]["rows"]
    assert {row["sha256"] for row in outbound} == set(pre.photo_ids.mapped("sha256"))
    assert len(out["grids"]["photo_ids"]["rows"]) == len(post.photo_ids) >= 1
    assert post.outbound_photo_ids == pre.photo_ids


def test_m13_a_condition_report_is_captured_through_the_workspace_with_its_photo(c, p03):
    r = res(c)
    sign(c, r)
    r.action_reserve()
    saved = p03.write(
        model=COND,
        values={"reservation_id": r.id, "report_type": "pre_delivery", "grade": "a"},
    )
    assert not saved.get("error"), saved
    cond = c.env[COND].browse(saved["id"])
    photo = p03.write(
        model=PHOTO,
        values={
            "condition_id": cond.id,
            "view_code": "front",
            "attachment_id": {"upload": _PNG, "filename": "front.png"},
        },
    )
    assert not photo.get("error"), photo
    out = _form(c, c.clerk, record_id=cond.id)
    assert not out.get("error"), out
    rows = out["grids"]["photo_ids"]["rows"]
    assert len(rows) == 1 and rows[0]["integrity_ok"] is True
    assert cond.photo_ids.attachment_id.raw == base64.b64decode(_PNG)
    r.action_deliver()  # the handover gate accepts the captured report
    assert r.state == "delivered"


def test_the_exposure_override_is_decided_from_the_inbox_only(c):
    Override = type(c.env["fix.rental.exposure.override"])
    assert Override._approval_routed
    rec = c.env["fix.rental.exposure.override"].browse()
    with pytest.raises(UserError, match="inbox"):
        rec._decide("approved", None)


def test_a_customers_exposure_is_finance_data(c):
    """Owner decision 2: a plain employee does not read customers' credit
    exposure; rental finance does."""
    finance = _user(c.env, "erprdy-rfin", ["cd_rental_asset.group_rental_finance"])
    Exposure = c.env["fix.rental.exposure"]
    with pytest.raises(AccessError):
        Exposure.with_user(c.clerk).check_access("read")
    Exposure.with_user(finance).check_access("read")
