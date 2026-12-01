# A02 independent audit AUD1 (30 Nov 2026): M01 order flow (stream S3).
#
# M01-N3   a warranty order is delivered only with its before/after photos,
#          and its OEM claim is raised at the hand-over.
# M01-N5   the order takes its branch's OU (the OU rule then scopes it); its
#          estimate, QC checklist and work order take the order's.
# M01-N7   an estimate stock line names its item (no part at BDT 1 with no
#          item to read a floor from).
# M01-N10  the order's cost and margin, for management only.
# M01-N12  the order reference is a gap-free sequence.
#
# NON-ADMIN users with their real roles (the ``w`` fixture of the A02 P0
# suite, given the branch's OU); ``odoo_env`` rolls back after each test.

# ruff: noqa: F811  (the imported fixture is used as a parameter)
import pytest
from odoo import Command
from odoo.addons.cd_service_order.tests.test_a02_p0_m01 import (  # noqa: F401
    _PNG_B64,
    _user,
    approved,
    device,
    estimate,
    handover_evidence,
    order,
    to_estimating,
    to_ready,
    w,
)
from odoo.exceptions import AccessError, UserError


@pytest.fixture
def wo(w):
    """The ``w`` users hold the branch's OU, and the owner has turned order OU
    scoping on (cd_service_order.order_ou_scoping)."""
    ou = w.branch.operating_unit_id
    for user in (
        w.clerk,
        w.clerk2,
        w.cashier,
        w.cashier2,
        w.inspector,
        w.approver,
        w.officer,
        w.bm,
    ):
        user.write({"operating_unit_ids": [(4, ou.id)]})
    w.env["fix.qms.gate"].search([("state", "=", "active")])._guarded().write({"state": "retired"})
    w.env["ir.config_parameter"].sudo().set_param("cd_service_order.order_ou_scoping", "1")
    return w


def _image(w, o, name):
    return w.env["ir.attachment"].create(
        {
            "name": name,
            "datas": _PNG_B64,
            "mimetype": "image/png",
            "res_model": o._name,
            "res_id": o.id,
        }
    )


def _to_handover(w, o, amount=3000, settle=True):
    """Ready, settled at the counter (not a zero-charge job), with the
    hand-over evidence."""
    to_ready(w, o, amount)
    if settle:
        due = o._fix_amount_due()
        o.with_user(w.cashier).action_mark_settled("POS-%d" % o.id, due, tender="cash")
    handover_evidence(w, o)
    return o


# ================================================================ M01-N5
def test_n5_order_estimate_checklist_take_the_branch_ou(wo):
    w = wo
    ou = w.branch.operating_unit_id
    o = order(w)
    assert o.operating_unit_id == ou
    to_estimating(o)
    est = estimate(w, o, 1500)
    assert est.operating_unit_id == ou
    approved(w, o, 1500)
    o.action_start_repair()
    o.action_submit_qc()
    qc = (
        w.env["fix.qc.checklist"]
        .with_user(w.clerk)
        .create(
            {"order_id": o.id, "item_ids": [Command.create({"name": "power on", "passed": True})]}
        )
    )
    assert qc.operating_unit_id == ou
    # someone of another OU no longer sees (or edits) the order
    other_ou = w.env["operating.unit"].create(
        {
            "name": "AUD1 Elsewhere",
            "code": "AUD1ELS",
            "company_id": w.env.company.id,
            "partner_id": w.env.company.partner_id.id,
        }
    )
    stranger = _user(w.env, "stranger")
    stranger.write(
        {"operating_unit_ids": [(6, 0, [other_ou.id])], "default_operating_unit_id": other_ou.id}
    )
    with pytest.raises(AccessError):
        o.with_user(stranger).write({"fault_description": "edited from another branch"})
    with pytest.raises(AccessError):
        o.with_user(stranger).read(["name"])


def test_n5_scoping_is_the_owners_switch_and_backfills(w):
    """Off (the default until the branch staff hold their OUs): an order is
    not scoped. The owner's backfill scopes the existing orders."""
    w.env["ir.config_parameter"].sudo().set_param("cd_service_order.order_ou_scoping", "0")
    o = order(w)
    assert not o.operating_unit_id
    est = estimate(w, to_estimating(o), 1500)
    assert not est.operating_unit_id
    with pytest.raises(UserError, match="system administrator"):
        w.env["fix.service.order"].with_user(w.clerk)._fix_backfill_operating_units()
    counts = w.env["fix.service.order"].sudo()._fix_backfill_operating_units()
    assert counts["fix_service_order"] >= 1 and counts["fix_estimate"] >= 1
    o.invalidate_recordset()
    est.invalidate_recordset()
    assert o.operating_unit_id == w.branch.operating_unit_id == est.operating_unit_id


