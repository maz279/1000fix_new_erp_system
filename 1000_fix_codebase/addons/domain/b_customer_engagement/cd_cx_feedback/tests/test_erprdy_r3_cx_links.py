# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness round-3 journeys (2 Dec 2026), CX3-2 (P2, role holder).
#
# A complaint the contact centre raised from a call is linked to its job by
# the CX officer. Linking it also links the call (the conversation it came
# from) to the order - and that read the conversation AS the CX officer, who
# holds no access to contact-centre conversations: "You are not allowed to
# access 'Conversation'", the whole link refused.
import pytest
from odoo.addons.cd_contact_centre.tests.test_contact_live import (  # noqa: F401
    _conv,
    _customer_with_order,
    env,
)
from odoo.addons.cd_cx_feedback.tests.test_erprdy_cx_360_sla import _complaint
from odoo.exceptions import AccessError


def _officer(env):
    unit = env["operating.unit"].search([], limit=1)
    vals = {
        "name": "R3 CX officer",
        "login": "r3-cx-officer@cx.test",
        "group_ids": [
            (6, 0, [env.ref("base.group_user").id, env.ref("cd_cx_feedback.group_cx_officer").id])
        ],
    }
    user = env["res.users"].with_context(no_reset_password=True).create(vals)
    if "operating_unit_ids" in user._fields:
        user.write({"operating_unit_ids": [(4, unit.id)], "default_operating_unit_id": unit.id})
    return user


def test_cx_officer_links_a_call_complaint_to_its_job(env):
    world = _customer_with_order(env, phone="01811222491")
    complaint = _complaint(env, world)
    complaint.sudo()._guarded().write({"service_order_id": False})
    conv = _conv(env, channel="voice", customer_id=world.customer.id)
    complaint.sudo()._guarded().write({"conversation_id": conv.id})
    officer = _officer(env)
    # the officer does not work conversations (and is not given them)
    with pytest.raises(AccessError):
        conv.with_user(officer).read(["state"])
    complaint.with_user(officer).write({"service_order_id": world.order.id})
    assert complaint.service_order_id == world.order
    assert conv.service_order_id == world.order  # the call follows its complaint's job
