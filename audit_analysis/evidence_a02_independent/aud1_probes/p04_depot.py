import base64, traceback
from datetime import timedelta
from odoo import fields, api
from odoo.addons.cd_service_order.models import fix_otp_util
sent = {}
fix_otp_util.dispatch_otp = lambda phone, code, ttl, language="bn": sent.update({phone: code})
R = []
def log(*a): R.append(" ".join(str(x) for x in a))
SU = env(su=True); U = SU["res.users"]
def user(l): return U.search([("login", "=", l)], limit=1)
def as_(l): return api.Environment(env.cr, user(l).id, {"tz": "Asia/Dhaka"})
def tryas(label, fu, fs=None):
    try:
        with env.cr.savepoint():
            out = fu()
        log("OK  ", label, "->", out); return out, True
    except Exception as e:
        log("GATE", label, "->", type(e).__name__, str(e)[:300].replace("\n", " "))
        if fs:
            try:
                with env.cr.savepoint():
                    out = fs()
                log("    (sudo fallback) ->", out); return out, False
            except Exception as e2:
                log("FAIL sudo", label, type(e2).__name__, str(e2)[:300].replace("\n", " "))
        return None, False
log("FACT qms gates", [(g.code, g.name, g.state, g.checkpoint, g.blocking, g.mandatory_checklist_id.name, g.mandatory_checklist_id.state, g.independence_required, g.independence_value_threshold) for g in SU["fix.qms.gate"].search([])])
log("FACT test protocols", SU["fix.workshop.test.protocol"].search_count([]), "equipment", SU["fix.equipment"].search_count([]))
log("FACT M23 published templates", SU["fix.qms.checklist"].search_count([("state", "=", "published")]))
env.cr.execute("select coalesce(max(id),0) from account_move_line"); aml0 = env.cr.fetchone()[0]
branch = SU["fix.branch"].browse(106); company = branch.company_id
AGENT = "shariful.islam@1000fix.com"; TECH = "fahad.ratul@1000fix.com"; QC = "adnan.mahmood@1000fix.com"; CASHIER = "jahidul.alam@1000fix.com"
cust = SU["res.partner"].create({"name": "AUD1 Depot Customer", "phone": "01711777555"})
brand = SU["fix.brand"].search([], limit=1)
model = SU["fix.device.model"].create({"brand_id": brand.id, "name": "AUD1 Laptop 15", "device_type": "laptop"})
part_oh = SU["fix.stock.onhand"].browse(49767); part = part_oh.part_id; prod = part.product_id
tech_emp = user(TECH).employee_id
ws = SU["fix.workshop"].search([("code", "=", "WS-TEJGAON-01")])
SU["fix.cash.shift"].create({"branch_id": branch.id, "company_id": company.id, "operating_unit_id": branch.operating_unit_id.id, "operator_id": user(CASHIER).employee_id.id, "opening_float": 0.0})

