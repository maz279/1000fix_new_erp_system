# AUD2 probe 3: M03 own-rider COD leg -> receipt -> M01 hand-back -> rider settlement (short) -> GL;
# group holders; damage-claim cap; consignment lifecycle gates. fix_real_a02aud, ROLLED BACK.
import traceback
from odoo import fields
from odoo.addons.cd_service_order.models import fix_otp_util
env = env(user=env.ref("base.user_admin").id, su=True)
P = env["ir.config_parameter"].sudo()
company = env.company
out = []
def log(*a):
    out.append(" ".join(str(x) for x in a))
sent = {}
fix_otp_util.dispatch_otp = lambda phone, code, ttl, language="bn": sent.update({"so": code})
env.registry["fix.consignment"]._pod_send_otp = lambda self, phone, code: sent.update({"pod": code})
def lines(move):
    return "\n".join("   %s %s Dr %.2f Cr %.2f partner=%s" % (l.account_id.code, l.account_id.name, l.debit, l.credit, l.partner_id.name or "") for l in move.line_ids)
def last_move_id():
    return env["account.move"].search([], order="id desc", limit=1).id
def newmoves(i):
    return env["account.move"].search([("id", ">", i)], order="id")
# group holders (implied included)
for xid in ("cd_field_service.group_fix_field_service_manager", "cd_field_service.group_fix_field_service_user",
            "cd_consignment.group_fix_logistics_rider", "cd_consignment.group_fix_logistics_hub",
            "cd_consignment.group_fix_logistics_manager", "cd_consignment.group_fix_damage_claim_approver",
            "cd_front_desk.group_fd_cashier", "cd_front_desk.group_fd_branch_manager", "cd_service_order.group_so_cashier", "account.group_account_manager"):
    g = env.ref(xid, raise_if_not_found=False)
    if g:
        us = g.all_user_ids.filtered(lambda u: u.active and not u.share)
        log("GROUP", xid, len(us), us.mapped("login")[:5])
W = env["fix.certification.waiver"]
for fname in ("_approval_domain",):
    log("waiver approval domain", getattr(W, fname, None))
try:
    mx = env["fix.approval.matrix"].search([("decision_domain", "=", W._approval_domain)])
    log("waiver matrix rows", [(m.name, m.group_id.display_name if "group_id" in m._fields else "") for m in mx])
except Exception as e:
    log("matrix read", e)

gates = env["fix.qms.gate"].sudo().search([("state", "=", "active")])
env.invalidate_all() if False else None
log("probe-only: QMS gates parked in this transaction:", gates.mapped("code"))
for g in gates:
    env.cr.execute("update fix_qms_gate set blocking=false where id=%s", (g.id,))
env.invalidate_all()
branch = env["fix.branch"].search([("name", "=", "Motijheel Service Center")], limit=1)
cust = env["res.partner"].create({"name": "AUD2 COD Customer", "phone": "01711000333"})
brand = env["fix.brand"].search([], limit=1)
model = env["fix.device.model"].search([], limit=1) or env["fix.device.model"].create({"brand_id": brand.id, "name": "AUD2 Laptop", "device_type": "laptop"})
def depot_order(price=1000.0, sn="AUD2-COD-1"):
    dev = env["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": sn})
    o = env["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id,
        "operating_unit_id": branch.operating_unit_id.id, "fault_description": "No power", "order_category": "standard"})
    o.action_intake(); o.action_start_diagnostic()
    est = env["fix.estimate"].create({"order_id": o.id, "line_ids": [(0, 0, {"description": "Board repair labour", "quantity": 1, "unit_price": price, "line_type": "labour"})]})
    if o.state == "diagnostic":
        o.action_request_estimate()
    est.action_send(); est.action_approve()
    if o.state == "approved":
        o.action_start_repair()
    o.action_submit_qc()
    chk = env["fix.qc.checklist"].create({"order_id": o.id, "item_ids": [(0, 0, {"name": x, "passed": True}) for x in ("Power on", "Charging")]})
    if hasattr(chk, "action_complete"):
        chk.action_complete()
    try:
        with env.cr.savepoint():
            o.action_ready()
    except Exception as e:
        log('ready via QMS gate refused; probe forces Ready (M03 is under test):', str(e)[:80])
        o._guarded().write({'state': 'ready'})
    return o
