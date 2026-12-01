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
        est._guarded().write({"customer_approval_ref": "AUD3-SIGNED-APPROVAL"})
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


@step("F counter sale cash, service product 1150, confirm -> Mushak + GL; refund -> reverse")
def _():
    s = env["fix.counter.sale"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "product_id": svc.id, "quantity": 1, "unit_price": 1150.0, "payment_method": "cash", "tendered_amount": 1200})
    s.action_confirm()
    lines(s.gl_move_id, "counter sale %s posting %s note %s" % (s.name, s.posting_state, s.posting_note))
    s.action_request_refund(reason="customer_changed_mind" if "customer_changed_mind" in dict(s._fields["refund_reason_code"].selection) else list(dict(s._fields["refund_reason_code"].selection))[0])
    try:
        s.action_approve_refund()
    except Exception as e:
        log("   refund approve (su) err:", e)
        s.with_context(fix_approval_routed=True).action_approve_refund()
    lines(s.gl_reversal_move_id, "counter refund %s posting %s" % (s.name, s.posting_state))
    return "sale %s mushak %s note %s; shift pay %.2f ref %.2f" % (s.name, s.mushak_id.mushak_no, s.mushak_note_id.mushak_no, ctx["shift"].cash_payments, ctx["shift"].cash_refunds)


@step("F2 counter sale cash 15000 refund -> paid in cash from drawer (M20 caps cash refunds at 10000)")
def _():
    s = env["fix.counter.sale"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "product_id": svc.id, "quantity": 1, "unit_price": 15000.0, "payment_method": "cash", "tendered_amount": 15000})
    s.action_confirm()
    s.action_request_refund(reason=list(dict(s._fields["refund_reason_code"].selection))[0])
    try:
        s.action_approve_refund()
    except Exception as e:
        log("   approve err", str(e)[:200]); s.with_context(fix_approval_routed=True).action_approve_refund()
    return "refunded %s in cash; shift refunds %.2f" % (s.state, ctx["shift"].cash_refunds)


@step("G TrxID reuse: counter sale bKash TX AUD3-DUP, second counter sale same TX, then order settle same TX")
def _():
    mk = lambda: env["fix.counter.sale"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "product_id": svc.id, "quantity": 1, "unit_price": 500.0, "payment_method": "bkash", "transaction_ref": "AUD3-DUP"})
    a = mk(); a.action_confirm()
    b = mk()
    res = []
    try:
        with env.cr.savepoint():
            b.action_confirm(); res.append("2nd counter sale same TrxID ACCEPTED (%s, GL %s)" % (b.name, b.gl_move_id.name))
    except Exception as e:
        res.append("2nd sale refused: %s" % str(e)[:150])
    o, est = new_order("AUD3-SN-G", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 500.0, "line_type": "labour"}])
    to_ready(o)
    try:
        with env.cr.savepoint():
            o.action_mark_settled(amount_bdt=o._fix_amount_due(), reference="AUD3-DUP", source="counter", tender="bkash")
            res.append("order settle with counter-sale TrxID ACCEPTED receipt %s" % o.settlement_receipt_id.name)
    except Exception as e:
        res.append("order settle refused: %s" % str(e)[:150])
    lines(a.gl_move_id, "bkash counter sale %s" % a.name)
    return " | ".join(res)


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


@step("L field part payment 500 (unverified) then counter cash balance -> drawer/receipt double count?")
def _():
    o, est = new_order("AUD3-SN-L", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 1304.35, "line_type": "labour"}])
    to_ready(o)
    due = o._fix_amount_due()
    s = ctx["shift"]; before_cash = s.cash_payments
    o.with_context(fd_settlement_tender="cash")._fix_record_settlement(500.0, "AUD3-FLD-L", "field_collection")
    o.invalidate_recordset()
    bal_due = round(due - 500.0, 2)
    o.action_mark_settled(amount_bdt=bal_due, reference="AUD3-CTR-L", source="counter", tender="cash")
    s.invalidate_recordset()
    rs = env["fix.ar.receipt"].search([("source_order_id", "=", o.id)])
    for r in rs:
        lines(r.posted_move_id, "L receipt %s %.2f" % (r.name, r.amount))
    return "due %.2f; counter took %.2f; drawer +%.2f; receipts %s; settled %.2f verified %s" % (
        due, bal_due, s.cash_payments - before_cash, [(r.name, r.amount) for r in rs], o.amount_settled_bdt, o.settlement_verified)