def build(serial):
    dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": serial})
    o = as_(AGENT)["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id,
        "fault_description": "No boot", "service_type": "walk_in", "order_category": "standard", "cosmetic_condition_notes": "Scratches on lid"} if "cosmetic_condition_notes" in SU["fix.service.order"]._fields else
        {"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "No boot", "service_type": "walk_in", "order_category": "standard"})
    o.action_intake(); o = SU["fix.service.order"].browse(o.id)
    o.action_start_diagnostic()
    est = SU["fix.estimate"].with_user(user(TECH)).create({"order_id": o.id, "line_ids": [
        (0, 0, {"description": "SD card", "product_id": prod.id, "quantity": 1, "unit_price": 1500.0, "line_type": "part"}),
        (0, 0, {"description": "Bench labour", "quantity": 1, "unit_price": 1000.0, "line_type": "labour"})]})
    o.action_request_estimate(); est.action_send(); est.with_user(user(AGENT)).action_approve()
    job = o.action_create_workshop_job(repair_level="l1", workshop_id=ws.id)
    job.write({"technician_id": tech_emp.id, "bookin_condition": "Scratches", "bookin_accessories": "none"} )
    for f in ("bookin_condition_verified", "bookin_received_without_accessories"):
        pass
    try:
        job.action_intake()
    except Exception as e:
        log("   job intake gate:", str(e)[:200]); raise
    job.action_diagnostic(); job.action_auto_assign_bench(); job.action_start_repair()
    PL = SU["fix.workshop.part.line"]
    vals = {"job_id": job.id, "quantity": 1}
    for f, v in (("spare_part_id", part.id), ("part_id", part.id), ("product_id", prod.id), ("location_id", part_oh.location_id.id)):
        if f in PL._fields: vals[f] = v
    line = PL.with_user(user(TECH)).create(vals)
    if hasattr(line, "action_reserve"): line.action_reserve()
    line.action_consume_part()
    for kind in ("post_repair_photo", "test_log"):
        SU["fix.workshop.evidence"].create({"job_id": job.id, "name": kind, "evidence_type": kind, "upload_file": base64.b64encode(b"\x89PNG e"), "upload_filename": kind + ".png"})
    job.action_submit_qc()
    return o, job, est
o, ok = tryas("build depot order to qc_pending (agent/tech, sudo where noted)", lambda: build("AUD1-SN-D1"))
if o:
    o, job, est = o
    log("order", o.name, o.state, "job", job.name, job.state)
    # M01 QC inspector runs the QG-02 template checklist
    def m23(e):
        ch = e["fix.qc.checklist"].create({"order_id": o.id})
        for it in ch.item_ids: it.write({"passed": True})
        ch.action_complete()
        return ch.template_id.name, len(ch.item_ids), ch.state
    tryas("M01 QC inspector completes QG-02 template checklist", lambda: m23(as_(QC)))
    tryas("BYPASS: M01 QC inspector sets order Ready while workshop job is qc_pending", lambda: (as_(QC)["fix.service.order"].browse(o.id).action_ready(), SU["fix.service.order"].browse(o.id).state, SU["fix.workshop.job"].browse(job.id).state)[1:])
    def deliver(e):
        oo = e["fix.service.order"].browse(o.id)
        due = oo._fix_amount_due()
        SU["fix.service.order"].browse(o.id).with_user(user(CASHIER)).action_mark_settled(amount_bdt=due, reference="AUD1-D1", source="counter", tender="cash")
        oo.action_send_delivery_otp(); oo.action_verify_delivery_otp(otp=sent[fix_otp_util.bd_mobile(cust)])
        rep = e["ir.attachment"].create({"name": "rep.pdf", "datas": base64.b64encode(b"%PDF-1.4 x"), "res_model": "fix.service.order", "res_id": o.id})
        oo.write({"recipient_name": cust.name, "service_report_attachment_id": rep.id})
        oo.action_deliver()
        return oo.state, SU["fix.workshop.job"].browse(job.id).state
    tryas("BYPASS cont.: agent delivers the order with the workshop job never QC'd", lambda: deliver(as_(AGENT)))
    o.invalidate_recordset(); job.invalidate_recordset()
    inv = SU["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
    log("after: order", o.state, "job", job.state, "job.qc_passed", job.qc_passed, "invoice", inv.name, inv.state, inv.total_payable, inv.amount_residual)
    tryas("agent closes", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_close())
    o.invalidate_recordset(); log("order final", o.state, "job", SU["fix.workshop.job"].browse(job.id).state)
    tryas("comeback within warranty (agent)", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_reopen_comeback(reason="Same no-boot"))

# cancellation reversal: approved order with consumed part, cancelled by agent (customer_declined)
def build2():
    dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD1-SN-C1"})
    o = SU["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "No boot", "service_type": "walk_in"})
    o.action_intake(); o.action_start_diagnostic()
    est = SU["fix.estimate"].with_user(user(TECH)).create({"order_id": o.id, "line_ids": [(0, 0, {"description": "SD", "product_id": prod.id, "quantity": 1, "unit_price": 1500.0, "line_type": "part"})]})
    o.action_request_estimate(); est.action_send(); est.with_user(user(AGENT)).action_approve()
    job = o.action_create_workshop_job(repair_level="l1", workshop_id=ws.id)
    job.write({"technician_id": tech_emp.id, "bookin_condition": "ok", "bookin_accessories": "none"})
    job.action_intake(); job.action_diagnostic(); job.action_auto_assign_bench(); job.action_start_repair()
    PL = SU["fix.workshop.part.line"]
    vals = {"job_id": job.id, "quantity": 1}
    for f, v in (("spare_part_id", part.id), ("part_id", part.id), ("product_id", prod.id), ("location_id", part_oh.location_id.id)):
        if f in PL._fields: vals[f] = v
    line = PL.create(vals)
    if hasattr(line, "action_reserve"): line.action_reserve()
    line.action_consume_part()
    return o, job
r, _ = tryas("build order C1 in_repair with consumed part", build2)
if r:
    o2, job2 = r
    env.cr.execute("select coalesce(max(id),0) from account_move_line"); before_cancel = env.cr.fetchone()[0]
    oh0 = part_oh.qty
    tryas("agent cancels in_repair order (customer_declined) - no supervisor?", lambda: as_(AGENT)["fix.service.order"].browse(o2.id).action_cancel(reason_code="customer_declined", note="changed mind"),
          lambda: o2.action_cancel(reason_code="customer_declined", note="changed mind"))
    o2.invalidate_recordset(); job2.invalidate_recordset(); part_oh.invalidate_recordset()
    log("after cancel: order", o2.state, "job", job2.state, "onhand", oh0, "->", part_oh.qty, "lines", [(l.reservation_state) for l in job2.part_line_ids])
    for l in SU["account.move.line"].search([("id", ">", before_cancel)], order="id"):
        log("  CANCEL-JL", l.move_id.name, l.account_id.code, "Dr %.2f Cr %.2f" % (l.debit, l.credit), (l.name or "")[:40])
    inv2 = SU["fix.ar.invoice"].search([("source_model", "=", o2._name), ("source_id", "=", o2.id)])
    log("diag-fee invoice on declined (no fee taken):", inv2.mapped("name"))

env.flush_all()
log("=== JOURNAL LINES (depot) ===")
Dim = SU["fix.journal.dimension"]
for l in SU["account.move.line"].search([("id", ">", aml0)], order="id"):
    d = Dim.search([("move_line_id", "=", l.id)], limit=1)
    log("  JL", l.move_id.name, l.journal_id.code, l.account_id.code, (l.account_id.name or "")[:28], "Dr %.2f Cr %.2f" % (l.debit, l.credit),
        "OU=%s" % (d.operating_unit_id.name or "-"), "BR=%s" % (d.branch_id.name or "-"), "tax=%s" % ",".join(l.tax_ids.mapped("name")), (l.name or "")[:35])
print("\n".join(R))
env.cr.rollback()
print("ROLLED BACK")
