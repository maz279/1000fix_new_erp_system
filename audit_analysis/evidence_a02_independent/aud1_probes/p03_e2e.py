# A02-AUD1 E2E money + flow probe as REAL users where possible (fallback sudo, recorded).
import base64, traceback
from datetime import timedelta
from odoo import fields, api, SUPERUSER_ID
from odoo.addons.cd_service_order.models import fix_otp_util
sent = {}
fix_otp_util.dispatch_otp = lambda phone, code, ttl, language="bn": sent.update({phone: code})
R = []
def log(*a):
    R.append(" ".join(str(x) for x in a))
SU = env(su=True)
U = SU["res.users"]
def user(login):
    return U.search([("login", "=", login)], limit=1)
def as_(login):
    return api.Environment(env.cr, user(login).id, {"tz": "Asia/Dhaka"})
def tryas(label, fn_user, fn_su=None):
    try:
        with env.cr.savepoint():
            out = fn_user()
        log("OK  ", label, "->", out)
        return out, True
    except Exception as e:
        log("GATE", label, "->", type(e).__name__, str(e)[:260].replace("\n", " "))
        if fn_su:
            try:
                with env.cr.savepoint():
                    out = fn_su()
                log("    (sudo fallback) ->", out)
                return out, False
            except Exception as e2:
                log("FAIL sudo fallback", label, type(e2).__name__, str(e2)[:300].replace("\n", " "))
                log(traceback.format_exc()[-800:])
        return None, False

env.cr.execute("select coalesce(max(id),0) from account_move_line"); aml0 = env.cr.fetchone()[0]
env.cr.execute("select coalesce(max(id),0) from account_move"); am0 = env.cr.fetchone()[0]
branch = SU["fix.branch"].browse(106)
company = branch.company_id
AGENT = "shariful.islam@1000fix.com"; TECH = "fahad.ratul@1000fix.com"; CASHIER = "jahidul.alam@1000fix.com"
log("agent OUs", len(user(AGENT).assigned_operating_unit_ids), "tech OUs", user(TECH).assigned_operating_unit_ids.mapped("name"))
# a 2nd so_qc inspector who is not workshop
qc_users = U.search([("share", "=", False), ("active", "=", True)]).filtered(lambda u: u.has_group("cd_service_order.group_so_qc_inspector") and u.login not in (TECH, "admin") and u.employee_id)
QC = qc_users[:1].login
log("M01 QC inspector chosen", QC, "workshop qc?", qc_users[:1].has_group("cd_workshop.group_fix_workshop_qc_inspector"), "ws manager?", qc_users[:1].has_group("cd_workshop.group_fix_workshop_manager"))
cust = SU["res.partner"].create({"name": "AUD1 Probe Customer", "phone": "01711777666"})
brand = SU["fix.brand"].search([], limit=1)
log("device models on DB", SU["fix.device.model"].search_count([])); model = SU["fix.device.model"].search([], limit=1) or SU["fix.device.model"].create({"brand_id": brand.id, "name": "AUD1 Laptop 14", "device_type": "laptop"})
dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD1-SN-1"})

# 1 intake as agent
def mk(e):
    o = e["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id,
        "fault_description": "Laptop no boot", "service_type": "walk_in", "order_category": "standard"})
    o.action_intake()
    return o
o, _ = tryas("M01 agent creates+intakes order", lambda: mk(as_(AGENT)).id, lambda: mk(SU).id)
o = SU["fix.service.order"].browse(o)
log("order", o.name, o.state, "OU", o.operating_unit_id.name, "SLA policy", o.sla_policy_id.name, "resolution deadline", o.sla_resolution_deadline, "intake", o.intake_completed_at)
inst = SU["fix.sla.kpi.instance"].for_record(o)
log("SLA instances", [(i.kpi_code, i.target_hours, i.calendar_id.name, str(i.started_at), str(i.target_at)) for i in inst])
# technician sees the order?
log("TECH can read order:", bool(as_(TECH)["fix.service.order"].search([("id", "=", o.id)])))
log("CASHIER can read order:", bool(as_(CASHIER)["fix.service.order"].search([("id", "=", o.id)])))

# 2 diagnostic + estimate as tech
part_oh = SU["fix.stock.onhand"].browse(49767)
part = part_oh.part_id; prod = part.product_id
log("part", part.part_number, "cost", part_oh.unit_cost, "product", prod.id, prod.display_name, "standard_price", prod.standard_price)
tryas("M01 tech starts diagnostic", lambda: as_(TECH)["fix.service.order"].browse(o.id).action_start_diagnostic(), lambda: o.action_start_diagnostic())
def mkest(e, price, with_prod=True):
    lines = [(0, 0, {"description": "SD card", "product_id": prod.id if with_prod else False, "quantity": 1, "unit_price": price, "line_type": "part"}),
             (0, 0, {"description": "Bench labour", "quantity": 1, "unit_price": 1000.0, "line_type": "labour"})]
    est = e["fix.estimate"].create({"order_id": o.id, "line_ids": lines})
    return est.id, est.grand_total, [(l.unit_price, l.product_id.id) for l in est.line_ids]
