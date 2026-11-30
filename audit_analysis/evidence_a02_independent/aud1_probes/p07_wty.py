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
cust = SU["res.partner"].create({"name": "AUD1 Wty Customer", "phone": "01711777222"})
brand = SU["fix.brand"].search([], limit=1)
model = SU["fix.device.model"].create({"brand_id": brand.id, "name": "AUD1 W", "device_type": "laptop"})
dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD1-W-2"})
W = SU[dev._fields["warranty_id"].comodel_name]
wvals = {"device_id": dev.id, "start_date": date.today() - timedelta(days=30), "end_date": date.today() + timedelta(days=300), "status": "active"}
wvals = {k: v for k, v in wvals.items() if k in W._fields}
w = tryit("create warranty record", lambda: W.create(wvals).id)
dev.invalidate_recordset()
if w and dev.warranty_id and dev.warranty_id[:1].status != "active":
    dev.warranty_id._guarded().write({"status": "active"}) if hasattr(dev.warranty_id, "_guarded") else dev.warranty_id.write({"status": "active"})
log("warranty model", W._name, "under warranty", dev.is_under_warranty(date.today()), "verification", dev.warranty_id.mapped("verification_state"))
oid = tryit("agent creates warranty order", lambda: as_(AGENT)["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "Board dead", "service_type": "walk_in", "order_category": "warranty"}).id)
if oid:
    o = SU["fix.service.order"].browse(oid)
    log("order", o.name, "cover_unverified", o.warranty_cover_unverified, "zero basis", o._fix_zero_charge_basis())
    o.action_intake(); o.action_start_diagnostic(); o.action_request_estimate()
    tryit("warranty: send estimate with none", lambda: o.with_user(user(AGENT)).action_send_estimate())
    tryit("warranty: await+approve", lambda: (o.with_user(user(AGENT)).action_await_approval(), o.with_user(user(AGENT)).action_approve(), o.state)[-1])
    # consume a non-warranty part on the warranty job? (BRU-WSR-08 is the converse); check which store the workshop issues from
    ws = SU["fix.workshop"].search([("code", "=", "WS-TEJGAON-01")])
    job = o.action_create_workshop_job(repair_level="l1", workshop_id=ws.id)
    job.write({"technician_id": user(TECH).employee_id.id, "bookin_condition": "ok", "bookin_accessories": "none"})
    job.action_intake(); job.action_diagnostic(); job.action_auto_assign_bench(); job.action_start_repair()
    part_oh = SU["fix.stock.onhand"].browse(49933); part = part_oh.part_id
    PL = SU["fix.workshop.part.line"]; vals = {"job_id": job.id, "quantity": 1}
    for f, v in (("spare_part_id", part.id), ("part_id", part.id), ("product_id", part.product_id.id), ("location_id", part_oh.location_id.id)):
        if f in PL._fields: vals[f] = v
    def cons():
        line = PL.with_user(user(TECH)).create(vals)
        if hasattr(line, "action_reserve"): line.action_reserve()
        line.action_consume_part(); return line.unit_cost, line.location_id.display_name if "location_id" in line._fields else None
    tryit("warranty job consumes NON-WARRANTY HO stock part (570)", cons)
    o.with_user(user(TECH)).action_submit_qc() if o.state == "in_repair" else None
    ch = as_(QC)["fix.qc.checklist"].create({"order_id": o.id, "template_id": qg2.id, "item_ids": [(0, 0, {"name": "Final", "passed": True})]}); ch.action_complete()
    o.with_user(user(QC)).action_ready()
    def handover():
        oo = as_(AGENT)["fix.service.order"].browse(o.id)
        oo.action_send_delivery_otp(); oo.action_verify_delivery_otp(otp=sent[fix_otp_util.bd_mobile(cust)])
        rep = as_(AGENT)["ir.attachment"].create({"name": "rep.pdf", "datas": base64.b64encode(b"%PDF-1.4 x"), "res_model": "fix.service.order", "res_id": o.id})
        oo.write({"recipient_name": cust.name, "service_report_attachment_id": rep.id}); oo.action_deliver(); return oo.state, oo.payment_settlement_state
    tryit("warranty handover", handover)
    claim0 = SU["fix.warranty.claim"].search([("service_order_id", "=", o.id)])
    log("claim after delivery (AUT-SRM-07 expects at delivery):", claim0.mapped("display_name"))
    tryit("close w/o photos", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_close())
    for fld in ("intake_photo_attachment_id", "after_repair_photo_attachment_id"):
        a = SU["ir.attachment"].create({"name": fld + ".png", "raw": b"\x89PNG", "mimetype": "image/png", "res_model": o._name, "res_id": o.id})
        tryit("attach " + fld + " after delivery", lambda: o.with_user(user(AGENT)).write({fld: a.id}))
    tryit("close with photos", lambda: (as_(AGENT)["fix.service.order"].browse(o.id).action_close(), SU["fix.service.order"].browse(o.id).state)[1])
    claim = SU["fix.warranty.claim"].search([("service_order_id", "=", o.id)])
    for c in claim:
        log("M09 claim", c.display_name, c.state, {f: (c[f].display_name if c._fields[f].type == "many2one" else c[f]) for f in c._fields if any(s in f for s in ("amount", "brand", "parts", "labour", "evidence", "photo")) and c._fields[f].type in ("float", "monetary", "many2one", "integer", "boolean")})
    log("customer invoice on warranty:", SU["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)]).mapped("display_name"))
log("=== JL ===")
for l in SU["account.move.line"].search([("id", ">", aml0)], order="id"):
    log("  JL", l.move_id.name, l.account_id.code, (l.account_id.name or "")[:28], "Dr %.2f Cr %.2f" % (l.debit, l.credit), (l.name or "")[:30])
print("\n".join(R)); env.cr.rollback(); print("ROLLED BACK")


