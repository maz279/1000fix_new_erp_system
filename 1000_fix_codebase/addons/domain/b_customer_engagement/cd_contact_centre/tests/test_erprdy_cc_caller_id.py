# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), stream cx:
#   D8  caller ID / chat identity matched on the BD number, not the exact string;
#   P3  the two ignored _sql_constraints are real database constraints now;
#   D9  the customer 360: party -> conversations, and the agent desk carries
#       the complaints, surveys and loyalty blocks.
# Live ORM, rolled back per test; the console API runs as an internal agent.
import psycopg2
import pytest
from odoo.addons.cd_contact_centre.tests.test_contact_live import (  # noqa: F401
    _console,
    _conv,
    _customer_with_order,
    agent,
    env,
)


@pytest.mark.parametrize(
    ("stored", "caller"),
    [
        ("01322806888", "+8801322806888"),
        ("+8801322806888", "01322806888"),
        ("+880 1322-806888", "8801322806888"),
    ],
)
def test_d8_hotline_matches_the_number_in_any_form(env, stored, caller):
    customer = env["res.partner"].create({"name": "D8 Caller", "phone": stored})
    conv = env["fix.conversation"].intake_hotline_call(caller, call_sid="D8-CALL")
    assert conv.customer_id == customer


def test_d8_merged_tombstone_never_answers_and_email_matches(env):
    live = env["res.partner"].create({"name": "D8 Live", "phone": "01322806889"})
    env["res.partner"].create(
        {"name": "D8 Tomb", "phone": "+8801322806889", "party_status": "merged"}
    )
    Conv = env["fix.conversation"]
    assert Conv._fix_match_caller("+8801322806889") == live
    mail = env["res.partner"].create({"name": "D8 Mail", "email": "D8.Mail@Example.com"})
    assert Conv._fix_match_caller("d8.mail@example.com") == mail
    assert not Conv._fix_match_caller("")


def test_p3_calibration_evaluator_scores_once(env):
    conv = _conv(env, channel="voice")
    session = env["fix.cc.qa.calibration"].create(
        {"name": "D8 calibration", "conversation_id": conv.id}
    )
    Line = env["fix.cc.qa.calibration.line"]
    Line.create({"session_id": session.id, "evaluator_id": env.uid, "score": 80})
    with pytest.raises(psycopg2.errors.UniqueViolation), env.cr.savepoint():
        Line.create({"session_id": session.id, "evaluator_id": env.uid, "score": 70})
        env.flush_all()


def test_p3_one_active_preference_per_category(env):
    Pref = env["fix.cc.channel.preference"]
    customer = env["res.partner"].create({"name": "D8 Pref"})
    category = Pref._fields["category"].selection
    category = category[0][0] if isinstance(category, list) else category(Pref)[0][0]
    first = Pref.create({"partner_id": customer.id, "category": category})
    with pytest.raises(psycopg2.errors.UniqueViolation), env.cr.savepoint():
        Pref.create({"partner_id": customer.id, "category": category})
        env.flush_all()
    # history may repeat: an archived preference does not block a new one
    first.active = False
    env.flush_all()
    second = Pref.create({"partner_id": customer.id, "category": category})
    second.active = False
    env.flush_all()
    Pref.create({"partner_id": customer.id, "category": category})
    env.flush_all()


def test_d9_agent_desk_carries_the_customer_360(env, agent):
    world = _customer_with_order(env, phone="01811222399")
    conv = _conv(env, channel="whatsapp", customer_id=world.customer.id, state="with_agent")
    assert conv in world.customer.conversation_ids
    with _console(env, agent) as api:
        detail = api.conversation_detail(conversation_id=conv.id)
    c360 = detail["conversation"]["customer_360"]
    assert {"open_orders", "devices", "recent_conversations"} <= set(c360)
    # complaints / surveys / loyalty come from the modules that own them, each
    # only when the agent may read that register
    for key, model in (
        ("complaints", "fix.complaint"),
        ("surveys", "fix.survey"),
        ("loyalty", "fix.loyalty.account"),
    ):
        if model in env and env[model].with_user(agent).has_access("read"):
            assert key in c360, key
