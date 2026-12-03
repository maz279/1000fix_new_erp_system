# ERP readiness round 4 (3 Dec 2026): the discuss channel-invite search.
#
# Owner decision "Hide personal fields": a partner's e-mail is read only by
# the customer-facing, finance and party roles. The partner picker and the
# chatter mention search already match a non-reader by name only (round 3);
# mail's channel-invite search (res.partner._search_for_channel_invite) still
# matched name OR e-mail for every user, so typing part of an address listed
# the colleagues whose e-mail holds it. A non-reader now searches by name
# only; a reader (a front-desk cashier) keeps the e-mail match.
import itertools

import pytest
from odoo.addons.mail.tools.discuss import Store

_SEQ = itertools.count(1)


def _user(env, label, *xmlids, email=None):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    vals = {
        "name": "R4 Invite %s %d" % (label, n),
        "login": "r4.invite.%s.%d@invite.test" % (label.lower(), n),
        "group_ids": [(6, 0, groups)],
    }
    if email:
        vals["email"] = email
    return env["res.users"].with_context(no_reset_password=True).create(vals)


@pytest.fixture
def w(odoo_env):
    env = odoo_env
    tag = next(_SEQ)
    secret = "zq%dmailbox" % tag
    invitee = _user(env, "Invitee", email="%s@private-mail.test" % secret)
    channel = env["discuss.channel"].create({"name": "R4 invite channel %d" % tag})
    return type(
        "W",
        (),
        {
            "env": env,
            "secret": secret,
            "invitee": invitee,
            "channel": channel,
            "plain": _user(env, "Plain"),
            "desk": _user(env, "Desk", "cd_front_desk.group_fd_cashier"),
            # a desk role that is not a personal-field reader (HR keeps the
            # employees' work contacts only)
            "hr_desk": _user(env, "HRDesk", "hr.group_hr_user"),
        },
    )


def _found(env, user, term, channel=None):
    Partner = env["res.partner"].with_user(user)
    res = Partner._search_for_channel_invite(Store(), term, channel.id if channel else None)
    return res["count"], set(res["partner_ids"])


def test_r4_a_plain_employee_cannot_find_a_colleague_by_email(w):
    for user in (w.plain, w.hr_desk):
        assert not w.env["res.partner"].with_user(user)._fix_reads_personal()
        for channel in (None, w.channel):
            count, ids = _found(w.env, user, w.secret, channel)
            assert w.invitee.partner_id.id not in ids and count == 0, user.name
    # the public entry point the invite dialog calls
    res = (
        w.env["res.partner"]
        .with_user(w.plain)
        .search_for_channel_invite(w.secret, channel_id=w.channel.id)
    )
    assert w.invitee.partner_id.id not in res["partner_ids"]


def test_r4_a_plain_employee_still_finds_a_colleague_by_name(w):
    for user in (w.plain, w.hr_desk):
        count, ids = _found(w.env, user, w.invitee.name, w.channel)
        assert w.invitee.partner_id.id in ids and count >= 1, user.name


def test_r4_a_desk_role_reading_personal_fields_keeps_the_email_match(w):
    assert w.env["res.partner"].with_user(w.desk)._fix_reads_personal()
    count, ids = _found(w.env, w.desk, w.secret, w.channel)
    assert w.invitee.partner_id.id in ids and count == 1
    count, ids = _found(w.env, w.desk, w.invitee.name)
    assert w.invitee.partner_id.id in ids
