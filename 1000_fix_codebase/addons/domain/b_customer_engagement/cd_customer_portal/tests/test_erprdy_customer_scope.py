"""ERP readiness round 2 (1 Dec 2026), N3: acting for a customer is a role.

The plain-employee probe on a fix_real copy granted customer B a marketing
consent with a forged proof and read customer A's consent proofs: the customer
API took ``partner_id`` from ANY internal login and acted as superuser. These
tests drive the real controller (``odoo.http.request`` replaced by a stand-in
exposing ``env`` / ``session``) as a portal customer, a plain employee
(base.group_user only) and holders of the customer-facing roles.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from odoo import SUPERUSER_ID, Command, http
from odoo.addons.cd_customer_portal.controllers import customer_api
from odoo.addons.cd_customer_portal.controllers.customer_api import CustomerApiController


class _Browser:
    def __init__(self, env, user):
        self.env = env(user=user.id)
        self.session = http.Session(http.get_default_session(), f"sid-{id(self)}", new=True)


@contextmanager
def _as(world, user):
    with patch.object(customer_api, "request", _Browser(world.env, user)):
        yield CustomerApiController()


@pytest.fixture
def world(odoo_env):
    env = odoo_env
    ou = env["operating.unit"].search([], limit=1)
    company = env["res.company"].create({"name": "N3 Scope Test Co"})
    entity = env["fix.entity"].create(
        {"code": "N3ENT", "legal_name": "N3 Scope Entity", "company_id": company.id}
    )
    branch = env["fix.branch"].create(
        {"name": "N3 Branch", "code": "N3BR", "entity_id": entity.id, "operating_unit_id": ou.id}
    )
    brand = env["fix.brand"].create({"name": "N3Brand", "code": "N3BRD"})
    model = env["fix.device.model"].create({"name": "N3 Phone", "brand_id": brand.id})
    portal = env.ref("base.group_portal")
    internal = env.ref("base.group_user")
    users = env["res.users"].with_context(no_reset_password=True)

    def user(login, groups):
        return users.create(
            {"name": login, "login": login + "@n3.test", "group_ids": [Command.set(groups)]}
        )

    alice = user("alice", [portal.id])
    bob = user("bob", [portal.id])
    plain = user("plain", [internal.id])
    desk = user("desk", [internal.id, env.ref("cd_rbac_ext.group_ws_front_desk").id])

    def device_for(owner, serial):
        return env["fix.device"].create(
            {
                "device_model_id": model.id,
                "owner_id": owner.partner_id.id,
                "serial_number": serial,
                "branch_id": branch.id,
            }
        )

    alice_device = device_for(alice, "SN-N3-A")
    alice_order = env["fix.service.order"].create(
        {
            "device_id": alice_device.id,
            "customer_id": alice.partner_id.id,
            "branch_id": branch.id,
            "fault_description": "No power",
        }
    )
    notice = (
        env["fix.transparency.notice"]
        .sudo()
        .create(
            {
                "version": "n3-1.0",
                "purpose_set": "service,marketing",
                "text_en": "Test notice.",
                "text_bn": "পরীক্ষামূলক বিজ্ঞপ্তি।",
            }
        )
    )
    granted = env["fix.consent"].create(
        {
            "partner_id": alice.partner_id.id,
            "channel": "sms",
            "state": "granted",
            "proof": "ALICE-OTP-1",
            "source": "otp",
            "notice_version_id": notice.id,
        }
    )
    return SimpleNamespace(
        env=env,
        branch=branch,
        alice=alice,
        bob=bob,
        plain=plain,
        desk=desk,
        alice_device=alice_device,
        alice_order=alice_order,
        granted=granted,
    )


def _consents(world, user):
    return world.env["fix.consent"].sudo().search([("partner_id", "=", user.partner_id.id)])


def _reads(ctrl, partner_id):
    return {
        "consent": ctrl.consent(partner_id=partner_id),
        "bookings": ctrl.bookings(partner_id=partner_id),
        "estimates": ctrl.estimates(partner_id=partner_id),
        "invoices": ctrl.invoices(partner_id=partner_id),
        "tracking": ctrl.tracking(partner_id=partner_id),
    }


def test_portal_customer_acts_for_itself_only(world):
    with _as(world, world.alice) as ctrl:
        own = ctrl.consent()
        own_named = ctrl.consent(partner_id=world.alice.partner_id.id)
    assert [c["proof"] for c in own["consents"]] == ["ALICE-OTP-1"]
    assert own_named == own
    with _as(world, world.bob) as ctrl:
        foreign = _reads(ctrl, world.alice.partner_id.id)
        grant = ctrl.consent(
            partner_id=world.alice.partner_id.id, action="grant", channel="email", proof="BOB"
        )
        junk = ctrl.consent(partner_id="not-an-id")
    for name, res in foreign.items():
        assert res["error"]["code"] == "not_permitted", name
    assert grant["error"]["code"] == "not_permitted"
    assert junk["error"]["code"] == "invalid_partner"
    assert _consents(world, world.alice) == world.granted


def test_plain_employee_cannot_act_for_a_customer(world):
    """The round-2 probe: a base.group_user login granted consent for another
    customer with a forged proof and read customer A's proof."""
    with _as(world, world.plain) as ctrl:
        reads = _reads(ctrl, world.alice.partner_id.id)
        grant = ctrl.consent(
            partner_id=world.alice.partner_id.id,
            action="grant",
            channel="email",
            proof="PLAIN-FORGED",
        )
        withdraw = ctrl.consent(
            partner_id=world.alice.partner_id.id, action="withdraw", channel="sms"
        )
        booking = ctrl.bookings(
            partner_id=world.alice.partner_id.id,
            device_id=world.alice_device.id,
            fault_description="booked by a plain employee",
        )
        decision = ctrl.estimates(
            partner_id=world.alice.partner_id.id, estimate_id=1, action="reject"
        )
    for name, res in reads.items():
        assert res["error"]["code"] == "not_permitted", name
        assert "ALICE-OTP-1" not in str(res)
    for res in (grant, withdraw, booking, decision):
        assert res["error"]["code"] == "not_permitted"
    assert _consents(world, world.alice) == world.granted
    assert world.granted.state == "granted"
    assert (
        world.env["fix.service.order"].search_count(
            [("customer_id", "=", world.alice.partner_id.id)]
        )
        == 1
    )