rider_user = env.ref("cd_consignment.group_fix_logistics_rider").all_user_ids.filtered(lambda u: u.active and not u.share)[:1]
rider = env["hr.employee"].search([("user_id", "=", rider_user.id)], limit=1)
log("rider", rider.name, rider_user.login, "OUs", rider_user.assigned_operating_unit_ids.mapped("name"))
rider_user.write({"assigned_operating_unit_ids": [(4, branch.operating_unit_id.id)]})
env.invalidate_all()
log("probe-only: rider given the Motijheel OU to continue")
try:
  with env.cr.savepoint():
      o = depot_order()
      log("order", o.name, o.state, "due", o._fix_amount_due(), "settlement", o.payment_settlement_state)
      leg = env["fix.consignment"].create({"consignment_type": "delivery", "service_order_id": o.id, "declared_value_bdt": 1000.0,
          "scheduled_date": fields.Datetime.now(), "rider_id": rider.id, "company_id": company.id, "actual_weight_kg": 1.0})
      log("leg", leg.name, leg.state, "cod", leg.cod_amount, "OU", leg.operating_unit_id.name)
      leg.action_confirm()
      L = leg.with_user(rider_user)
      L.action_start_transit(); L.action_out_for_delivery(); L.action_generate_otp()
      m0 = last_move_id()
      L.action_verify_pod(otp=sent["pod"])
      leg.invalidate_recordset(); o.invalidate_recordset()
      log("after POD: leg", leg.state, "cod_collected_at", bool(leg.cod_collected_at), "order settle", o.payment_settlement_state, o.settlement_source, "verified", o.settlement_verified)
      for mv in newmoves(m0):
          log(" move", mv.name, mv.ref, "\n" + lines(mv))
      # relay hand-back
      r = env["fix.service.order"].consume_consignment_delivered({"aggregate_id": leg.id, "payload": {"consignment": leg.name, "service_order_id": o.id}})
      o.invalidate_recordset()
      inv = env["fix.ar.invoice"].search([("source_model", "=", o._name), ("source_id", "=", o.id)])
      log("hand-back", r, "order", o.state, "invoice", inv.mapped("name"), inv.mapped("state"), inv.mapped("amount_residual") if inv and "amount_residual" in inv._fields else "")
      for mv in newmoves(m0):
          pass
      # rider settlement: rider hands in 1,050 of 1,150
      cash_journal = env["account.journal"].search([("type", "=", "cash"), ("company_id", "=", company.id)], limit=1)
      log("cash journal", cash_journal.name, cash_journal.default_account_id.code)
      st = env["fix.cod.settlement"].create({"rider_id": rider.id, "company_id": company.id, "operating_unit_id": branch.operating_unit_id.id,
          "branch_id": branch.id, "remittance_method": "cash", "remittance_journal_id": cash_journal.id, "remitted_amount": leg.cod_amount - 100})
      st.action_load_orders()
      log("settlement", st.name, "legs", st.consignment_ids.mapped("name"), "expected", st.expected_amount, "variance", st.variance)
      shift = env["fix.cash.shift"]._fd_open_shift_for(branch, company)
      log("branch open shift before settle", shift.id, getattr(shift, "expected_cash", None) if shift else None)
      st.action_submit()
      try:
          st.action_approve_shortage(note="probe")
      except Exception as e:
          log("approve shortage", e)
      m1 = last_move_id()
      st.action_settle()
      for mv in newmoves(m1):
          log(" settle move", mv.name, mv.ref, "\n" + lines(mv))
      o.invalidate_recordset()
      log("order verified after settle", o.settlement_verified, "state", o.state, "recovery_state", st.recovery_state)
      log("drawer movements referencing COD", env["fix.cash.movement"].search_count([("reference", "ilike", leg.name)]))
except Exception:
    log("COD FAILED", traceback.format_exc()[-2500:])

# damage claim cap: declared 1,000 consignment; claim 50,000; approvable above insured value?
try:
  with env.cr.savepoint():
      o2 = depot_order(sn="AUD2-COD-2")
      leg2 = env["fix.consignment"].create({"consignment_type": "delivery", "service_order_id": o2.id, "declared_value_bdt": 1000.0,
          "scheduled_date": fields.Datetime.now(), "company_id": company.id})
      c = env["fix.damage.claim"].create({"consignment_id": leg2.id, "claimant": "customer", "damage_kind": "physical",
          "description": "screen cracked", "claimed_amount": 50000.0, "liability": "branch"})
      log("claim", c.name, "consignment state", leg2.state, "ceiling", c._claim_ceiling(), "tier required", c.dofa_tier_required, "dofa_tier", c.dofa_tier)
      c2 = env["fix.damage.claim"].create({"consignment_id": leg2.id, "claimant": "customer", "damage_kind": "physical",
          "description": "second claim on a draft leg never moved", "claimed_amount": 900.0, "liability": "branch"})
      log("claim on a DRAFT (never dispatched) consignment accepted:", c2.name, "tier", c2.dofa_tier_required)
except Exception:
    log("CLAIM FAILED", traceback.format_exc()[-1500:])
print("\n".join(out))
env.cr.rollback()
print("ROLLED BACK")
