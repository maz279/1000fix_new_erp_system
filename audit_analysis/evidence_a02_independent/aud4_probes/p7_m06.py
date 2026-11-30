# AUD4 probe 7: M06 quote/customer guards after acceptance, NDNF set by operator. Rollback.
from odoo.addons.cd_data_case.tests.m06_verified_mobile import verified_mobile_before

def P(*a):
    print("P7|", *a, flush=True)

def tryit(label, fn):
    try:
        with env.cr.savepoint():
            r = fn()
        P(label, "OK ->", str(r)[:300])
        return r
    except Exception as e:
        P(label, "REFUSED ->", type(e).__name__, str(e)[:250].replace("\n", " "))

CASE, QUOTE = "fix.data.recovery.case", "fix.data.quote"
Users = env["res.users"].with_context(no_reset_password=True)
ref = env.ref
def user(key, *groups):
    return Users.create({"name": "AUD4b %s" % key, "login": "aud4b.%s@a02.test" % key,
                         "group_ids": [(6, 0, [ref("base.group_user").id] + [ref(g).id for g in groups])]})
tech = user("tech", "cd_data_case.group_data_recovery_operator")
custodian = user("cust", "cd_data_case.group_z4_custodian")
customer = env["res.partner"].create({"name": "AUD4b Customer", "is_company": True, "phone": "01711000888"})
other = env["res.partner"].create({"name": "AUD4b Other", "is_company": True, "phone": "01711000999"})
verified_mobile_before(customer)
case = env[CASE].with_user(tech).create({"customer_id": customer.id, "media_type": "hdd", "media_serial_number": "WD-AUD4b"})
for p in (tech, custodian):
    env["fix.data.confidentiality.undertaking"].with_user(p).create({"case_id": case.id, "undertaking_type": "staff", "user_id": p.id, "acknowledged": True})
case.action_assign_staff(technician=tech, custodian=custodian)
env["fix.data.media.unit"].sudo().create({"case_id": case.id, "seal_number": "SEAL-AUD4b"})
case.with_user(custodian).action_take_custody(tech.login)
case.with_user(tech).action_confirm_custody()
case.action_route_to_z4()
env["fix.data.evaluation"].with_user(tech).create({"case_id": case.id, "verdict": "recoverable"}).action_complete()
q = env[QUOTE].with_user(tech).create({"case_id": case.id, "amount": 15000, "donor_fee_bdt": 2000})
P("default NDNF", q.no_data_no_fee_applies)
tryit("operator turns NDNF off on a draft quote (no approval)", lambda: q.with_user(tech).write({"no_data_no_fee_applies": False}) and q.no_data_no_fee_applies)
q.action_send()
tryit("operator changes amount on a SENT quote", lambda: q.with_user(tech).write({"amount": 9000}) and q.amount)
tryit("operator changes NDNF on a SENT quote", lambda: q.with_user(tech).write({"no_data_no_fee_applies": False}) and q.no_data_no_fee_applies)
q.action_accept(acceptance_reference="OTP-000999")
tryit("operator changes donor fee on ACCEPTED quote", lambda: q.with_user(tech).write({"donor_fee_bdt": 0}) and q.donor_fee_bdt)
tryit("operator re-points case customer after acceptance", lambda: case.with_user(tech).write({"customer_id": other.id}) and case.customer_id.name)
tryit("operator sets case OU", lambda: case.with_user(tech).write({"operating_unit_id": env["operating.unit"].search([], limit=1, offset=3).id}) and case.operating_unit_id.name)
tryit("second accepted quote by operator", lambda: env[QUOTE].with_user(tech).create({"case_id": case.id, "amount": 1}).id)
env.cr.rollback()
P("rolled back")