def test_front_desk_acts_for_the_customer_as_itself(world):
    pid = world.alice.partner_id.id
    with _as(world, world.desk) as ctrl:
        reads = _reads(ctrl, pid)
        no_proof = ctrl.consent(partner_id=pid, action="grant", channel="email")
        web_source = ctrl.consent(
            partner_id=pid, action="grant", channel="email", proof="X", source="web"
        )
        voice = ctrl.consent(partner_id=pid, action="grant", channel="voice", proof="CALL-REC-77")
        booking = ctrl.bookings(
            partner_id=pid,
            device_id=world.alice_device.id,
            fault_description="Customer phoned in: cracked screen",
        )
    assert [c["proof"] for c in reads["consent"]["consents"]] == ["ALICE-OTP-1"]
    assert [o["id"] for o in reads["bookings"]["bookings"]] == [world.alice_order.id]
    assert [o["id"] for o in reads["tracking"]["orders"]] == [world.alice_order.id]
    assert reads["invoices"] == {"invoices": [], "total": 0}
    assert no_proof["error"]["code"] == "missing_proof"
    assert web_source["error"]["code"] == "invalid_source"
    # the consent model's channels apply, the row is agent-captured and its
    # author is the desk clerk, not the superuser
    row = world.env["fix.consent"].browse(voice["consent"]["id"])
    assert (row.channel, row.source, row.proof) == ("voice", "agent", "CALL-REC-77")
    assert row.create_uid == world.desk and row.create_uid.id != SUPERUSER_ID
    order = world.env["fix.service.order"].browse(booking["booking"]["id"])
    assert order.customer_id == world.alice.partner_id
    assert order.create_uid == world.desk


def test_contact_centre_and_cx_roles_act_for_customers(world):
    """The other customer-facing roles named by the owner, where installed."""
    env = world.env
    for xmlid in (
        "cd_contact_centre.group_cc_supervisor",
        "cd_contact_centre.group_cc_agent",
        "cd_cx_feedback.group_cx_manager",
    ):
        group = env.ref(xmlid, raise_if_not_found=False)
        if not group:
            continue
        holder = (
            env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": xmlid,
                    "login": xmlid + "@n3.test",
                    "group_ids": [Command.set([env.ref("base.group_user").id, group.id])],
                }
            )
        )
        with _as(world, holder) as ctrl:
            res = ctrl.consent(partner_id=world.alice.partner_id.id)
        assert [c["proof"] for c in res["consents"]] == ["ALICE-OTP-1"], xmlid


def test_an_employee_reads_their_own_customer_records(world):
    """Without partner_id an employee is a customer like any other."""
    with _as(world, world.plain) as ctrl:
        own = ctrl.consent()
        named_self = ctrl.consent(partner_id=world.plain.partner_id.id)
    assert own == named_self == {"consents": [], "total": 0}
