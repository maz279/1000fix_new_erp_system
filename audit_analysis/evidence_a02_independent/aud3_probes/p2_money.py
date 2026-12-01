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


@step("B walk-in intake, BDT 300 cash diagnostic fee")
def _():
    dev = env["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD3-SN-1"})
    it = env["fix.walkin.intake"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "device_id": dev.id, "fault_description": "No power",
        "diagnostic_fee_bdt": 300.0, "payment_channel": "cash"})
    sig = env["ir.attachment"].create({"name": "sig.png", "raw": b"sig", "res_model": it._name, "res_id": it.id})
    it.write({"handover_method": "signature", "customer_signature_attachment_id": sig.id, "accessory_bag_barcode": "BAG-AUD3-1"})
    it.action_complete_handover()
    ctx["intake"] = it; ctx["o1"] = it.service_order_id
    r = it.diagnostic_fee_receipt_id
    lines(r.posted_move_id, "diag fee receipt %s method %s advance %s" % (r.name, r.method, r.is_order_advance))
    return "order %s fee receipt %s shift cash_payments %.2f" % (it.service_order_id.name, r.name, ctx["shift"].cash_payments)


@step("C estimate part 2000 + labour 1000, header discount 100; approve; ready")
def _():
    o = ctx["o1"]
    o.action_start_diagnostic()
    est = env["fix.estimate"].create({"order_id": o.id, "discount": 100.0, "line_ids": [
        (0, 0, {"description": "Board", "product_id": part.id, "quantity": 1, "unit_price": 2000.0, "line_type": "part"}),
        (0, 0, {"description": "Labour", "product_id": svc.id, "quantity": 1, "unit_price": 1000.0, "line_type": "labour"})]})
    if o.state == "diagnostic":
        o.action_request_estimate()
    est.action_send(); est.action_approve(); o.invalidate_recordset()
    to_ready(o)
    return "estimate sub %.2f vat %.2f grand %.2f; order %s due %.2f" % (est.subtotal if 'subtotal' in est._fields else -1, est.vat_amount, est.grand_total, o.state, o._fix_amount_due())


@step("D counter settles balance by bKash TrxID AUD3-BK-1")
def _():
    o = ctx["o1"]; due = o._fix_amount_due()
    o.action_mark_settled(amount_bdt=due, reference="AUD3-BK-1", source="counter", tender="bkash")
    r = o.settlement_receipt_id
    lines(r.posted_move_id, "settlement receipt %s %s" % (r.name, r.method))
    return "due %.2f receipt %s; drawer cash_payments %.2f (bkash must not enter)" % (due, r.name, ctx["shift"].cash_payments)


@step("E deliver -> tax invoice at delivery")
def _():
    o = ctx["o1"]
    inv = deliver(o)
    ctx["inv1"] = inv
    lines(inv.posted_move_id, "invoice %s" % inv.name)
    for l in inv.line_ids:
        log("      inv line: %s qty %s unit %.2f disc %s vat %s total %s" % (l.description if 'description' in l._fields else l.name,
            l.quantity, l.unit_price, getattr(l, 'discount', '?'), getattr(l, 'vat_amount', '?'), getattr(l, 'line_total', '?')))
    return "invoice %s state %s total %.2f residual %.2f; customer AR bal %.2f; mushak %s" % (
        inv.name, inv.state, inv.total_payable, inv.amount_residual, bal(ar, cust), getattr(inv, 'mushak_no', '') or getattr(inv, 'mushak_id', False) and inv.mushak_id.mushak_no)


@step("E2 render 80mm + A4 invoice print, check commercial standard columns")
def _():
    inv = ctx["inv1"]
    R = env["ir.actions.report"]
    out = []
    for rep in ("cd_doc_suite.report_invoice_receipt", "cd_doc_suite.report_invoice"):
        html = R._render_qweb_html(rep, inv.ids)[0].decode() if isinstance(R._render_qweb_html(rep, inv.ids)[0], bytes) else R._render_qweb_html(rep, inv.ids)[0]
        import re
        txt = re.sub(r"<[^>]+>", " ", html); txt = re.sub(r"\s+", " ", txt)
        open(r"C:\Users\DELL\AppData\Local\Temp\a02aud\aud3\%s.txt" % rep.split(".")[1], "w", encoding="utf-8").write(txt)
        out.append("%s: SL=%s Code=%s Qty=%s Unit=%s Disc=%s VAT=%s Mushak=%s BIN=%s len=%d" % (rep, "SL" in txt, part.default_code in txt,
                   "Qty" in txt, ("Unit" in txt or "Rate" in txt), ("Disc" in txt), "VAT" in txt, "6.3" in txt, "BIN" in txt, len(txt)))
    return " || ".join(out)


@step("I high-value cash: order due 60,000, counter cash without/with NID check")
def _():
    o, est = new_order("AUD3-SN-HV", [{"description": "Mainboard", "product_id": svc.id, "quantity": 1, "unit_price": 52174.0, "line_type": "labour"}])
    to_ready(o)
    due = o._fix_amount_due(); res = ["due %.2f" % due]
    try:
        with env.cr.savepoint():
            o.action_mark_settled(amount_bdt=due, reference="AUD3-HV-1", source="counter", tender="cash")
            res.append("NO-NID cash ACCEPTED")
    except Exception as e:
        res.append("refused w/o NID: %s" % str(e)[:120])
    notice = env["fix.transparency.notice"].search([("active", "=", True), ("retired_at", "=", False)], limit=1)
    res.append("notice %s" % (notice.version if notice else "NONE ON fix_real"))
    if notice:
        chk = env["fix.cash.id.check"].create({"order_id": o.id, "partner_id": o.customer_id.id, "notice_version_id": notice.id,
                                              "notice_presented": True, "nid_number": "1234567890"})
        o.action_mark_settled(amount_bdt=due, reference="AUD3-HV-1", source="counter", tender="cash")
        r = o.settlement_receipt_id
        lines(r.posted_move_id, "HV receipt %s check %s" % (r.name, r.cash_id_check_id.name))
        res.append("check %s last4 %s amount %.2f" % (chk.name, chk.nid_last4, chk.amount))
    return " | ".join(res)


