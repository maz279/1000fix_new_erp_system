# AUD3 probe 1: M04 counter money -> ledger on fix_real_a02aud. ROLLED BACK.
import base64, traceback
from odoo import fields
from odoo.addons.cd_service_order.models import fix_otp_util

env = env(user=env.ref("base.user_admin").id, su=True)
P = env["ir.config_parameter"].sudo()
sent = {}
fix_otp_util.dispatch_otp = lambda phone, code, ttl, language="bn": sent.update({phone: code})
OUT = []
ctx = {}


def log(*a):
    OUT.append(" ".join(str(x) for x in a))


def step(name):
    def deco(fn):
        try:
            with env.cr.savepoint():
                out = fn()
            log("OK  ", name, "->", out)
            return out
        except Exception as e:  # noqa
            log("FAIL", name, "->", "%s: %s" % (type(e).__name__, str(e)[:400]))
            ctx["tb_" + name] = traceback.format_exc()[-1200:]
    return deco


def lines(move, title=""):
    if not move:
        log("   [%s] NO MOVE" % title)
        return
    env.flush_all()
    log("   [%s] move %s journal %s date %s state %s" % (title, move.name, move.journal_id.code, move.date, move.state))
    Dim = env["fix.journal.dimension"]
    for l in move.line_ids:
        d = Dim.search([("move_line_id", "=", l.id)], limit=1)
        log("      %-8s %-32s Dr %10.2f Cr %10.2f partner=%s | branch=%s OU=%s" % (
            l.account_id.code, (l.account_id.name or "")[:32], l.debit, l.credit,
            (l.partner_id.name or "-")[:20], d.branch_id.name or "-", d.operating_unit_id.name or "-"))


def acc(code):
    return env["account.account"].search([("code", "=", code)], limit=1)


def bal(account, partner=None):
    env.flush_all()
    dom = [("account_id", "=", account.id), ("parent_state", "=", "posted")]
    if partner:
        dom.append(("partner_id", "=", partner.id))
    return round(sum(env["account.move.line"].search(dom).mapped("balance")), 2)


company = env.company
branch = env["fix.branch"].search([("operating_unit_id", "!=", False), ("name", "ilike", "Shewrapara")], limit=1)
log("branch", branch.name, "OU", branch.operating_unit_id.name, "company", company.name)
drawer = acc("100108"); ar = acc("100201")
cust = env["res.partner"].create({"name": "AUD3 Customer Karim", "phone": "01711999877"})
brand = env["fix.brand"].search([], limit=1)
model = env["fix.device.model"].search([], limit=1) or env["fix.device.model"].create({"brand_id": brand.id, "name": "AUD3 Laptop 15", "device_type": "laptop"})
emp = env["hr.employee"].search([("company_id", "=", company.id)], limit=1)
log("NID threshold", env["fix.ar.receipt"]._nid_threshold(), "variance tolerance", env["fix.cash.shift"]._fd_tolerance(),
    "petty limit", env["fix.cash.movement"]._fd_petty_limit(), "refund_cash_max", P.get_param("cd_billing_engine.refund_cash_max"))


def new_order(sn, lines_, discount=0.0, cust_=None):
    c = cust_ or cust
    dev = env["fix.device"].create({"device_model_id": model.id, "owner_id": c.id, "serial_number": sn})
    o = env["fix.service.order"].create({"device_id": dev.id, "customer_id": c.id, "branch_id": branch.id,
                                         "fault_description": "AUD3 " + sn, "service_type": "walk_in",
                                         "order_category": "standard"})
    o.action_intake()
    o.action_start_diagnostic()
    est = env["fix.estimate"].create({"order_id": o.id, "discount": discount, "line_ids": [
        (0, 0, dict(l)) for l in lines_]})
    if o.state == "diagnostic":
        o.action_request_estimate()
    est.action_send()
    if est.grand_total > 25000:
        est._guarded().write({"customer_approval_ref": "AUD3-SIGNED-APPROVAL", "manager_approval_uid": env.ref("base.user_admin").id})
    est.action_approve()
    o.invalidate_recordset()
    return o, est


def to_ready(o):
    if o.state == "approved":
        o.action_start_repair()
    o.action_submit_qc()
    tmpl = env["fix.qms.gate"].sudo().search([("state", "=", "active"), ("checkpoint", "=", "qc_pass"), ("mandatory_checklist_id", "!=", False)]).mapped("mandatory_checklist_id")[:1]
    chk = env["fix.qc.checklist"].create({"order_id": o.id, "template_id": tmpl.id} if tmpl else {"order_id": o.id, "item_ids": [(0, 0, {"name": "Power", "passed": True})]})
    chk.item_ids.write({"passed": True})
    for f_ in ("visual_inspection_passed", "functional_test_passed", "safety_electrical_passed", "cleaning_sanitization_passed"):
        if f_ in chk._fields:
            chk[f_] = True
    if hasattr(chk, "action_complete"):
        chk.action_complete()
    o.action_ready()


