# AUD2 probe 1: M02 field cash custody chain + daily reconciliation, fix_real_a02aud. ROLLED BACK.
import traceback
from odoo import fields
env = env(user=env.ref("base.user_admin").id, su=True)
P = env["ir.config_parameter"].sudo()
company = env.company
out = []
def log(*a):
    out.append(" ".join(str(x) for x in a))
def acc(code):
    return env["account.account"].search([("code", "=", code), ("company_ids", "in", company.id)], limit=1)
def bal(code, partner=None):
    env.flush_all()
    dom = [("account_id", "=", acc(code).id), ("parent_state", "=", "posted")]
    if partner:
        dom.append(("partner_id", "=", partner.id))
    return round(sum(env["account.move.line"].search(dom).mapped("balance")), 2)
def lines(move):
    r = []
    for l in move.line_ids:
        ou = getattr(l, "operating_unit_id", False)
        r.append("   %s %s Dr %.2f Cr %.2f partner=%s ou=%s" % (l.account_id.code, l.account_id.name, l.debit, l.credit, l.partner_id.name, ou.name if ou else "-"))
    return "\n".join(r)
def newmoves(since_id):
    return env["account.move"].search([("id", ">", since_id)], order="id")

branch = env["fix.branch"].search([("name", "=", "Motijheel Service Center")], limit=1)
ou = branch.operating_unit_id
fs_user = env.ref("cd_field_service.group_fix_field_service_user")
techs = fs_user.all_user_ids.filtered(lambda u: u.active and not u.share and u.id != 2).sorted("id")
log("field-service-user group active holders:", len(techs), techs.mapped("login")[:8])
disp = env["res.users"].search([("login", "=", "shariful.islam@1000fix.com")])
log("dispatcher", disp.login, "in dispatcher group:", disp.has_group("cd_field_service.group_fix_field_service_manager"))
emps = env["hr.employee"].search([("user_id", "in", techs.ids)])
tA = emps[:1]; tB = emps[1:2]
log("tech A", tA.name, tA.user_id.login, "tech B", tB.name, tB.user_id.login)
cust = env["res.partner"].create({"name": "AUD2 Customer", "phone": "01711000222"})
lap = env["fix.competency"].search([("device_type", "=", "laptop")], limit=1)
m3 = env["fix.device.model"].search([("brand_id", "=", lap.brand_id.id), ("device_type", "=", "laptop")], limit=1) \
    or env["fix.device.model"].create({"brand_id": lap.brand_id.id, "name": "AUD2 Laptop", "device_type": "laptop"})
emp_any = env["hr.employee"].search([("company_id", "=", company.id)], limit=1)
Shift = env["fix.cash.shift"]
shift = Shift._fd_open_shift_for(branch, company) or Shift.create(
    {"branch_id": branch.id, "company_id": company.id, "operating_unit_id": ou.id, "operator_id": emp_any.id, "opening_float": 0.0})
cashier = env["res.users"].with_context(no_reset_password=True).create({
    "name": "AUD2 Cashier", "login": "aud2.cashier@test",
    "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref("cd_front_desk.group_fd_cashier").id, env.ref("cd_service_order.group_so_cashier").id])],
    "company_ids": [(6, 0, company.ids)], "company_id": company.id})
env["hr.employee"].create({"name": "AUD2 Cashier", "user_id": cashier.id, "company_id": company.id})
cashier.write({"assigned_operating_unit_ids": [(6, 0, ou.ids)], "default_operating_unit_id": ou.id})
fin = env["res.users"].search([("group_ids", "in", env.ref("account.group_account_manager").id), ("active", "=", True), ("share", "=", False), ("id", "!=", 2)], limit=1)
log("finance manager", fin.login)

def make_job(tech, sn):
    dev = env["fix.device"].create({"device_model_id": m3.id, "owner_id": cust.id, "serial_number": sn})
    o = env["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id,
        "fault_description": "no power", "service_type": "onsite", "order_category": "standard"})
    o.action_intake(); o.action_start_diagnostic()
    est = env["fix.estimate"].create({"order_id": o.id, "line_ids": [(0, 0, {"description": "On-site repair", "quantity": 1, "unit_price": 1500.0, "line_type": "labour"})]})
    if o.state == "diagnostic":
        o.action_request_estimate()
    est.action_send(); est.action_approve()
    o.action_create_field_order()
    fo = env["fix.field.order"].search([("order_id", "=", o.id)], limit=1)
    fo.action_request_dispatch()
    r = fo.with_user(disp).action_request_certification_waiver(waiver="%d aud2 probe no certs on DB" % tech.id)
    w = env["fix.certification.waiver"].browse(r["waiver_id"])
    Task = env["fix.workflow.task"].sudo()
    task = Task.search([("request_id", "=", w.approval_request_id.id), ("state", "=", "pending")], limit=1)
    log("waiver task assignees", Task.search([("request_id", "=", w.approval_request_id.id), ("state", "=", "pending")]).mapped("assigned_user_id.login"))
    task.with_user(task.assigned_user_id).action_approve()
    fo.action_dispatch(technician_id=tech.id)
    tu = tech.user_id
    f = fo.with_user(tu)
    f.action_accept(); f.action_start_travel(); f.action_arrive(position="23.7905, 90.3735"); f.action_start_work()
    due = o._fix_amount_due()
    f.action_record_collection(amount=due, method="cash")
    sig = env["ir.attachment"].create({"name": "s.png", "raw": b"sig", "mimetype": "image/png", "res_model": fo._name, "res_id": fo.id})
    fo._fix_attach_field_evidence(sig, "signature", signer="cust")
    pic = env["ir.attachment"].create({"name": "a.jpg", "raw": b"JPEG", "mimetype": "image/jpeg", "res_model": fo._name, "res_id": fo.id})
    fo._fix_attach_field_evidence(pic, "post_work_photo")
    f.write({"work_summary": "fixed"})
    f.action_complete()
    return o, fo, due

