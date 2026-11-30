# AUD4 probe 3: M06 case -> quote -> recovered (partial) -> M20 invoice -> issue -> GL; handover gate; wipe cert. Rollback.
from unittest import mock
from odoo import fields
from odoo.exceptions import UserError, AccessError, ValidationError
from odoo.addons.cd_data_case.tests.m06_verified_mobile import verified_mobile_before

def P(*a):
    print("P3|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
        P(label, "OK ->", r)
        return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:300].replace("\n", " "))

CASE, QUOTE = "fix.data.recovery.case", "fix.data.quote"
Users = env["res.users"].with_context(no_reset_password=True)
ref = env.ref
def user(key, *groups):
    return Users.create({"name": "AUD4 M06 %s" % key, "login": "aud4.m06.%s@a02.test" % key,
                         "group_ids": [(6, 0, [ref("base.group_user").id] + [ref(g).id for g in groups])]})
op = "cd_data_case.group_data_recovery_operator"
tech, tech2 = user("tech", op), user("tech2", op)
custodian = user("cust", "cd_data_case.group_z4_custodian")
manager2 = user("mgr2", "cd_data_case.group_data_lab_manager")
verifier = user("ver", "cd_data_case.group_wipe_verifier")
customer = env["res.partner"].create({"name": "AUD4 M06 Customer", "is_company": True, "phone": "01711000666"})
contact = env["res.partner"].create({"name": "AUD4 courier", "parent_id": customer.id, "phone": "01711000777"})
verified_mobile_before(contact); verified_mobile_before(customer)
digest = "%064x" % 0xA0D4

case = env[CASE].with_user(tech).create({"customer_id": customer.id, "media_type": "hdd", "media_serial_number": "WD-AUD4-1"})
P("case", case.name, case.state, "company", case.company_id.name, "OU", case.operating_unit_id.name)
for person in (tech, custodian):
    env["fix.data.confidentiality.undertaking"].with_user(person).create({"case_id": case.id, "undertaking_type": "staff", "user_id": person.id, "acknowledged": True})
case.action_assign_staff(technician=tech, custodian=custodian)
env["fix.data.media.unit"].sudo().create({"case_id": case.id, "seal_number": "SEAL-AUD4-1"})
case.with_user(custodian).action_take_custody(tech.login)
case.with_user(tech).action_confirm_custody()
case.action_route_to_z4()
env["fix.data.evaluation"].with_user(tech).create({"case_id": case.id, "verdict": "recoverable"}).action_complete()
q = env[QUOTE].with_user(tech).create({"case_id": case.id, "amount": 15000, "donor_fee_bdt": 2000})
P("quote", q.name, q.amount, q.donor_fee_bdt, "NDNF", q.no_data_no_fee_applies, "fields with fee/eval/destruct:",
  [f for f in env[QUOTE]._fields if "fee" in f or "eval" in f or "destruct" in f])
tryit("operator accepts quote with any typed reference", lambda: q.with_user(tech).action_accept(acceptance_reference="typed-by-staff") and q.state)
q.action_send()
q.action_accept(acceptance_reference="OTP-000123")
case.action_start_recovery()
env["fix.data.recovery.attempt"].with_user(tech).create({"case_id": case.id, "method": "software_scan"}).action_finish(outcome="partial")
case.action_record_image(source_hash=digest, image_hash=digest)
case.with_user(custodian).action_verify_image(recomputed_hash=digest)
case.action_recovered()
P("case after partial attempt", case.state, "billable", case._data_billable()[1:])

ev = env["fix.event.outbox"].sudo().search([("event_type", "=", "data_case.recovered"), ("aggregate_id", "=", case.id)], order="id desc", limit=1)
P("event", ev.id, ev.status)
out = env["fix.data.case.billing"].sudo().consume_data_case_recovered(ev._relay_event_dict())
inv = env["fix.ar.invoice"].sudo().browse(out["id"])
P("invoice", inv.id, inv.state, "lines", [(l.description[:40], l.taxable_amount, l.vat_amount, l.line_total) for l in inv.line_ids],
  "total", inv.total_payable, "OU", inv.operating_unit_id.name, "branch", inv.branch_id.name if "branch_id" in inv._fields else "-")

fin = env["res.users"].search([("login", "=", "tanjin.rabby@1000fix.com")])
r = tryit("finance issues the invoice", lambda: (inv.with_user(fin).action_issue(), inv.state, inv.name))
mv = inv.posted_move_id
P("issued", inv.name, inv.state, "move", mv.name, mv.state, "mushak", getattr(inv, "mushak_number", "-"))
for l in mv.line_ids:
    P("  GL", l.account_id.code, l.account_id.name[:30], "Dr", l.debit, "Cr", l.credit, "partner", l.partner_id.name,
      "OU", l.operating_unit_id.name if "operating_unit_id" in l._fields else "-")
# handover gate unpaid
target = "TGT-AUD4-1"
case.write({"handover_recipient_id": contact.id, "encrypted_target_serial": target})
case.action_confirm_target_serial(target)
env["ir.attachment"].with_user(tech).create({"name": "receipt-signed.pdf", "raw": b"%PDF signed", "res_model": CASE, "res_id": case.id})
sent = {}
def _send(self, recipient, phone, code):
    sent.update(code=code); return {"destination": "017*****777"}
with mock.patch.object(type(case), "_handover_send_code", _send):
    case.action_request_handover_otp()
tryit("handover with unpaid invoice", lambda: case.action_handover(verification=sent["code"]))
P("D18: no target-data confirmation field on the case:", [f for f in env[CASE]._fields if "confirm" in f])

# wipe certificate with evidence upload; can the evidence change after verification?
log = env["ir.attachment"].with_user(tech).create({"name": "wipe.log", "raw": b"evidence AUD4"})
cert = env["fix.data.wipe.certificate"].with_user(tech).create({"method": "nist_800_88", "sector_count": 1000,
    "serial_number": "WD-AUD4-1", "wipe_log_attachment_id": log.id})
tryit("tech (recorder) verifies own cert", lambda: cert.with_user(tech).action_verify())
cert.with_user(verifier).action_verify()
P("cert", cert.name, cert.sanitization_status, (cert.verification_hash or "")[:16])
tryit("tech rewrites the wipe log raw after verification", lambda: log.with_user(tech).write({"raw": b"forged"}))
tryit("tech swaps log attachment on verified cert", lambda: cert.with_user(tech).write({"wipe_log_attachment_id": env["ir.attachment"].with_user(tech).create({"name": "w2", "raw": b"x"}).id}))
tryit("tech unlinks wipe log", lambda: log.with_user(tech).unlink())
tryit("plain internal user reads the case", lambda: env[CASE].with_user(env["res.users"].search([("login", "=", "golam.mohiuddin@1000fix.com")])).search_count([("id", "=", case.id)]))
tryit("plain user reads wipe cert", lambda: env["fix.data.wipe.certificate"].with_user(env["res.users"].search([("login", "=", "golam.mohiuddin@1000fix.com")])).search_count([]))

env.cr.rollback()
P("rolled back")
