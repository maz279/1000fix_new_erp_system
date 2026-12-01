# AUD4 probe 6: M05 monthly report -> two client e-mails? remote-hours overage invoice; uplift proration. Rollback.
from datetime import timedelta, datetime, date
from odoo import fields
from odoo.exceptions import UserError

def P(*a):
    print("P6|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
        P(label, "OK ->", str(r)[:400])
        return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:300].replace("\n", " "))

ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
today = fields.Date.context_today(env["res.partner"])
customer = env["res.partner"].create({"name": "AUD4 MSP Client6", "is_company": True, "phone": "01711000555", "email": "client6@example.invalid"})
c = env["fix.contract"].create({"name": "AUD4 managed6", "customer_id": customer.id, "family": "managed", "state": "active",
    "operating_unit_id": ou.id, "date_start": date(2026, 8, 1), "date_end": date(2027, 7, 31), "annual_value": 120000.0})
msp = env["fix.msp.contract"].create({"name": "AUD4 MSP6", "contract_id": c.id, "operating_unit_id": ou.id,
    "device_count": 4, "per_device_monthly": 2500.0, "sla_target_pct": 95.0, "remote_hours_monthly": 1.0, "overage_hourly_rate": 1000.0})
Sub = env["fix.subscription"].sudo()
Sub.consume_contract_activated({"aggregate_id": c.id})
sub = Sub.search([("contract_id", "=", c.id)])
asset = env["fix.monitored.asset"].create({"msp_contract_id": msp.id, "agent_id": "AGT-AUD4-6", "hostname": "ws-aud4-6", "operating_unit_id": ou.id})
emp = env["hr.employee"].search([], limit=1)
s = env["fix.remote.session"].create({"msp_contract_id": msp.id, "asset_id": asset.id, "technician_id": emp.id, "operating_unit_id": ou.id})
s._guarded().write({"started": True, "consent_captured": True, "consent_token_ref": "x",
                    "started_at": datetime(2026, 10, 15, 4, 0), "ended_at": datetime(2026, 10, 15, 7, 30), "duration_minutes": 210.0})
env.flush_all()
r = tryit("generate 2026-10 report", lambda: msp.action_generate_monthly_report(period="2026-10"))
rep = env["fix.msp.service.report"].search([("msp_contract_id", "=", msp.id)])
P("report", [(x.period_label, x.sla_attainment, getattr(x, "remote_hours_used", None), x.overage_hours, x.overage_amount) for x in rep])
msp.action_generate_monthly_report(period="2026-10") if not rep else None
rep = env["fix.msp.service.report"].search([("msp_contract_id", "=", msp.id)])
evs = env["fix.event.outbox"].sudo().search([("aggregate", "in", ("fix.msp.service.report", "fix.msp.contract")), ("aggregate_id", "in", rep.ids + msp.ids)])
P("events", [(e.event_type, e.status) for e in evs])
Notif = env["fix.notif.delivery"].sudo()
before = Notif.search_count([("partner_id", "=", customer.id)])
for e in evs:
    d = e._relay_event_dict()
    if e.event_type == "msp.service_report_published":
        tryit("M05 consumer", lambda: env["fix.msp.service.report"].sudo().consume_service_report_published(d))
        tryit("M27 consumer", lambda: env["fix.notif.delivery"].sudo().consume_msp_service_report_published(d))
    if e.event_type == "msp.remote_hours_overage":
        out = tryit("overage consumer", lambda: env["fix.finance.handback"].sudo().consume_msp_remote_hours_overage(d))
inv = env["fix.ar.invoice"].sudo().search([("source_model", "=", "fix.msp.service.report"), ("source_id", "in", rep.ids)])
P("overage invoice", [(i.id, i.state, str(i.invoice_date), i.total_payable, [(l.taxable_amount, l.vat_amount) for l in i.line_ids]) for i in inv])
dl = Notif.search([("partner_id", "=", customer.id)])
P("client deliveries for the one report", len(dl) - before, [(x.channel, (x.subject or "")[:50], x.state) for x in dl])

# proration: +2 devices from mid-month
fin = env["res.users"].search([("login", "=", "tanjin.rabby@1000fix.com")])
eff = today.replace(day=15)
tryit("amend device_count 4->6 eff %s" % eff, lambda: msp.with_user(fin).action_amend_terms(term="device_count", value="6", reason="client addendum signed 2026-11 by CFO", effective_date=str(eff)))
ev = env["fix.event.outbox"].sudo().search([("event_type", "=", "msp.commercial_terms_amended"), ("aggregate_id", "=", msp.id)], order="id desc", limit=1)
out = tryit("uplift consumer", lambda: env["fix.subscription.msp.uplift"].sudo().consume_msp_commercial_terms_amended(ev._relay_event_dict()))
pro = env["fix.subscription.proration"].sudo().search([("subscription_id", "=", sub.id)])
for p in pro:
    P("proration", {k: (p[k] if not hasattr(p[k], "_name") else p[k].display_name) for k in p._fields if k in ("state", "effective_date", "from_amount", "to_amount", "old_amount", "new_amount", "prorated_amount", "credit_amount", "charge_amount", "days_remaining", "days_in_cycle", "amount", "net_amount")})
P("sub", sub.recurring_amount, sub.pending_recurring_amount if "pending_recurring_amount" in sub._fields else "-", str(sub.next_invoice_date))
env.cr.rollback()
P("rolled back")
