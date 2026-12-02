# ERP readiness round-3 journeys (2 Dec 2026), D2 (P1 leak, owner decision 2).
#
# The P03 Documents panel ignored the read scope on the surfaces read under
# the caller's own record rules ("rules" / "caller_scoped": every A09
# surface, M17, A07, M06, M16): a plain employee listed and downloaded a
# document attached to ANOTHER employee's record and to another customer's
# device. Through plain JSON-RPC the same documents were readable, because
# ir.attachment follows the access on the record it is attached to and every
# employee reads the employee directory (and, before SVC3-2, every device).
# The panel now takes the record form's decision, and an employee record's
# documents are read by HR and the employee only.
import base64

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_attachments as attachments
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import _user
from odoo.exceptions import AccessError, UserError

PDF = base64.b64encode(b"%PDF-1.4 r3 d2").decode()


def _doc(env, record, name):
    return env["ir.attachment"].create(
        {"name": name, "datas": PDF, "res_model": record._name, "res_id": record.id}
    )


@pytest.fixture
def people(odoo_env):
    env = odoo_env
    plain = _user(env, "D2 plain")
    other = _user(env, "D2 other")
    hr = _user(env, "D2 HR", "hr.group_hr_user")
    mine = env["hr.employee"].create({"name": "R3 D2 me", "user_id": plain.id})
    theirs = env["hr.employee"].create({"name": "R3 D2 colleague", "user_id": other.id})
    return env, plain, hr, mine, theirs


def test_another_employees_documents_are_not_served(people):
    env, plain, hr, mine, theirs = people
    secret = _doc(env, theirs, "nid-scan.pdf")
    own = _doc(env, mine, "my-contract.pdf")
    penv = env(user=plain.id)
    with pytest.raises((UserError, AccessError)):
        attachments.list_attachments(penv, "hr.employee", theirs.id)
    with pytest.raises(AccessError):
        secret.with_user(plain).read(["datas", "name"])
    # the employee's own documents and HR's reading are unchanged
    assert own.with_user(plain).read(["name"])[0]["name"] == "my-contract.pdf"
    assert secret.with_user(hr).read(["name"])[0]["name"] == "nid-scan.pdf"


def test_another_customers_device_documents_are_not_served(odoo_env):
    env = odoo_env
    plain = _user(env, "D2 plain dev")
    desk = _user(env, "D2 desk", "cd_rbac_ext.group_ws_front_desk")
    brand = env["fix.brand"].create({"name": "R3D2Brand", "code": "R3D2B"})
    model = env["fix.device.model"].create({"name": "R3D2 Phone", "brand_id": brand.id})
    customer = env["res.partner"].create({"name": "R3 D2 customer"})
    device = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": customer.id, "serial_number": "R3-D2-SN"}
    )
    proof = _doc(env, device, "purchase-proof.pdf")
    with pytest.raises((UserError, AccessError)):
        attachments.list_attachments(env(user=plain.id), "fix.device", device.id)
    with pytest.raises(AccessError):
        proof.with_user(plain).read(["datas"])
    listed = attachments.list_attachments(env(user=desk.id), "fix.device", device.id)
    assert proof.id in [row["id"] for row in listed["rows"]]
