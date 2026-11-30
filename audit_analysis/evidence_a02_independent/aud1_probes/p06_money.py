import base64
from datetime import timedelta, date
from odoo import fields, api
from odoo.addons.cd_service_order.models import fix_otp_util
sent = {}
fix_otp_util.dispatch_otp = lambda phone, code, ttl, language="bn": sent.update({phone: code})
R = []
def log(*a): R.append(" ".join(str(x) for x in a))
SU = env(su=True); U = SU["res.users"]
def user(l): return U.search([("login", "=", l)], limit=1)
def as_(l): return api.Environment(env.cr, user(l).id, {"tz": "Asia/Dhaka"})
def tryit(label, fn):
    try:
        with env.cr.savepoint():
            out = fn()
        log("OK  ", label, "->", out); return out
    except Exception as e:
        log("GATE", label, "->", type(e).__name__, str(e)[:300].replace("\n", " "))
env.cr.execute("select coalesce(max(id),0) from account_move_line"); aml0 = env.cr.fetchone()[0]
branch = SU["fix.branch"].browse(106); company = branch.company_id
AGENT = "shariful.islam@1000fix.com"; TECH = "fahad.ratul@1000fix.com"; QC = "adnan.mahmood@1000fix.com"
qg2 = SU["fix.qms.gate"].search([("code", "=", "QG-02")]).mandatory_checklist_id
cust = SU["res.partner"].create({"name": "AUD1 Money Customer", "phone": "01711777333"})
brand = SU["fix.brand"].search([], limit=1)
model = SU["fix.device.model"].create({"brand_id": brand.id, "name": "AUD1 NB", "device_type": "laptop"})
part_oh = SU["fix.stock.onhand"].browse(49971); part = part_oh.part_id; prod = part.product_id  # SSD cost 3330.69
tech_emp = user(TECH).employee_id
ws = SU["fix.workshop"].search([("code", "=", "WS-TEJGAON-01")])
SU["fix.cash.shift"].create({"branch_id": branch.id, "company_id": company.id, "operating_unit_id": branch.operating_unit_id.id, "operator_id": user(AGENT).employee_id.id, "opening_float": 0.0})
def ready_via_template(o):
    ch = as_(QC)["fix.qc.checklist"].create({"order_id": o.id, "template_id": qg2.id, "item_ids": [(0, 0, {"name": "Final check", "passed": True})]})
    ch.action_complete()
def handover(o, e):
    oo = e["fix.service.order"].browse(o.id)
    oo.action_send_delivery_otp(); oo.action_verify_delivery_otp(otp=sent[fix_otp_util.bd_mobile(o.customer_id)])
    rep = e["ir.attachment"].create({"name": "rep.pdf", "datas": base64.b64encode(b"%PDF-1.4 x"), "res_model": "fix.service.order", "res_id": o.id})
    oo.write({"recipient_name": o.customer_id.name, "service_report_attachment_id": rep.id})
    oo.action_deliver()