tryas("FLOOR: part with product at BDT 100 (< cost 970)", lambda: mkest(as_(TECH), 100.0))
tryas("FLOOR: part WITHOUT product at BDT 1", lambda: mkest(as_(TECH), 1.0, with_prod=False))
# price_for for the product
pr = SU["fix.rate.card"].price_for(prod, partner=cust, channel="service", company=company)
log("price_for", {k: pr[k] for k in ("price", "source", "floor", "floor_basis", "cost", "reason")})
est_id, ok = tryas("M01 tech estimate part 1500 + labour 1000", lambda: mkest(as_(TECH), 1500.0), lambda: mkest(SU, 1500.0))
est = SU["fix.estimate"].browse(est_id[0])
log("estimate", est.grand_total, "vat", est.vat_amount, "lines", [(l.line_type, l.unit_price, l.product_id.id) for l in est.line_ids])
tryas("M01 order request estimate (tech)", lambda: as_(TECH)["fix.service.order"].browse(o.id).action_request_estimate(), lambda: o.action_request_estimate())
tryas("M01 estimate send (tech)", lambda: as_(TECH)["fix.estimate"].browse(est.id).action_send(), lambda: est.action_send())
tryas("SoD: tech approves own estimate (2875 < 5000)", lambda: as_(TECH)["fix.estimate"].browse(est.id).action_approve())
tryas("M01 agent approves estimate", lambda: as_(AGENT)["fix.estimate"].browse(est.id).action_approve(), lambda: est.action_approve())
o.invalidate_recordset()
log("order after approve", o.state, "due", o._fix_amount_due())

# 3 workshop
ws = SU["fix.workshop"].search([("code", "=", "WS-TEJGAON-01")])
def mkjob(e):
    j = e["fix.service.order"].browse(o.id).action_create_workshop_job(repair_level="l1", workshop_id=ws.id)
    return j.id
jid, _ = tryas("M31 tech creates workshop job", lambda: mkjob(as_(TECH)), lambda: mkjob(SU))
job = SU["fix.workshop.job"].browse(jid)
log("job", job.name, job.state, "OU", job.operating_unit_id.name, "company", job.company_id.name, "equipment comodel", job._fields["equipment_id"].comodel_name)
tech_emp = user(TECH).employee_id
def j_tech():
    J = as_(TECH)["fix.workshop.job"].browse(job.id)
    J.write({"technician_id": tech_emp.id})
    J.action_intake(); J.action_diagnostic(); J.action_auto_assign_bench(); J.action_start_repair()
    return J.state, J.bench_id.code
tryas("M31 tech intake/diag/bench/start repair", j_tech,
      lambda: (job.write({"technician_id": tech_emp.id}), job.action_intake(), job.action_diagnostic(), job.action_auto_assign_bench(), job.action_start_repair(), job.state)[-1])
o.invalidate_recordset(); log("order follows job:", o.state)
# part line consume
PL = SU["fix.workshop.part.line"]
def mkpl(e):
    vals = {"job_id": job.id, "quantity": 1}
    for f, v in (("spare_part_id", part.id), ("part_id", part.id), ("product_id", prod.id), ("location_id", part_oh.location_id.id)):
        if f in PL._fields:
            vals[f] = v
    line = e["fix.workshop.part.line"].create(vals)
    if hasattr(line, "action_reserve"):
        line.action_reserve()
    line.action_consume_part()
    return line.id, line.unit_cost, line.reservation_state
plid, _ = tryas("M31/M15 tech consumes part", lambda: mkpl(as_(TECH)), lambda: mkpl(SU))
# time log 60 min
def clock(e):
    t = e["fix.workshop.time.log"].create({"job_id": job.id, "activity": "active"})
    t.sudo()._guarded().write({"started_at": fields.Datetime.now() - timedelta(minutes=60)})
    t.action_stop(); return t.minutes, t.rate_per_hour