try:
    log("service order has technician_id field:", "technician_id" in env["fix.service.order"]._fields)
    # ---------------- Scenario A: perfect technician (cash handed in same day)
    m0 = env["account.move"].search([], order="id desc", limit=1).id
    oA, foA, dueA = make_job(tA, "AUD2-SN-A")
    log("A: order", oA.name, "due", dueA, "field", foA.state, foA.onsite_payment_state, "receipt", foA.onsite_receipt_no)
    foA.with_user(tA.user_id).action_handover_field_cash()
    foA.with_user(cashier).action_accept_field_cash(shift_id=shift.id)
    oA.invalidate_recordset(); foA.invalidate_recordset()
    log("A: after accept field", foA.onsite_payment_state, "order", oA.payment_settlement_state, "verified", oA.settlement_verified)
    for mv in newmoves(m0):
        log("  A move", mv.name, mv.ref, "\n" + lines(mv))
    m1 = env["account.move"].search([], order="id desc", limit=1).id
    rA = env["fix.field.cash.recon"].with_user(tA.user_id).create({"employee_id": tA.id, "counted_amount": 0.0})
    log("A recon", rA.name, "collected", rA.cash_collected, "handed", rA.cash_handed_over, "outstanding", rA.cash_outstanding,
        "receipts_amount", rA.receipts_amount)
    rA.with_user(tA.user_id).action_submit()
    log("A after submit: variance", rA.variance, "receipts_variance", rA.receipts_variance, "variance_state", rA.variance_state)
    rA.with_user(disp).action_confirm()
    rA.invalidate_recordset()
    log("A after confirm: state", rA.state, "variance_state", rA.variance_state, "shortfall", rA.shortfall_amount, "shortage_booked", rA.shortage_booked)
    for mv in newmoves(m1):
        log("  A recon move", mv.name, mv.ref, "\n" + lines(mv))
except Exception:
    log("A FAILED", traceback.format_exc()[-2500:])

try:
    # ---------------- Scenario B: technician has NOT handed in; counts 0
    m2 = env["account.move"].search([], order="id desc", limit=1).id
    oB, foB, dueB = make_job(tB, "AUD2-SN-B")
    log("B: order", oB.name, "due", dueB, "field", foB.state, foB.onsite_payment_state)
    rB = env["fix.field.cash.recon"].with_user(tB.user_id).create({"employee_id": tB.id, "counted_amount": 0.0, "variance_reason": "lost"})
    rB.with_user(tB.user_id).action_submit()
    rB.with_user(disp).action_confirm()
    rB.invalidate_recordset()
    log("B recon: outstanding", rB.cash_outstanding, "variance", rB.variance, "shortage_booked", rB.shortage_booked)
    for mv in newmoves(m2):
        log("  B recon move", mv.name, mv.ref, "\n" + lines(mv))
    ar_code = P.get_param("cd_billing_engine.account_code.ar") or "100201"
    log("B: customer AR balance after shortage booked", bal(ar_code, cust), "| employee on 2001821", bal("2001821", tB.work_contact_id))
    # later the technician hands the cash in after all
    m3_ = env["account.move"].search([], order="id desc", limit=1).id
    foB.with_user(tB.user_id).action_handover_field_cash()
    foB.with_user(cashier).action_accept_field_cash(shift_id=shift.id)
    for mv in newmoves(m3_):
        log("  B late hand-in move", mv.name, mv.ref, "\n" + lines(mv))
    log("B: employee on 2001821 after cash handed in", bal("2001821", tB.work_contact_id), "| still blocked D20?",
        bool(env["fix.field.order"]._fix_overdue_cash_orders(tB)))
except Exception:
    log("B FAILED", traceback.format_exc()[-2500:])

print("\n".join(out))
env.cr.rollback()
print("ROLLED BACK")
