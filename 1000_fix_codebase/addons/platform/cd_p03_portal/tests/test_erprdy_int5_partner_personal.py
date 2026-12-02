# ERP readiness int5, leftover E - owner decision "Hide personal fields"
# (2 Dec 2026). Every employee reads a partner's name, company and the other
# non-personal fields; phone / e-mail / street / city / zip (and what derives
# from them) are read only by the customer-facing and finance roles. A field
# guard on res.partner (cd_party_master/models/fix_partner_personal.py), the
# way the acl wave guarded the trade-in seller NID.
#
# Proved here, as real users through the ORM and the P03 engine:
#   1. a plain employee gets the name but an AccessError / no value for the
#      personal fields (ORM read, attribute access, search, the workspace list);
#   2. a front-desk clerk, a contact-centre agent and a billing user read them;
#   3. core flows keep working: the invoice document renders, a message posted
#      to the customer reaches them, a portal customer reads and edits their
#      own profile, the partner picker still finds a partner by name.
import itertools
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
PERSONAL = ("phone", "email", "street", "city", "zip")


class FakeRequest:
    def __init__(self, env):
        self.env = env


def _user(env, label, *xmlids, portal_partner=None):
    n = next(_SEQ)
    base = "base.group_portal" if portal_partner else "base.group_user"
    groups = [env.ref(base).id] + [env.ref(x).id for x in xmlids]
    vals = {
        "name": "INT5E %s %d" % (label, n),
        "login": "int5e.%s.%d@partner.test" % (label.lower().replace(" ", "."), n),
        "group_ids": [(6, 0, groups)],
    }
    if portal_partner:
        vals["partner_id"] = portal_partner.id
    return env["res.users"].with_context(no_reset_password=True).create(vals)


@pytest.fixture
def w(odoo_env):
    env = odoo_env
    customer = env["res.partner"].create(
        {
            "name": "INT5E Customer",
            "phone": "01711005501",
            "email": "int5e.customer@example.com",
            "street": "House 5, Road 7",
            "city": "Dhaka",
            "zip": "1207",
        }
    )
    return type(
        "W",
        (),
        {
            "env": env,
            "customer": customer,
            "plain": _user(env, "Plain"),
            "desk": _user(env, "Desk", "cd_rbac_ext.group_ws_front_desk"),
            "agent": _user(env, "Agent", "cd_contact_centre.group_cc_agent"),
            "billing": _user(env, "Billing", "account.group_account_invoice"),
        },
    )


def _records(env, user, partner, cols):
    with mock.patch.object(api, "request", FakeRequest(env(user=user.id))):
        ctl = api.P03GenericApiController()
        fn = getattr(type(ctl).model_records, "original_endpoint", type(ctl).model_records)
        return fn(ctl, model="res.partner", cols=cols, domain=[["id", "=", partner.id]])


def test_a_plain_employee_reads_the_name_but_no_personal_field(w):
    cust = w.customer.with_user(w.plain)
    assert cust.name == "INT5E Customer"
    assert cust.read(["name", "commercial_partner_id"])[0]["name"] == "INT5E Customer"
    for fname in PERSONAL:
        with pytest.raises(AccessError):
            cust.read([fname])
        with pytest.raises(AccessError):
            getattr(cust, fname)
    with pytest.raises(AccessError):
        w.env["res.partner"].with_user(w.plain).search([("phone", "=", "01711005501")])
    with pytest.raises(AccessError):
        cust.write({"phone": "01711009999"})
    # the picker still finds the partner by name (the e-mail leaf is dropped)
    found = w.env["res.partner"].with_user(w.plain).name_search("INT5E Customer")
    assert w.customer.id in [pid for pid, _name in found]
    # the field list a plain user is served carries no personal field
    described = w.env["res.partner"].with_user(w.plain).fields_get()
    assert "name" in described and not set(PERSONAL) & set(described)