@step("I2 HV split: order 80,000: field part payment 40,000 cash + counter balance 40,000 cash -> any NID?")
def _():
    o, est = new_order("AUD3-SN-HV2", [{"description": "Panel", "product_id": svc.id, "quantity": 1, "unit_price": 69565.22, "line_type": "labour"}])
    to_ready(o)
    due = o._fix_amount_due(); half = round(due / 2, 2)
    o.with_context(fd_settlement_tender="cash")._fix_record_settlement(half, "AUD3-FLD-HV2", "field_collection")
    o.invalidate_recordset()
    o.action_mark_settled(amount_bdt=round(due - half, 2), reference="AUD3-CTR-HV2", source="counter", tender="cash")
    rs = env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])
    return "due %.2f; state %s verified %s; receipts %s; no NID asked" % (due, o.payment_settlement_state, o.settlement_verified,
                                                                         [(r.name, r.amount, r.method) for r in rs])


@step("N2 declined repair: diag fee 500 then estimate declined -> fee invoice")
def _():
    dev = env["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD3-SN-N2"})
    it = env["fix.walkin.intake"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "device_id": dev.id, "fault_description": "x", "diagnostic_fee_bdt": 500.0, "payment_channel": "cash"})
    sig = env["ir.attachment"].create({"name": "s.png", "raw": b"s", "res_model": it._name, "res_id": it.id})
    it.write({"handover_method": "signature", "customer_signature_attachment_id": sig.id, "accessory_bag_barcode": "BAG-AUD3-N2"})
    it.action_complete_handover()
    o = it.service_order_id
    o.action_cancel(reason_code="estimate_declined", note="too costly")
    inv = env["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
    lines(inv.posted_move_id, "declined fee invoice %s" % inv.name)
    return "invoice %s total %.2f residual %.2f; fee receipt unapplied %.2f" % (inv.name, inv.total_payable, inv.amount_residual, it.diagnostic_fee_receipt_id.unapplied_amount)


@step("L2 field part 500 unverified, counter balance 1000 cash, then technician's 500 accepted into drawer")
def _():
    o, est = new_order("AUD3-SN-L2", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 1304.35, "line_type": "labour"}])
    to_ready(o)
    s = ctx["shift"]; c0 = s.cash_payments; f0 = s.field_cash_deposited
    o.with_context(fd_settlement_tender="cash")._fix_record_settlement(500.0, "AUD3-FLD-L2", "field_collection")
    o.invalidate_recordset()
    o.action_mark_settled(amount_bdt=round(o._fix_amount_due() - 500.0, 2), reference="AUD3-CTR-L2", source="counter", tender="cash")
    st1 = "after counter: drawer cash_payments +%.2f, receipts %s, verified %s amount_verified %.2f" % (
        s.cash_payments - c0, [(r.name, r.amount) for r in env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])], o.settlement_verified, o.amount_verified_bdt)
    # the technician hands the 500 in: the shift takes it as field cash, a cashier verifies
    s._post_field_cash(500.0, reference="field cash %s" % o.name, order=o)
    try:
        with env.cr.savepoint():
            o.action_verify_settlement()
    except Exception as e:
        log("   verify err", str(e)[:200])
    o.invalidate_recordset(); s.invalidate_recordset()
    rs = env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])
    for r in rs:
        lines(r.posted_move_id, "L2 receipt %s %.2f" % (r.name, r.amount))
    return st1 + " || after hand-in: drawer cash +%.2f field +%.2f (physical cash 1500); receipts %s total %.2f; verified %s" % (
        s.cash_payments - c0, s.field_cash_deposited - f0, [(r.name, r.amount) for r in rs], sum(rs.mapped("amount")), o.settlement_verified)


@step("R real roles: who can settle at the counter, and can a front-desk cashier read the order's invoice to print it?")
def _():
    g = lambda x: env.ref(x)
    out = []
    for xml in ("cd_front_desk.group_fd_cashier", "cd_service_order.group_so_cashier", "cd_front_desk.group_fd_branch_manager",
                "cd_front_desk.group_fd_refund_approver", "cd_service_order.group_so_supervisor"):
        users = env["res.users"].search([("share", "=", False), ("active", "=", True)]).filtered(lambda u: u.has_group(xml))
        ous = set()
        for u in users:
            if "operating_unit_ids" in u._fields:
                ous |= set(u.operating_unit_ids.ids)
        out.append("%s=%d users / %d OUs" % (xml.split(".")[1], len(users), len(ous)))
    cashier = env["res.users"].search([("share", "=", False)]).filtered(lambda u: u.has_group("cd_front_desk.group_fd_cashier"))[:1]
    inv = ctx.get("inv1")
    if cashier and inv:
        try:
            inv.with_user(cashier).check_access("read"); out.append("cashier %s CAN read invoice" % cashier.login)
        except Exception as e:
            out.append("cashier %s cannot read invoice: %s" % (cashier.login, str(e)[:80]))
    return " | ".join(out)

for l in OUT:
    print(l)
for k, v in ctx.items():
    if k.startswith("tb_"):
        print("\n---", k, "\n", v)
env.cr.rollback()
print("ROLLED BACK")