# ================================================================ M01-N3
def test_n3_a_warranty_order_is_delivered_only_with_both_photos(wo):
    w = wo
    o = order(w, dev=device(w, warranty="active"), order_category="warranty")
    _to_handover(w, o, 4000, settle=False)  # warranty cover: nothing to collect
    with pytest.raises(UserError, match="intake photo and the after-repair photo"):
        o.with_user(w.clerk).action_deliver()
    assert o.state == "ready"
    o.sudo().write(
        {
            "intake_photo_attachment_id": _image(w, o, "in.png").id,
            "after_repair_photo_attachment_id": _image(w, o, "out.png").id,
        }
    )
    o.with_user(w.clerk).action_deliver()
    assert o.state == "delivered"
    # AUT-SRM-07: the OEM claim exists at the hand-over, not only at close
    Claim = w.env.get("fix.warranty.claim")
    if Claim is not None:
        assert Claim.sudo().search_count([("service_order_id", "=", o.id)]) == 1


def test_n3_a_standard_order_needs_no_photos(wo):
    w = wo
    o = order(w)
    _to_handover(w, o, 1200)
    o.with_user(w.clerk).action_deliver()
    assert o.state == "delivered"


# ================================================================ M01-N7
def test_n7_a_stock_line_names_its_item(wo):
    w = wo
    o = to_estimating(order(w))
    with pytest.raises(UserError, match="choose its item"):
        w.env["fix.estimate"].with_user(w.clerk).create(
            {
                "order_id": o.id,
                "line_ids": [
                    Command.create(
                        {
                            "line_type": "part",
                            "description": "Screen",
                            "quantity": 1,
                            "unit_price": 1.0,
                        }
                    )
                ],
            }
        )
    est = estimate(w, o, 900)  # a labour line needs no item
    assert est.line_ids


# ================================================================ M01-N10
def test_n10_cost_and_margin_for_management_only(wo):
    w = wo
    o = order(w)
    approved(w, o, 2000)
    product = w.env["product.product"].create({"name": "AUD1 cost part", "standard_price": 300.0})
    wo_rec = w.env["fix.work.order"].create({"order_id": o.id})
    assert wo_rec.operating_unit_id == w.branch.operating_unit_id
    w.env["fix.work.order.part"].sudo().create(
        {"work_order_id": wo_rec.id, "product_id": product.id, "quantity": 2, "unit_cost": 300.0}
    )
    boss = _user(w.env, "boss", ["cd_service_order.group_so_supervisor"])
    boss.write({"operating_unit_ids": [(4, w.branch.operating_unit_id.id)]})
    seen = o.with_user(boss)
    assert seen.cost_parts_bdt == 600.0
    assert seen.revenue_net_bdt == 2000.0
    assert seen.margin_bdt == 1400.0
    assert seen.margin_pct == 70.0
    with pytest.raises(AccessError):
        o.with_user(w.clerk).read(["margin_bdt"])


# ================================================================ M01-N12
def test_n12_the_order_reference_is_gap_free(wo):
    w = wo
    seq = w.env.ref("cd_service_order.seq_fix_service_order")
    assert seq.implementation == "no_gap"
    before = seq.number_next_actual
    # a refused create does not burn a number
    with pytest.raises(Exception), w.env.cr.savepoint():  # noqa: B017 - any refusal
        order(w, branch_id=False, device_id=False)
    o = order(w)
    assert o.name == "%s%s" % (seq.prefix or "", str(before).zfill(seq.padding))
    assert seq.number_next_actual == before + 1


# ============================== S1 cross-finding: an unverified claim is money
def test_a_counter_payment_does_not_overwrite_an_unverified_field_claim(wo):
    w = wo
    o = order(w)
    to_ready(w, o, 2000)
    due = o._fix_amount_due()
    # the technician took the cash on site: an unverified claim (M02 records it
    # as trusted code)
    o.sudo()._fix_record_settlement(due, "FLD-TRX-1", "field_collection")
    assert o.payment_settlement_state == "settled" and not o.settlement_verified
    with pytest.raises(UserError, match="already holds an unverified"):
        o.with_user(w.cashier).action_mark_settled("POS-%d" % o.id, due, tender="cash")
    o.invalidate_recordset()
    assert o.settlement_source == "field_collection" and o.invoice_ref == "FLD-TRX-1"
