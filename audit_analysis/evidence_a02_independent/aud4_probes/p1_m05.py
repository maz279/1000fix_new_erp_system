# AUD4 probe 1: M05 billing, subscription, SLA credit. Ends with rollback.
import json, traceback
from datetime import timedelta, date
from odoo import fields
from odoo.exceptions import UserError, AccessError, ValidationError

def P(*a):
    print("P1|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
            P(label, "OK ->", r)
            return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:300].replace("\n", " "))

# A. effective holders
for x in ["cd_msp_contract.group_msp_engineer", "cd_msp_contract.group_msp_cab_member",
          "cd_msp_contract.group_msp_change_manager", "cd_msp_contract.group_msp_credit_approver",
          "cd_data_case.group_data_recovery_operator", "cd_data_case.group_wipe_verifier",
          "cd_data_case.group_z4_custodian", "cd_data_case.group_data_lab_manager"]:
    g = env.ref(x)
    users = env["res.users"].search([("share", "=", False), ("active", "=", True)]).filtered(lambda u: u.has_group(x))
    P("holders", x, len(users), ",".join(users.mapped("login"))[:200])

P("company", env.company.name, env.company.id)
ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
P("ou", ou.name)
customer = env["res.partner"].create({"name": "AUD4 MSP Client", "is_company": True, "phone": "01711000222"})
today = fields.Date.context_today(env["res.partner"])

def contract(family, **vals):
    return env["fix.contract"].create(dict({
        "name": "AUD4 %s" % family, "customer_id": customer.id, "family": family, "state": "active",
        "operating_unit_id": ou.id, "date_start": today - timedelta(days=65),
        "date_end": today + timedelta(days=300), "annual_value": 240000.0}, **vals))

fam_sel = [k for k, _ in env["fix.contract"]._fields["family"].selection]
P("contract families", fam_sel)
c_managed = contract("managed")
P("managed billing_engine", c_managed.billing_engine)
msp = env["fix.msp.contract"].create({"name": "AUD4 MSP", "contract_id": c_managed.id, "operating_unit_id": ou.id,
                                     "device_count": 4, "per_device_monthly": 2500.0, "sla_target_pct": 95.0})
P("msp monthly_value", msp.monthly_value, "lifecycle", msp.lifecycle)

# B. MSP on a walker-billed contract (non-managed family)
other = [f for f in fam_sel if f != "managed"][0]
c_walker = contract(other)
P("other family", other, "billing_engine", c_walker.billing_engine)
msp2 = tryit("MSP on a %s (walker) contract" % other, lambda: env["fix.msp.contract"].create({
    "name": "AUD4 MSP walker", "contract_id": c_walker.id, "operating_unit_id": ou.id,
    "device_count": 4, "per_device_monthly": 2500.0, "sla_target_pct": 95.0}).id)

# C. auto-subscription on activation of the managed contract
Sub = env["fix.subscription"]
r = tryit("consume_contract_activated(managed)", lambda: Sub.sudo().consume_contract_activated({"aggregate_id": c_managed.id}))
subs = Sub.search([("contract_id", "=", c_managed.id)])
P("auto subscription", [(s.name, s.recurring_amount, s.billing_cycle, s.state) for s in subs], "msp fee", msp.per_device_monthly * msp.device_count)

# go-live with the mismatched subscription
onb = tryit("onboarding create", lambda: env["fix.msp.onboarding"].create({"msp_contract_id": msp.id}).id)
P("msp lifecycle after onboarding create (savepoint rolled)", msp.lifecycle)
def golive():
    o = env["fix.msp.onboarding"].create({"msp_contract_id": msp.id})
    for st in o.step_ids if "step_ids" in o._fields else []:
        st._guarded().write({"state": "done"}) if "state" in st._fields else None
    o.action_go_live()
    return (o.state, msp.lifecycle)
tryit("go-live with a 20000 subscription against a 10000 MSP fee", golive)

# D. walker on the walker contract that has an MSP + an M39 subscription
if msp2:
    s2 = tryit("subscription on walker contract", lambda: Sub.sudo().create({"name": "AUD4 sub walker", "operating_unit_id": ou.id, "customer_id": customer.id,
                            "contract_id": c_walker.id, "billing_cycle": "monthly", "recurring_amount": 10000.0,
                            "plan": Sub._fields["plan"].selection[0][0] if isinstance(Sub._fields["plan"].selection, list) else "standard"}).id)
    W = env["fix.contract.billing.period"].sudo()
    n = tryit("walker _bill_contract(walker contract with MSP+sub)", lambda: W._bill_contract(c_walker, today))
    inv = W.search([("contract_id", "=", c_walker.id)]).mapped("invoice_id")
    P("walker invoices", [(i.id, i.state, i.total_payable) for i in inv])
    P("msp2 lifecycle", env["fix.msp.contract"].browse(msp2).lifecycle, "subs on walker contract", Sub.search_count([("contract_id","=",c_walker.id)]))

# E. reconciliation report
from odoo.addons.cd_p03_portal.controllers.a02 import m05 as m05c
rep = m05c._msp_billing_reconciliation_report(env)
for row in rep["rows"]:
    if row["contract"].startswith("AUD4"):
        P("recon", row)

# F. SLA credit compute -> approve via M63 -> apply -> consumer
last = (today.replace(day=1) - timedelta(days=1))
label = last.strftime("%Y-%m")
report = env["fix.msp.service.report"]._guarded().create({"msp_contract_id": msp.id, "period_label": label, "sla_attainment": 0.80})
P("report", report.id, report.period_label, report.sla_attainment)
res = tryit("action_compute_sla_credits", lambda: msp.action_compute_sla_credits())
credit = env["fix.msp.sla.credit"].search([("msp_contract_id", "=", msp.id)])
P("credit", [(c.period_label, c.state, c.attainment_pct, c.target_pct, c.credit_base_value, c.value_basis, c.computed_amount, c.credit_amount) for c in credit])
approvers = env["res.users"].search([("share", "=", False)]).filtered(lambda u: u.has_group("cd_msp_contract.group_msp_credit_approver"))
P("approvers", approvers.mapped("login"))
env.cr.rollback()
P("rolled back")