def deliver(o):
    o.action_send_delivery_otp()
    o.action_verify_delivery_otp(otp=sent[fix_otp_util.bd_mobile(o.customer_id)])
    rep = env["ir.attachment"].create({"name": "rep.pdf", "datas": base64.b64encode(b"%PDF-1.4 x"), "res_model": o._name, "res_id": o.id})
    o.write({"recipient_name": o.customer_id.name, "service_report_attachment_id": rep.id})
    o.action_deliver()
    return env["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])


part = env["product.product"].search([("default_code", "!=", False), ("type", "!=", "service")], limit=1)
svc = env["product.product"].search([("default_code", "=", "CHG-SERVICE")], limit=1)
log("part product", part.default_code, part.type, "| service product", svc.default_code)


@step("A open shift")
def _():
    s = env["fix.cash.shift"].create({"branch_id": branch.id, "company_id": company.id,
        "operating_unit_id": branch.operating_unit_id.id, "operator_id": emp.id, "opening_float": 5000.0})
    ctx["shift"] = s
    return "shift %s %s float %s proposed %s" % (s.id, s.state, s.opening_float, s.proposed_float)


cashier = env["res.users"].with_context(no_reset_password=True).create({
    "name": "AUD3 Cashier", "login": "aud3.cashier@test",
    "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref("cd_front_desk.group_fd_cashier").id, env.ref("cd_service_order.group_so_cashier").id])],
    "company_ids": [(6, 0, company.ids)], "company_id": company.id})
env["hr.employee"].create({"name": "AUD3 Cashier", "user_id": cashier.id, "company_id": company.id})
if "operating_unit_ids" in cashier._fields:
    cashier.write({"operating_unit_ids": [(6, 0, branch.operating_unit_id.ids)]})


@step("L3 field part 500 unverified + counter cash balance by a real cashier; cashier verifies; what is booked")
def _():
    o, est = new_order("AUD3-SN-L3", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 1304.35, "line_type": "labour"}])
    to_ready(o)
    s = ctx["shift"]; c0 = s.cash_payments
    o.with_context(fd_settlement_tender="cash")._fix_record_settlement(500.0, "AUD3-FLD-L3", "field_collection")
    oc = o.with_user(cashier)
    oc.action_mark_settled(amount_bdt=1000.0, reference="AUD3-CTR-L3", source="counter", tender="cash")
    o.invalidate_recordset(); s.invalidate_recordset()
    a = "after counter (cashier): drawer +%.2f receipts %s settled %.2f verified %s src %s" % (
        s.cash_payments - c0, [(r.name, r.amount) for r in env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])],
        o.amount_settled_bdt, o.settlement_verified, o.settlement_source)
    try:
        with env.cr.savepoint():
            oc.action_verify_settlement()
            a += " | cashier verified -> verified %s" % o.settlement_verified
    except Exception as e:
        a += " | verify refused: %s" % str(e)[:160]
    o.invalidate_recordset()
    rs = env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])
    return a + " | final receipts %s (GL holds %.2f of 1500 taken)" % ([(r.name, r.amount, r.method) for r in rs], sum(rs.mapped("amount")))


@step("P COD: order Ready, rider collects the full amount on delivery leg (source cod)")
def _():
    o, est = new_order("AUD3-SN-P", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 1000.0, "line_type": "labour"}])
    to_ready(o)
    due = o._fix_amount_due()
    o._fix_record_settlement(due, "AUD3-COD-1", "cod")
    r = env["fix.ar.receipt"].search([("source_order_id", "=", o.id)], limit=1)
    lines(r.posted_move_id, "COD receipt %s %s" % (r.name, r.method))
    return "due %.2f state %s verified %s" % (due, o.payment_settlement_state, o.settlement_verified)


@step("Q counter sale bKash 2300 then refund -> GL")
def _():
    s = env["fix.counter.sale"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "product_id": svc.id, "quantity": 1, "unit_price": 2300.0, "payment_method": "bkash", "transaction_ref": "AUD3-BKQ"})
    s.action_confirm()
    lines(s.gl_move_id, "bkash sale %s %s" % (s.name, s.posting_state))
    return "posting %s note %s" % (s.posting_state, s.posting_note)


@step("S counter sale of a stocked part (consu) 1150 cash -> revenue account, stock leg, COGS?")
def _():
    s = env["fix.counter.sale"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "product_id": part.id, "quantity": 1, "unit_price": max(part.lst_price, 1150.0), "payment_method": "cash", "tendered_amount": 5000})
    s.action_confirm()
    lines(s.gl_move_id, "part sale %s %s" % (s.name, s.posting_state))
    return "posting %s stock %s note %s" % (s.posting_state, s.stock_state, (s.posting_note or "")[:200])

for l in OUT:
    print(l)
for k, v in ctx.items():
    if k.startswith("tb_"):
        print("\n---", k, "\n", v)
env.cr.rollback()
print("ROLLED BACK")
