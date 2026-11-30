import base64
from odoo import fields, api
R = []
def log(*a): R.append(" ".join(str(x) for x in a))
SU = env(su=True); U = SU["res.users"]
def user(l): return U.search([("login", "=", l)], limit=1)
def as_(l): return api.Environment(env.cr, user(l).id, {"tz": "Asia/Dhaka"})
def tryit(label, fn):
    try:
        with env.cr.savepoint():
            out = fn()
        log("OK  ", label, "->", out); return out
    except Exception as e:
        log("GATE", label, "->", type(e).__name__, str(e)[:300].replace("\n", " "))
for t in SU["fix.qms.checklist"].search([]):
    log("TEMPLATE", t.id, t.name, t.state, "items", len(t.item_ids), "cat", t.applies_device_category, "brand", t.applies_brand, "lvl", t.applies_repair_level, "mode", t.applies_delivery_mode, "branches", len(t.applies_branch_ids))
log("gate order", SU["fix.qms.gate"].search([]).mapped("code"))
branch = SU["fix.branch"].browse(106)
AGENT = "shariful.islam@1000fix.com"; TECH = "fahad.ratul@1000fix.com"; QC = "adnan.mahmood@1000fix.com"; CASHIER = "jahidul.alam@1000fix.com"
cust = SU["res.partner"].create({"name": "AUD1 QG Customer", "phone": "01711777444"})
brand = SU["fix.brand"].search([], limit=1)
model = SU["fix.device.model"].create({"brand_id": brand.id, "name": "AUD1 Phone", "device_type": "smartphone"})
def mk(serial):
    dev = SU["fix.device"].create({"device_model_id": model.id, "owner_id": cust.id, "serial_number": serial})
    o = SU["fix.service.order"].create({"device_id": dev.id, "customer_id": cust.id, "branch_id": branch.id, "fault_description": "Screen", "service_type": "walk_in"})
    o.action_intake(); o.action_start_diagnostic()
    est = SU["fix.estimate"].with_user(user(TECH)).create({"order_id": o.id, "line_ids": [(0, 0, {"description": "Labour", "quantity": 1, "unit_price": 1000.0, "line_type": "labour"})]})
    o.action_request_estimate(); est.action_send(); est.with_user(user(AGENT)).action_approve()
    o.with_user(user(TECH)).action_start_repair(); o.with_user(user(TECH)).action_submit_qc()
    return o
o = mk("AUD1-QG-1")
log("order", o.name, o.state, "qc_round", o.qc_round)
# Path A: the P03 form path (stages ticked) by a real QC inspector
def p03_path():
    e = as_(QC)
    ch = e["fix.qc.checklist"].create({"order_id": o.id, "visual_inspection_passed": True, "functional_test_passed": True, "safety_electrical_passed": True, "cleaning_sanitization_passed": True})
    ch.action_complete()
    r = (ch.template_id.name, len(ch.item_ids), ch.state)
    e["fix.service.order"].browse(o.id).action_ready()
    return r, SU["fix.service.order"].browse(o.id).state
tryit("P03 path: stage checklist passed by QC inspector -> Ready", p03_path)
# Path B: empty checklist (template resolution)
def empty_path():
    e = as_(QC)
    ch = e["fix.qc.checklist"].create({"order_id": o.id})
    return ch.template_id.name, len(ch.item_ids)
tryit("ORM: empty checklist resolves template", empty_path)
# Path C: explicit QG-02 template + items through ORM (not offered by P03 writable)
qg2 = SU["fix.qms.gate"].search([("code", "=", "QG-02")]).mandatory_checklist_id
def explicit():
    e = as_(QC)
    ch = e["fix.qc.checklist"].create({"order_id": o.id, "template_id": qg2.id, "item_ids": [(0, 0, {"name": "Final check", "passed": True})]})
    ch.action_complete()
    e["fix.service.order"].browse(o.id).action_ready()
    return ch.template_id.name, SU["fix.service.order"].browse(o.id).state
tryit("ORM: explicit QG-02 template_id + items -> Ready", explicit)
# Path D: superuser
def supath():
    ch = SU["fix.qc.checklist"].create({"order_id": o.id, "visual_inspection_passed": True})
    ch.action_complete(); o.action_ready(); return o.state
tryit("SUPERUSER stage checklist -> Ready", supath)
# cashier role completeness
c = as_(CASHIER)
tryit("cashier reads branch", lambda: c["fix.branch"].browse(106).name)
tryit("cashier creates shift", lambda: c["fix.cash.shift"].create({"branch_id": 106, "company_id": branch.company_id.id, "operating_unit_id": branch.operating_unit_id.id, "operator_id": user(CASHIER).employee_id.id, "opening_float": 0}).id)
# OU fence on order: does a user with only Main OU see/write the Shewrapara order?
tryit("TECH (Main OU + CTG) writes Shewrapara order fault text", lambda: as_(TECH)["fix.service.order"].browse(o.id).write({"fault_description": "edited"}) )
log("orders on DB with OU set (code path): order.operating_unit_id =", o.operating_unit_id.name, "branch OU", branch.operating_unit_id.name)
print("\n".join(R)); env.cr.rollback(); print("ROLLED BACK")