def test_the_workspace_serves_a_plain_employee_no_personal_value(w):
    out = _records(w.env, w.plain, w.customer, ["name", *PERSONAL])
    for row in out.get("rows") or []:
        assert not any(row.get(fname) for fname in PERSONAL), row
    # the same list for the front desk carries them
    out = _records(w.env, w.desk, w.customer, ["name", *PERSONAL])
    rows = out.get("rows") or []
    assert rows and rows[0].get("phone") == "01711005501", out


@pytest.mark.parametrize("who", ["desk", "agent", "billing"])
def test_the_customer_facing_and_finance_roles_read_them(w, who):
    cust = w.customer.with_user(getattr(w, who))
    values = cust.read(list(PERSONAL))[0]
    assert values["phone"] == "01711005501"
    assert values["email"] == "int5e.customer@example.com"
    assert (values["street"], values["city"], values["zip"]) == ("House 5, Road 7", "Dhaka", "1207")


def test_a_plain_employee_still_reads_their_own_profile(w):
    own = w.plain.partner_id.with_user(w.plain)
    own.sudo().write({"email": "int5e.plain@example.com"})
    assert own.email == "int5e.plain@example.com"
    assert w.plain.with_user(w.plain).email == "int5e.plain@example.com"


def test_a_portal_customer_reads_their_own_profile(w):
    # (the portal's own profile page writes through its controller as sudo)
    portal = _user(w.env, "Portal", portal_partner=w.customer)
    own = w.customer.with_user(portal)
    assert own.phone == "01711005501" and own.email == "int5e.customer@example.com"
    assert own.read(["street", "city"])[0]["city"] == "Dhaka"


def _invoice(w):
    env = w.env
    ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    return env["fix.ar.invoice"].create_manual_invoice(
        {"customer_id": w.customer.id, "operating_unit_id": ou.id, "company_id": env.company.id},
        [{"description": "Repair", "taxable_amount": 1000.0}],
        reason_code="int5 E",
    )


def test_a_message_posted_to_the_customer_reaches_them(w):
    # the billing desk writes to the customer on the customer's invoice; the
    # notification e-mail is built for them (the mail engine reads the
    # address as the system)
    invoice = _invoice(w)
    msg = invoice.with_user(w.billing).message_post(
        body="Your invoice is attached.",
        partner_ids=w.customer.ids,
        message_type="comment",
        subtype_xmlid="mail.mt_comment",
    )
    assert w.customer in msg.sudo().partner_ids
    mails = w.env["mail.mail"].sudo().search([("mail_message_id", "=", msg.id)])
    notified = w.env["mail.notification"].sudo().search([("mail_message_id", "=", msg.id)])
    assert mails or notified.filtered(lambda n: n.res_partner_id == w.customer)


def test_the_invoice_document_renders_for_billing(w):
    env = w.env
    invoice = _invoice(w)
    report = env.ref("cd_doc_suite.action_report_invoice")
    html, _kind = (
        env["ir.actions.report"]
        .with_user(w.billing)
        ._render_qweb_html(report.report_name, invoice.ids)
    )
    text = html.decode() if isinstance(html, bytes) else html
    assert "INT5E Customer" in text


def test_r3_mail_resolves_a_sender_email_for_a_plain_employee(w):
    # Round 3 PPL3-1: a message posted with an explicit sender (the DOFA ruling
    # mail "from" the company) makes mail search email_normalized. The guard
    # refused that search, so the Tier 5 holder (no personal-field role) could
    # not countersign a ladder. The lookup is a system step of the mail engine;
    # the partner it returns still hides its personal fields from the caller.
    env = w.env
    sender = '"INT5E Sender" <%s>' % w.customer.email
    found = (
        env["mail.thread"]
        .with_user(w.plain)
        ._partner_find_from_emails_single([sender], no_create=True)
    )
    assert found == w.customer
    assert env["res.partner"].with_user(w.plain).find_or_create(w.customer.email) == w.customer
    with pytest.raises(AccessError):
        found.with_user(w.plain).read(["email"])
