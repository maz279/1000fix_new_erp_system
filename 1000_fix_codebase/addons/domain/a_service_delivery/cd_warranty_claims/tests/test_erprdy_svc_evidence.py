# ERP readiness fix wave (30 Nov 2026), stream svc - M09 warranty claims.
#
# D4 (P2): evidence uploaded on the evidence form never counted - the pack
# check reads a linked fix.document with a checksum and the upload made none;
# the order's own before/after photographs could not be used as evidence.
# Driven as the Warranty Claims Clerk; `odoo_env` rolls everything back.
import base64

from odoo.exceptions import UserError

from .conftest import KEYS


def _upload(wc, claim, key, payload=None):
    return (
        wc.env["fix.warranty.evidence"]
        .with_user(wc.clerk)
        .create(
            {
                "claim_id": claim.id,
                "requirement_key": key,
                "file_data": base64.b64encode(payload or ("evidence %s" % key).encode()),
                "file_name": "%s.pdf" % key,
            }
        )
    )


def _photo(env, order, name, payload):
    return env["ir.attachment"].create(
        {
            "name": name,
            "datas": base64.b64encode(payload),
            "res_model": order._name,
            "res_id": order.id,
        }
    )


def test_d4_an_uploaded_file_is_filed_as_a_checksummed_document_and_counts(wc):
    claim = wc.claim()
    item = _upload(wc, claim, "diagnostic")
    assert item.document_id, "the upload made no fix.document"
    assert item.document_id.res_model == claim._name and item.document_id.res_id == claim.id
    assert item.document_id.checksum_sha256 and item.evidence_hash
    assert item.evidence_hash == item.document_id.checksum_sha256
    claim.invalidate_recordset()
    assert "Diagnostic Record" not in (claim.missing_evidence or "")
    for key in KEYS:
        if key != "diagnostic":
            _upload(wc, claim, key)
    claim.invalidate_recordset()
    assert claim.evidence_complete and not claim._evidence_defects()


def test_d4_the_orders_photographs_are_selectable_evidence(wc):
    env = wc.env
    order = wc.order
    before = _photo(env, order, "intake.jpg", b"before photo bytes")
    after = _photo(env, order, "after.jpg", b"after photo bytes")
    order.sudo()._guarded().write(
        {"intake_photo_attachment_id": before.id, "after_repair_photo_attachment_id": after.id}
    )
    claim = wc.claim()
    item = (
        env["fix.warranty.evidence"]
        .with_user(wc.clerk)
        .create(
            {"claim_id": claim.id, "requirement_key": "photo_before", "attachment_id": before.id}
        )
    )
    assert item.document_id.attachment_id == before and item.evidence_hash
    # the pack assembly takes the after-repair photo off the order itself
    claim.with_user(wc.clerk).action_assemble_workshop_evidence_pack()
    after_item = claim.evidence_ids.filtered(lambda e: e.requirement_key == "photo_after")
    assert after_item.document_id.attachment_id == after and after_item.evidence_hash
    present = {e.requirement_key for e in claim.evidence_ids if e.document_id and e.evidence_hash}
    assert {"photo_before", "photo_after"} <= present


def test_d4_another_orders_file_is_not_this_claims_evidence(wc):
    env = wc.env
    other = wc.closed_order()
    foreign = _photo(env, other, "other-order.jpg", b"someone else's device")
    claim = wc.claim()
    with wc.refused(UserError, "filed against another record"):
        env["fix.warranty.evidence"].with_user(wc.clerk).create(
            {"claim_id": claim.id, "requirement_key": "photo_after", "attachment_id": foreign.id}
        )


def test_d4_the_same_file_twice_is_still_refused(wc):
    claim = wc.claim()
    _upload(wc, claim, "photo_before", b"one photo")
    _upload(wc, claim, "photo_after", b"one photo")
    for key in KEYS:
        if key not in ("photo_before", "photo_after"):
            _upload(wc, claim, key)
    claim.invalidate_recordset()
    assert any("same file" in d for d in claim._evidence_defects())