# --- A: paid depot repair with SSD (cost 3330.69) priced 4000 + labour 1500
dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD1-M-1"})
o = SU["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "SSD dead", "service_type": "walk_in"})
o.action_intake(); o.action_start_diagnostic()
est = SU["fix.estimate"].with_user(user(TECH)).create({"order_id": o.id, "line_ids": [
    (0, 0, {"description": "SSD", "product_id": prod.id, "quantity": 1, "unit_price": 4000.0, "line_type": "part"}),
    (0, 0, {"description": "Labour", "quantity": 1, "unit_price": 1500.0, "line_type": "labour"})]})
o.action_request_estimate(); est.action_send()
log("estimate grand", est.grand_total, "vat", est.vat_amount, ">5000 needs customer approval")
tryit("agent approves 6325 estimate without customer doc", lambda: as_(AGENT)["fix.estimate"].browse(est.id).action_approve())
est.with_user(user(AGENT)).action_send_customer_otp(); est.with_user(user(AGENT)).action_verify_customer_otp(otp=sent[fix_otp_util.bd_mobile(cust)])
tryit("agent approves with customer OTP", lambda: as_(AGENT)["fix.estimate"].browse(est.id).action_approve())
job = o.action_create_workshop_job(repair_level="l1", workshop_id=ws.id)
job.write({"technician_id": tech_emp.id, "bookin_condition": "ok", "bookin_accessories": "none"})
job.action_intake(); job.action_diagnostic(); job.action_auto_assign_bench(); job.action_start_repair()
PL = SU["fix.workshop.part.line"]; vals = {"job_id": job.id, "quantity": 1}
for f, v in (("spare_part_id", part.id), ("part_id", part.id), ("product_id", prod.id), ("location_id", part_oh.location_id.id)):
    if f in PL._fields: vals[f] = v
line = PL.with_user(user(TECH)).create(vals); line.action_reserve() if hasattr(line, "action_reserve") else None; line.action_consume_part()
t = SU["fix.workshop.time.log"].with_user(user(TECH)).create({"job_id": job.id}); t.sudo()._guarded().write({"started_at": fields.Datetime.now() - timedelta(minutes=90)}); t.action_stop()
job.invalidate_recordset(); log("job cost parts", job.parts_total, "labour", job.labour_cost, "total", job.total_repair_cost, "est price ex-VAT", est.grand_total - est.vat_amount)
o.with_user(user(TECH)).action_submit_qc() if o.state == "in_repair" else None
ready_via_template(o); o.with_user(user(QC)).action_ready()
log("order", o.state, "job", job.state, "(workshop QC never done)")
due = o._fix_amount_due()
tryit("agent counter settles bkash", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_mark_settled(amount_bdt=due, reference="BKX-AUD1-1", source="counter", tender="bkash"))
o.invalidate_recordset()
if o.payment_settlement_state != "settled":
    o.action_mark_settled(amount_bdt=due, reference="BKX-AUD1-1", source="counter", tender="bkash"); log("  settled as sudo")
tryit("agent hands over", lambda: handover(o, as_(AGENT)))
o.invalidate_recordset(); job.invalidate_recordset()
inv = SU["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
log("A: order", o.state, "job", job.state, "invoice", inv.name, inv.state, inv.total_payable, inv.amount_residual, "warranty days", o.service_warranty_days, o.service_warranty_until)
if inv:
    log("   invoice lines", [(l.description if "description" in l._fields else l.display_name, getattr(l, "line_type", None), getattr(l, "price_subtotal", None) or getattr(l, "amount", None)) for l in inv.line_ids] if "line_ids" in inv._fields else "")
tryit("agent closes A", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_close())
# --- B: warranty order -> M09 claim
dev2 = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD1-W-1"})
wf = {f: v for f, v in (("warranty_start", date.today() - timedelta(days=30)), ("warranty_end", date.today() + timedelta(days=300)), ("warranty_start_date", date.today() - timedelta(days=30)), ("warranty_end_date", date.today() + timedelta(days=300)), ("purchase_date", date.today() - timedelta(days=30))) if f in dev2._fields}
dev2.write(wf)
log("device warranty fields set", list(wf), "under warranty?", dev2.is_under_warranty(date.today()))
def wty():
    o2 = as_(AGENT)["fix.service.order"].create({"device_id": dev2.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "Board dead", "service_type": "walk_in", "order_category": "warranty"})
    return o2.id
oid = tryit("agent creates warranty order", wty)
if oid:
    o2 = SU["fix.service.order"].browse(oid)
    o2.action_intake(); o2.action_start_diagnostic(); o2.action_request_estimate()
    tryit("warranty: send estimate with none (zero-charge)", lambda: o2.with_user(user(AGENT)).action_send_estimate())
    tryit("warranty: await+approve", lambda: (o2.with_user(user(AGENT)).action_await_approval(), o2.with_user(user(AGENT)).action_approve(), o2.state)[-1])
    o2.with_user(user(TECH)).action_start_repair(); o2.with_user(user(TECH)).action_submit_qc()
    ready_via_template(o2); o2.with_user(user(QC)).action_ready()
    tryit("warranty handover", lambda: handover(o2, as_(AGENT)))
    o2.invalidate_recordset(); log("B: order", o2.state, o2.payment_settlement_state, "cover_unverified", o2.warranty_cover_unverified)
    tryit("warranty close without photos", lambda: as_(AGENT)["fix.service.order"].browse(o2.id).action_close())
    for fld in ("intake_photo_attachment_id", "after_repair_photo_attachment_id"):
        a = SU["ir.attachment"].create({"name": fld + ".png", "raw": b"\x89PNG", "mimetype": "image/png", "res_model": o2._name, "res_id": o2.id})
        o2.with_user(user(AGENT)).write({fld: a.id})
    tryit("warranty close with photos", lambda: (as_(AGENT)["fix.service.order"].browse(o2.id).action_close(), SU["fix.service.order"].browse(o2.id).state)[1])
    claim = SU["fix.warranty.claim"].search([("service_order_id", "=", o2.id)])
    log("M09 claim", claim.mapped("name"), claim.mapped("state"), [getattr(c, "claim_amount", None) or getattr(c, "amount_claimed", None) for c in claim])
    inv2 = SU["fix.ar.invoice"].search([("source_model", "=", o2._name), ("source_id", "=", o2.id)])
    log("warranty order customer invoice:", inv2.mapped("name"), inv2.mapped("total_payable"))
env.flush_all()
log("=== JOURNAL LINES ===")
Dim = SU["fix.journal.dimension"]
for l in SU["account.move.line"].search([("id", ">", aml0)], order="id"):
    d = Dim.search([("move_line_id", "=", l.id)], limit=1)
    log("  JL", l.move_id.name, l.journal_id.code, l.account_id.code, (l.account_id.name or "")[:26], "Dr %.2f Cr %.2f" % (l.debit, l.credit),
        "OU=%s" % (d.operating_unit_id.name or "-"), "BR=%s" % (d.branch_id.name or "-"), "P=%s" % (l.partner_id.name or "-")[:20], (l.name or "")[:30])
print("\n".join(R)); env.cr.rollback(); print("ROLLED BACK")