tryas("M31 tech books 60 min clock", lambda: clock(as_(TECH)), lambda: clock(SU))
job.invalidate_recordset()
log("job cost: parts", job.parts_total, "labour_cost", job.labour_cost, "total", job.total_repair_cost)
# evidence + submit qc
Ev = SU["fix.workshop.evidence"]
def evid(e):
    for kind in ("post_repair_photo", "test_log"):
        e["fix.workshop.evidence"].create({"job_id": job.id, "name": kind, "evidence_type": kind,
            "upload_file": base64.b64encode(b"\x89PNG evidence"), "upload_filename": kind + ".png"})
    e["fix.workshop.job"].browse(job.id).action_submit_qc()
    return job.state
tryas("M31 tech files evidence + submit QC", lambda: evid(as_(TECH)), lambda: evid(SU))
o.invalidate_recordset(); log("order now", o.state)
tryas("M31 QC pass by M01 QC inspector (no workshop QC role)", lambda: as_(QC)["fix.workshop.job"].browse(job.id).action_pass_qc(notes="ok"))
# what could QC do on the M01 side, bypassing the bench?  (savepoint only)
def m01_qc_bypass():
    e = as_(QC)
    ch = e["fix.qc.checklist"].create({"order_id": o.id, "item_ids": [(0, 0, {"name": "Power on", "passed": True})]})
    ch.action_complete()
    e["fix.service.order"].browse(o.id).action_ready()
    oo = e["fix.service.order"].browse(o.id); jj = SU["fix.workshop.job"].browse(job.id)
    return "order %s while job %s (no bench QC, no instrument)" % (oo.state, jj.state)
tryas("BYPASS: M01 QC inspector readies order via M01 checklist while job is qc_pending", m01_qc_bypass)
tryas("M31 workshop QC pass (admin su fallback only path)", lambda: 1/0, lambda: (job.action_pass_qc(notes="probe"), job.state, o.state)[1:])
o.invalidate_recordset(); log("order now", o.state)

# 4 settle as cashier, deliver as agent
shiftM = SU["fix.cash.shift"]
emp_c = user(CASHIER).employee_id
def opensh(e):
    return (shiftM._fd_open_shift_for(branch, company) or e["fix.cash.shift"].create({"branch_id": branch.id, "company_id": company.id,
            "operating_unit_id": branch.operating_unit_id.id, "operator_id": emp_c.id, "opening_float": 0.0})).id
tryas("M04 cashier opens Shewrapara shift", lambda: opensh(as_(CASHIER)), lambda: opensh(SU))
def settle(e):
    oo = e["fix.service.order"].browse(o.id)
    due = oo._fix_amount_due()
    oo.action_mark_settled(amount_bdt=due, reference="AUD1-CTR-1", source="counter", tender="cash")
    return due, oo.payment_settlement_state, oo.settlement_verified
tryas("M04 cashier counter settlement", lambda: settle(as_(CASHIER)), lambda: settle(SU))
def deliver(e):
    oo = e["fix.service.order"].browse(o.id)
    oo.action_send_delivery_otp()
    oo.action_verify_delivery_otp(otp=sent[fix_otp_util.bd_mobile(cust)])
    rep = e["ir.attachment"].create({"name": "rep.pdf", "datas": base64.b64encode(b"%PDF-1.4 x"), "res_model": "fix.service.order", "res_id": o.id})
    oo.write({"recipient_name": cust.name, "service_report_attachment_id": rep.id})
    oo.action_deliver()
    return oo.state
tryas("M01 agent hands over", lambda: deliver(as_(AGENT)), lambda: deliver(SU))
o.invalidate_recordset(); job.invalidate_recordset()
inv = SU["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
log("after delivery: order", o.state, "job", job.state, "invoice", inv.name, inv.state, inv.total_payable, "residual", inv.amount_residual, "warranty", o.service_warranty_until)
tryas("M01 agent closes", lambda: as_(AGENT)["fix.service.order"].browse(o.id).action_close(), lambda: o.action_close())
o.invalidate_recordset(); log("final order", o.state)

env.flush_all()
log("=== JOURNAL LINES ===")
Dim = SU["fix.journal.dimension"]
for l in SU["account.move.line"].search([("id", ">", aml0)], order="id"):
    d = Dim.search([("move_line_id", "=", l.id)], limit=1)
    log("  JL", l.move_id.name, l.move_id.state, l.journal_id.code, l.account_id.code, (l.account_id.name or "")[:30], "Dr %.2f Cr %.2f" % (l.debit, l.credit),
        "OU=%s" % (d.operating_unit_id.name or "-"), "BR=%s" % (d.branch_id.name or "-"), "P=%s" % (l.partner_id.name or "-"), (l.name or "")[:40])
for k in ("fix.inventory.valuation.suspense",):
    if k in env:
        log(k, SU[k].search_count([("create_date", ">=", fields.Datetime.now() - timedelta(minutes=30))]))
print("\n".join(R))
env.cr.rollback()
print("ROLLED BACK")




