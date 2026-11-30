# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness wave (30 Nov 2026), stream ppl - D8 and D7.
#
# D8: putting a DOFA ladder in force as an administrator stamped the NAMED
# countersigner as having countersigned (four live ladders show the MD
# countersigned by uid 1 in the same second). A countersignature is now only
# that person's own act; an administrator's direct ruling is recorded as
# out-of-band, labelled, with no countersignature time.
# D7: notice_queued_at / notice_sent_at exist on the ladder (the module version
# was bumped with this wave so the deploy -u migrates them).
from odoo.addons.cd_entity_config.tests.test_a12_m30_controls import (  # noqa: F401
    TIER4,
    TIER5,
    draft_ladder,
    env,
    make_user,
)


def test_a_named_countersigner_is_not_stamped_when_an_admin_rules(env, make_user, draft_ladder):
    t4, t5 = make_user(TIER4), make_user(TIER5)
    ladder = draft_ladder()
    ladder.with_user(t4).action_propose_ruling(
        reference="Board minute 2026-11-30/7", countersigned_by=t5.id
    )
    # the administrator puts it in force (superuser) - the MD did not act
    ladder.sudo().action_put_in_force(reference="Board minute 2026-11-30/7")
    assert ladder.in_force
    assert ladder.countersigned_by == t5  # still named
    assert not ladder.countersigned_at  # but never stamped as having signed
    assert ladder.ruling_mode == "admin_recorded"
    assert ladder.ruling_recorded_by_id == env.user
    assert ladder.ruled_by == t4


def test_the_countersigner_s_own_act_is_stamped(env, make_user, draft_ladder):
    t4, t5 = make_user(TIER4), make_user(TIER5)
    ladder = draft_ladder()
    ladder.with_user(t4).action_propose_ruling(
        reference="Board minute 2026-11-30/8", countersigned_by=t5.id
    )
    ladder.with_user(t5).action_countersign(reference="Board minute 2026-11-30/8")
    assert ladder.in_force and ladder.countersigned_at
    assert (ladder.countersigned_by, ladder.ruling_mode, ladder.ruling_recorded_by_id) == (
        t5,
        "countersigned",
        t5,
    )


def test_an_admin_countersign_call_does_not_become_the_countersigner(env, make_user, draft_ladder):
    """action_countersign run as superuser (an admin on the MD's behalf) keeps
    the MD named and records the ruling as admin-recorded."""
    t4, t5 = make_user(TIER4), make_user(TIER5)
    ladder = draft_ladder()
    ladder.with_user(t4).action_propose_ruling(
        reference="Board minute 2026-11-30/9", countersigned_by=t5.id
    )
    ladder.sudo().action_countersign(reference="Board minute 2026-11-30/9")
    assert ladder.in_force and ladder.countersigned_by == t5
    assert not ladder.countersigned_at and ladder.ruling_mode == "admin_recorded"


def test_the_digest_queue_fields_are_installed(env):
    Ladder = env["fix.dofa.ladder"]
    assert {"notice_queued_at", "notice_sent_at"} <= set(Ladder._fields)
    env.cr.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'fix_dofa_ladder' "
        "AND column_name IN ('notice_queued_at', 'notice_sent_at', 'ruling_mode')"
    )
    assert {r[0] for r in env.cr.fetchall()} == {
        "notice_queued_at",
        "notice_sent_at",
        "ruling_mode",
    }
