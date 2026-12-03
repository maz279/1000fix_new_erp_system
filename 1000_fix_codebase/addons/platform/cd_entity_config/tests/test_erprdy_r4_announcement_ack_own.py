# ERP readiness round 4 (3 Dec 2026), self-service read scope: every
# employee keeps read on platform announcement acknowledgements, but only
# their own (an own-record rule that also applies to READ); the platform
# administrators read them all.
import itertools

from odoo import fields

_SEQ = itertools.count(1)


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R4 Ack %d" % n,
                "login": "r4.ack.%d@ack.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_r4_an_employee_reads_only_their_own_acknowledgements(odoo_env):
    env = odoo_env
    alice, bob = _user(env), _user(env)
    admin = _user(env, "cd_entity_config.group_platform_admin")
    note = env["fix.platform.announcement"].sudo().search([], limit=1)
    if not note:
        note = env["fix.platform.announcement"].sudo().create({"name": "R4 notice"})
    Ack = env["fix.platform.announcement.ack"].sudo()
    mine = Ack.create(
        {"announcement_id": note.id, "user_id": alice.id, "acknowledged_at": fields.Datetime.now()}
    )
    theirs = Ack.create(
        {"announcement_id": note.id, "user_id": bob.id, "acknowledged_at": fields.Datetime.now()}
    )
    seen = (
        env["fix.platform.announcement.ack"]
        .with_user(alice)
        .search([("id", "in", (mine | theirs).ids)])
    )
    assert seen == mine
    seen = (
        env["fix.platform.announcement.ack"]
        .with_user(admin)
        .search([("id", "in", (mine | theirs).ids)])
    )
    assert seen == mine | theirs
