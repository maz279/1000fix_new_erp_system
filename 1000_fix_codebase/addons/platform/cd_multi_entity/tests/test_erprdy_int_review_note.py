# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness integration (30 Nov 2026), item 7: the M63 engine hands the
# inbox decision comment to the record's apply method
# (fix.approvable.mixin._approval_decision_comment, cd_workflow_engine). The M65
# native-speaker review records the reviewer's own comment as its review note;
# without a comment it keeps the generic inbox note. A comment key put in the
# context by a caller, with no deciding task, is never read.
from odoo.addons.cd_multi_entity.tests.test_m65_capture_live import (  # noqa: F401
    _bn,
    _err,
    c,
    p03,
)
from odoo.addons.cd_p03_portal.tests.routed_approval import inbox_approve
from odoo.addons.cd_workflow_engine.models.fix_approval_engine import DECISION_COMMENT_KEY


def _entry(c, p03, country_xmlid):
    bn = _bn(c)
    country = c.env.ref(country_xmlid)
    res = p03.write(
        c.pa1,
        model="fix.translation.entry",
        values={
            "locale_pack_id": bn.id,
            "module_code": "M65",
            "target_model": "res.country",
            "target_id": country.id,
            "target_field": "name",
            "translated_string": "পরীক্ষা %s" % country.code,
        },
    )
    assert not _err(res), res
    return c.env["fix.translation.entry"].browse(res["id"])


def test_the_reviewers_inbox_comment_is_the_review_note(c, p03):
    entry = _entry(c, p03, "base.np")
    inbox_approve(entry, c.sys, comment="  Reads naturally; spelling checked  ")
    assert entry.state == "approved"
    assert entry.review_note == "Reads naturally; spelling checked"


def test_without_a_comment_the_review_note_says_it_was_the_inbox(c, p03):
    entry = _entry(c, p03, "base.bt")
    inbox_approve(entry, c.sys, comment="")
    assert entry.state == "approved"
    assert entry.review_note.startswith("Native-speaker review approved by %s" % c.sys.name)


def test_a_short_comment_keeps_the_inbox_note_and_is_quoted(c, p03):
    """A comment too short to say what was checked (M65 asks for 10
    characters) never blocks the decision: the generic inbox note is kept,
    quoting it."""
    entry = _entry(c, p03, "base.mv")
    inbox_approve(entry, c.sys, comment="ok")
    assert entry.state == "approved"
    assert entry.review_note.startswith("Native-speaker review approved by %s" % c.sys.name)
    assert entry.review_note.endswith("reviewer: ok")


def test_a_comment_key_in_a_callers_context_is_not_a_decision_comment(c, p03):
    entry = _entry(c, p03, "base.lk")
    forged = entry.with_user(c.sys).with_context(**{DECISION_COMMENT_KEY: "forged note"})
    assert forged._approval_decision_comment() == ""