@step("M paid order (counter cash) cancelled at Ready by supervisor -> refund hand-back")
def _():
    o, est = new_order("AUD3-SN-M", [{"description": "Lab", "product_id": svc.id, "quantity": 1, "unit_price": 2000.0, "line_type": "labour"}])
    to_ready(o)
    o.action_mark_settled(amount_bdt=o._fix_amount_due(), reference="AUD3-CTR-M", source="counter", tender="cash")
    o.action_cancel(reason_code="other", note="customer wants device back")
    ev = env["fix.event.outbox"].search([("aggregate", "=", o._name), ("aggregate_id", "=", o.id), ("event_type", "=", "service_order.refund_requested")], limit=1)
    res = env["fix.finance.handback"].consume_service_order_refund_requested(ev._relay_event_dict())
    rf = env[res["model"]].browse(res["id"])
    out = "order %s %s; handback %s %s amount %.2f method %s" % (o.name, o.payment_settlement_state, rf._name, rf.name, rf.amount, getattr(rf, "method", "?"))
    try:
        with env.cr.savepoint():
            rf.action_authorise()
            pe = env["fix.payment.execution"].search([("name", "=", rf.payment_instruction)], limit=1)
            out += "; authorised -> %s state %s method %s debit %s credit-acct %s journal %s" % (pe.name, pe.state, getattr(pe, "method", "?"),
                     getattr(pe, "debit_account_id", False) and pe.debit_account_id.code, getattr(pe, "credit_account_id", False) and pe.credit_account_id.code,
                     getattr(pe, "journal_id", False) and pe.journal_id.code)
            ctx["pe"] = pe
    except Exception as e:
        out += "; authorise err %s" % str(e)[:200]
    return out + "; drawer refunds %.2f (does the drawer learn of a cash refund?)" % ctx["shift"].cash_refunds


