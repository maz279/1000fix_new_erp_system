# AUD4 probe 2: M05 go-live, SLA credit -> M63 -> apply -> M20 credit note, suspension, session, ticket. Rollback.
from datetime import timedelta
from odoo import fields, api, SUPERUSER_ID
from odoo.exceptions import UserError, AccessError, ValidationError

def P(*a):
    print("P2|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
        P(label, "OK ->", r)
        return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:260].replace("\n", " "))

ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
customer = env["res.partner"].create({"name": "AUD4 MSP Client2", "is_company": True, "phone": "01711000333"})
today = fields.Date.context_today(env["res.partner"])
c = env["fix.contract"].create({"name": "AUD4 managed2", "customer_id": customer.id, "family": "managed", "state": "active",
    "operating_unit_id": ou.id, "date_start": today - timedelta(days=65), "date_end": today + timedelta(days=300), "annual_value": 120000.0})
msp = env["fix.msp.contract"].create({"name": "AUD4 MSP2", "contract_id": c.id, "operating_unit_id": ou.id,
    "device_count": 4, "per_device_monthly": 2500.0, "sla_target_pct": 95.0})
Sub = env["fix.subscription"].sudo()
Sub.consume_contract_activated({"aggregate_id": c.id})
sub = Sub.search([("contract_id", "=", c.id)])
P("sub", sub.id, sub.recurring_amount, sub.state, "gate" , sub.service_gate if "service_gate" in sub._fields else "-")

admin = env.ref("base.user_admin")
appr = env["res.users"].search([("login", "=", "ashish.kumar@1000fix.com")])
appr2 = env["res.users"].search([("login", "=", "mainul.hasan@1000fix.com")])
label = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
report = env["fix.msp.service.report"]._guarded().create({"msp_contract_id": msp.id, "period_label": label, "sla_attainment": 0.80})
msp.action_compute_sla_credits()
credit = env["fix.msp.sla.credit"].search([("msp_contract_id", "=", msp.id)])
P("credit", credit.id, credit.credit_amount, credit.state)

# a plain internal user (no M05 role) tries to request / manual override
plain = env["res.users"].search([("share", "=", False), ("active", "=", True), ("id", "not in", [admin.id, appr.id, appr2.id])], limit=1)
plain = plain.filtered(lambda u: not u.has_group("cd_msp_contract.group_msp_engineer") and not u.has_group("cd_msp_contract.group_msp_credit_approver")) or plain
P("plain user", plain.login)
tryit("plain reads credit", lambda: credit.with_user(plain).read(["credit_amount"]))
tryit("plain writes manual_amount", lambda: credit.with_user(plain).write({"manual_amount": 9000}))
tryit("plain requests approval", lambda: credit.with_user(plain).action_request_approval(justification="x"))

credit.with_user(admin).action_request_approval(justification="service month missed target")
req = credit.approval_request_id
tasks = env["fix.workflow.task"].sudo().search([("request_id", "=", req.id)])
P("request", req.name, req.state, "tasks", [(t.assigned_user_id.login, t.state if "state" in t._fields else "") for t in tasks])
t = tasks.filtered(lambda t: t.assigned_user_id == appr)[:1] or tasks[:1]
appr = t.assigned_user_id or appr
tryit("approver approves in inbox", lambda: t.with_user(appr).action_approve(comment="ok"))
credit.invalidate_recordset()
P("credit after approve", credit.state, credit.approved_by_id.login, credit.approved_amount)
# SoD: same approver applies
tryit("same approver applies", lambda: credit.with_user(appr).action_apply())
credit.invalidate_recordset()
P("credit after apply", credit.state, credit.applied_by_id.login)
ev = env["fix.event.outbox"].sudo().search([("event_type", "=", "msp.sla_credit_applied"), ("aggregate_id", "=", credit.id)], order="id desc", limit=1)
P("event", ev.id, ev.status)
if ev:
    out = tryit("consumer", lambda: env["fix.finance.handback"].sudo().consume_msp_sla_credit_applied(ev._relay_event_dict()))
    note = env["fix.credit.note"].sudo().search([("source_model", "=", "fix.msp.sla.credit"), ("source_id", "=", credit.id)])
    P("credit note", note.id, note.state, note.amount, note.source_amount, note.invoice_id.id, note.customer_id.name, note.operating_unit_id.name)
    tryit("submit credit note without invoice", lambda: note.action_submit())

# suspension: subscription held for non-payment -> M05 service?
def hold():
    vals = {"state": "hold"} if "hold" in [k for k, _ in sub._fields["state"].selection] else {}
    sub.with_context(fix_guard_open=True)._guarded().write(vals) if hasattr(sub, "_guarded") else sub.write(vals)
    sub.invalidate_recordset()
    if "service_gate" in sub._fields:
        sub._guarded().write({"service_gate": "closed", "service_gate_reason": "suspended for non-payment"}) if "service_gate_reason" in sub._fields else sub._guarded().write({"service_gate": "closed"})
    return (sub.state, getattr(sub, "service_gate", None))
P("sub states", [k for k, _ in sub._fields["state"].selection])
r = tryit("put subscription on hold", hold)
if r:
    with env.cr.savepoint():
        hold()
        P("msp entitled while sub on hold", msp.entitled, "lifecycle", msp.lifecycle)
        br = env["fix.branch"].search([("operating_unit_id", "!=", False)], limit=1)
        brand = env["fix.brand"].create({"name": "AUD4Brand", "code": "AUD4B"})
        mdl = env["fix.device.model"].create({"name": "AUD4 Laptop", "brand_id": brand.id})
        dev = env["fix.device"].create({"device_model_id": mdl.id, "owner_id": customer.id, "branch_id": br.id, "serial_number": "SN-AUD4-1"})
        P("device branch", br.name, br.operating_unit_id.name)
        asset = env["fix.monitored.asset"].create({"msp_contract_id": msp.id, "agent_id": "AGT-AUD4", "hostname": "ws-aud4", "device_id": dev.id, "operating_unit_id": ou.id})
        emp = env["hr.employee"].search([], limit=1)
        s = env["fix.remote.session"].create({"msp_contract_id": msp.id, "asset_id": asset.id, "technician_id": emp.id, "operating_unit_id": ou.id})
        P("session created while suspended", s.id)
        P("consent request allowed while suspended: see run 1 (not repeated, avoids SMS)")
        al = env["fix.msp.alert"].create({"msp_contract_id": msp.id, "asset_id": asset.id, "message": "disk full"})
        r2 = tryit("ticket an alert while suspended", lambda: (al.action_to_ticket(), al.order_id.name, al.order_id.contract_id.code, al.order_id.service_type))
        # ticket -> order chargeability (D10)
        if al.order_id:
            o = al.order_id
            P("order", o.name, "branch", o.branch_id.name, "OU", getattr(o, "operating_unit_id", False) and o.operating_unit_id.name, "customer", o.customer_id.name)
        s2 = env["fix.remote.session"].create({"msp_contract_id": msp.id, "asset_id": asset.id, "technician_id": emp.id, "operating_unit_id": ou.id})
        tryit("start without consent", lambda: s2.action_start())
        tryit("end without start", lambda: s2.action_end(recording_url="x"))
        # consent through code (local env returns dev_code?)

env.cr.rollback()
P("rolled back")
