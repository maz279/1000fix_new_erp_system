# ERP readiness round-3 journeys (2 Dec 2026), supply chain: the requester.
#
# SCM N-1 (P2): the requester reads the PO raised from their own requisition
# through the ORM (cd_requisition's requester rule) but the P03 list showed
# no row and the form refused it ("This record is not available to you"):
# the PO surface's own rows were those a user field on the PO names. The
# surface now names the requester's own-requisition orders, read only.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import (  # noqa: F401
    _as,
    _user,
    call,
    w,
)

PO = "fix.purchase.order"


@pytest.fixture
def po(w):
    env = w.env
    vendor = env["res.partner"].create({"name": "R3 SCM vendor", "supplier_rank": 1})
    product = env["product.product"].create({"name": "R3 SCM toner"})

    def make(requisition):
        return (
            env[PO]
            .sudo()
            .create(
                {
                    "operating_unit_id": requisition.operating_unit_id.id,
                    "vendor_id": vendor.id,
                    "requisition_id": requisition.id,
                    "line_ids": [
                        (0, 0, {"product_id": product.id, "qty_ordered": 2, "unit_price": 50.0})
                    ],
                }
            )
        )

    w.po = make(w.req)
    # an unrelated order: raised from someone else's requisition
    other_emp = env["hr.employee"].create({"name": "R3 SCM other requester"})
    other_req = (
        env["fix.requisition"]
        .sudo()
        .create(
            {
                "operating_unit_id": w.req.operating_unit_id.id,
                "requested_by": other_emp.id,
                "description": "R3 other requisition",
                "justification": "other",
                "estimate_amount": 500.0,
                "qty": 1,
            }
        )
    )
    w.other_po = make(other_req)
    return w


def _ids(res):
    assert "error" not in res, res
    return {row["id"] for row in res.get("rows", [])}


def test_requester_lists_and_opens_the_po_of_own_requisition(po, call):
    w = po
    env = _as(w, w.owner)
    # the ORM rule lets the requester read it (the base the screen follows)
    assert w.po.with_user(w.owner).read(["name"])
    listed = _ids(call(env, "model_records", model=PO, cols=["name", "state"]))
    assert w.po.id in listed and w.other_po.id not in listed
    form = call(env, "model_form", model=PO, fields=[{"name": "name"}], record_id=w.po.id)
    assert "error" not in form, form
    lines = _ids(call(env, "model_records", model=PO + ".line", cols=["order_id"]))
    assert set(w.po.line_ids.ids) <= lines and not (set(w.other_po.line_ids.ids) & lines)
    # someone else's order stays refused on the form
    other = call(env, "model_form", model=PO, fields=[{"name": "name"}], record_id=w.other_po.id)
    assert other.get("error"), other


def test_requester_reads_it_only(po, call):
    w = po
    res = call(
        _as(w, w.owner),
        "model_write",
        model=PO,
        record_id=w.po.id,
        values={"promised_date": "2026-12-30"},
    )
    assert res.get("error"), res


def test_plain_employee_sees_no_po(po, call):
    w = po
    listed = _ids(call(_as(w, w.plain), "model_records", model=PO, cols=["name"]))
    assert not ({w.po.id, w.other_po.id} & listed)
