# AUD4 probe 5: security as a plain internal user (golam.mohiuddin, no M05/M06 role) + period/Dhaka checks. Rollback.
from datetime import timedelta, datetime
from odoo import fields
from odoo.addons.cd_p03_portal.controllers import report_delivery as rd

def P(*a):
    print("P5|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
        P(label, "OK ->", str(r)[:300])
        return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:200].replace("\n", " "))

plain = env["res.users"].search([("login", "=", "golam.mohiuddin@1000fix.com")])
P("plain", plain.login, [g.full_name for g in plain.group_ids][:6], "ou count", len(plain.operating_unit_ids) if "operating_unit_ids" in plain._fields else "-")
penv = env(user=plain.id, su=False)
ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
today = fields.Date.context_today(env["res.partner"])
customer = env["res.partner"].create({"name": "AUD4 Secret Client", "is_company": True, "phone": "01711000444"})
c = env["fix.contract"].create({"name": "AUD4 managed3", "customer_id": customer.id, "family": "managed", "state": "active",
    "operating_unit_id": ou.id, "date_start": today - timedelta(days=65), "date_end": today + timedelta(days=300), "annual_value": 120000.0})
msp = env["fix.msp.contract"].create({"name": "AUD4 MSP3", "contract_id": c.id, "operating_unit_id": ou.id,
    "device_count": 4, "per_device_monthly": 2500.0, "sla_target_pct": 95.0})
asset = env["fix.monitored.asset"].create({"msp_contract_id": msp.id, "agent_id": "AGT-AUD4-3", "hostname": "ws-aud4-3", "operating_unit_id": ou.id})
emp = env["hr.employee"].search([], limit=1)
s = env["fix.remote.session"].create({"msp_contract_id": msp.id, "asset_id": asset.id, "technician_id": emp.id, "operating_unit_id": ou.id})
s._guarded().write({"started": True, "recording_url": "https://mesh.example/rec/SECRET-TOKEN-123", "consent_captured": True, "consent_token_ref": "x"})
env.flush_all()
tryit("plain reads msp contract fees", lambda: penv["fix.msp.contract"].search([("id", "=", msp.id)]).read(["name", "per_device_monthly", "device_count", "monthly_value"]))
tryit("plain reads session recording_url (BRU-RMS-12 says shown only via logged action)", lambda: penv["fix.remote.session"].browse(s.id).read(["recording_url", "recording_access_count"]))
tryit("plain runs M05 billing reconciliation pack", lambda: [r for r in rd.run_pack(penv, "M05", "msp_billing_reconciliation", {})["rows"] if r["contract"] == "AUD4 MSP3"])
tryit("plain creates a wipe request", lambda: penv["fix.data.wipe.request"].create({"source": "customer", "serial_number": "X-AUD4", "confidentiality_level": "high", "disposition": "recycling", "customer_id": customer.id}).id)
tryit("plain creates a backup plan", lambda: penv["fix.data.backup.plan"].create({"name": "AUD4 plan", "customer_id": customer.id}).id)
tryit("plain reads all wipe certificates", lambda: penv["fix.data.wipe.certificate"].search_count([]))
tryit("plain reads wipe cert fields", lambda: penv["fix.data.wipe.certificate"].search([], limit=1).read(["name", "serial_number", "customer_id", "case_id", "wipe_log_attachment_id"]))
# portal user
portal = env["res.users"].search([("share", "=", True), ("active", "=", True)], limit=1)
P("portal user", portal.login)
if portal:
    venv = env(user=portal.id, su=False)
    for m in ("fix.msp.contract", "fix.remote.session", "fix.data.recovery.case", "fix.data.quote", "fix.msp.sla.credit"):
        tryit("portal reads %s" % m, lambda m=m: venv[m].search_count([]))

# Dhaka boundary: M01 channel intake. An order created 2026-11-29 20:30 UTC = 30 Nov 02:30 Dhaka
from odoo.addons.cd_p03_portal.controllers.a02 import m01 as m01c, m05 as m05c
br = env["fix.branch"].search([("operating_unit_id", "!=", False)], limit=1)
brand = env["fix.brand"].create({"name": "AUD4B5", "code": "AUD4B5"})
mdl = env["fix.device.model"].create({"name": "AUD4 L5", "brand_id": brand.id})
dev = env["fix.device"].create({"device_model_id": mdl.id, "owner_id": customer.id, "branch_id": br.id, "serial_number": "SN-AUD4-5"})
o = env["fix.service.order"].create({"device_id": dev.id, "customer_id": customer.id, "branch_id": br.id, "fault_description": "aud4 dhaka boundary"})
env.flush_all()
env.cr.execute("update fix_service_order set create_date=%s where id=%s", (datetime(2026, 11, 29, 20, 30), o.id))
env.invalidate_all()
def total(out):
    return sum(v for r in out["rows"] for k, v in r.items() if isinstance(v, (int, float)) and k not in ("day",))
for d in ("2026-11-29", "2026-11-30"):
    out = m01c.channel_intake_report(env(user=env.ref("base.user_admin").id, su=False), date_from=d, date_to=d)
    P("M01 channel_intake", d, "rows", out["rows"])
# M05 KPI oncall escalations & SLA by client ignore period: prove sla_by_client
r1 = env["fix.msp.service.report"]._guarded().create({"msp_contract_id": msp.id, "period_label": "2026-09", "sla_attainment": 0.50})
r2 = env["fix.msp.service.report"]._guarded().create({"msp_contract_id": msp.id, "period_label": "2026-10", "sla_attainment": 1.0})
for per in ({}, {"date_from": "2026-10-01", "date_to": "2026-10-31"}):
    out = m05c._sla_by_client_report(env, **per)
    P("M05 sla_by_client", per, [r for r in out["rows"] if r["contract"] == "AUD4 MSP3"])
env.cr.rollback()
P("rolled back")