@step("N diag-fee order cancelled 'other' (not declined) before estimate: fate of advance")
def _():
    dev = env["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": "AUD3-SN-N"})
    it = env["fix.walkin.intake"].create({"branch_id": branch.id, "operating_unit_id": branch.operating_unit_id.id,
        "customer_id": cust.id, "device_id": dev.id, "fault_description": "x", "diagnostic_fee_bdt": 500.0, "payment_channel": "cash"})
    sig = env["ir.attachment"].create({"name": "s.png", "raw": b"s", "res_model": it._name, "res_id": it.id})
    it.write({"handover_method": "signature", "customer_signature_attachment_id": sig.id, "accessory_bag_barcode": "BAG-AUD3-N"})
    it.action_complete_handover()
    o = it.service_order_id
    o.action_cancel(reason_code="other", note="customer took device away")
    ev = env["fix.event.outbox"].search([("aggregate", "=", o._name), ("aggregate_id", "=", o.id), ("event_type", "=", "service_order.refund_requested")])
    r = it.diagnostic_fee_receipt_id
    inv = env["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
    return "order %s settle %s; refund events %d; fee receipt %s unapplied %.2f; invoices %s" % (
        o.state, o.payment_settlement_state, len(ev), r.name, r.unapplied_amount, inv.mapped("name"))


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


@step("H cash-outs: petty conveyance 300, staff advance 2000, safe drop 500")
def _():
    s = ctx["shift"]; M = env["fix.cash.movement"]; res = []
    m1 = M.create({"shift_id": s.id, "movement_type": "petty_expense", "amount": 300, "expense_category": "conveyance", "reason": "Rickshaw"})
    m1.action_post(); lines(m1.move_id, "petty %s state %s" % (m1.name, m1.state))
    emp2 = env["hr.employee"].search([("company_id", "=", company.id), ("work_contact_id", "!=", False)], limit=1, offset=3)
    m2 = M.create({"shift_id": s.id, "movement_type": "staff_advance", "amount": 2000, "employee_id": emp2.id, "reason": "advance"})
    try:
        with env.cr.savepoint():
            m2.action_post(); res.append("staff advance posted WITHOUT approval (su)")
    except Exception as e:
        res.append("advance needs approval: %s" % str(e)[:100])
        m2.action_approve(); m2.action_post()
    lines(m2.move_id, "staff advance %s" % m2.name)
    m3 = M.create({"shift_id": s.id, "movement_type": "safe_drop", "amount": 500, "reason": "safe"})
    try:
        with env.cr.savepoint():
            m3.action_post(); res.append("safe drop posted %s" % m3.move_id.name)
    except Exception as e:
        res.append("safe drop refused: %s" % str(e)[:160])
    return " | ".join(res) + "; shift advances %.2f" % s.cash_advances


@step("J close shift with a BDT 50 shortage, confirm, variance posting; M50 deposit")
def _():
    s = ctx["shift"]
    s.action_close_shift()
    exp = round(s.expected_closing, 2)
    target = exp - 50
    rest = target; count = {}
    for n, v in (("denom_1000_count", 1000), ("denom_500_count", 500), ("denom_100_count", 100), ("denom_50_count", 50), ("denom_10_count", 10)):
        count[n], rest = int(rest // v), round(rest % v, 2)
    count["coins_amount"] = rest
    s.write(count)
    s.action_submit_blind_count()
    try:
        s.action_confirm_closed()
    except Exception as e:
        log("   confirm err:", str(e)[:200])
        s.action_approve_variance(); s.action_confirm_closed()
    lines(s.variance_move_id, "variance shift %s exp %.2f counted %.2f var %.2f" % (s.id, s.expected_closing, s.closing_counted, s.variance))
    bank = env["account.journal"].search([("type", "=", "bank"), ("company_id", "=", company.id)], limit=1)
    Dep = env["fix.cash.deposit"]
    dep = Dep.create({"operating_unit_id": branch.operating_unit_id.id, "branch_id": branch.id, "journal_id": bank.id,
                      "business_date": s.shift_date, "amount": round(s.closing_counted - s.opening_float, 2),
                      "carrier": Dep._fields["carrier"].selection[0][0], "slip_no": "AUD3-SLIP"})
    dep.action_dispatch()
    lines(dep.dispatch_move_id, "deposit %s" % dep.name)
    return "shift %s; float %.2f payments %.2f refunds %.2f advances %.2f field %.2f; drawer GL net %.2f" % (
        s.state, s.opening_float, s.cash_payments, s.cash_refunds, s.cash_advances, s.field_cash_deposited, bal(drawer))


@step("K negative coins + cash-out larger than the drawer, fresh shift at another branch")
def _():
    b2 = env["fix.branch"].search([("operating_unit_id", "!=", False), ("id", "!=", branch.id)], limit=1, offset=5)
    s = env["fix.cash.shift"].create({"branch_id": b2.id, "company_id": company.id, "operating_unit_id": b2.operating_unit_id.id,
                                      "operator_id": emp.id, "opening_float": 100.0})
    m = env["fix.cash.movement"].create({"shift_id": s.id, "movement_type": "petty_expense", "amount": 450, "reason": "more than float"})
    m.action_post()
    s.action_close_shift()
    s.write({"coins_amount": -350.0})
    s.action_submit_blind_count()
    return "branch %s float 100, petty 450 POSTED (drawer expected %.2f); count with coins -350 accepted: counted %.2f variance %.2f" % (
        b2.name, s.expected_closing, s.closing_counted, s.variance)

for l in OUT:
    print(l)
for k, v in ctx.items():
    if k.startswith("tb_"):
        print("\n---", k, "\n", v)
env.cr.rollback()
print("ROLLED BACK")
