"""A02 lead gaps (1 Dec 2026), M01-N10: workshop labour reaches the GL and M53.

When a job's labour is complete (Ready, or written off Unrepairable) its
labour is absorbed into the cost of service ONCE:
  Dr cd_workshop.account_code.labour_cost      on the order branch's OU/branch
  Cr cd_workshop.account_code.labour_absorbed  on the workshop's OU
and workshop.job.labour_absorbed feeds M53. With the accounts unset nothing is
posted: the job is deferred with the OWNER parameter names and Finance gets
one to-do; the hourly retry posts it once the accounts exist; a re-run never
posts twice.

Non-admin users of the A02 P0 fixture (``m31``); ``odoo_env`` rolls back.
"""

import uuid

import pytest

from . import test_a02_p0_m31 as a02
from ._m45_decided import calibrations_decided  # noqa: F401 - autouse fixture
from .test_a02aud1_m31 import _no_live_gates  # noqa: F401 - autouse fixture

m31 = a02.m31
_to_repair, _evidence, _protocol_passed = a02._to_repair, a02._evidence, a02._protocol_passed

COST_PARAM = "cd_workshop.account_code.labour_cost"
ABSORBED_PARAM = "cd_workshop.account_code.labour_absorbed"
JOURNAL_PARAM = "cd_workshop.labour_posting.journal_code"


def _set(env, key, value):
    env["ir.config_parameter"].sudo().set_param(key, value or "")


@pytest.fixture
def books(m31):
    """Two accounts and a general journal of the job's company, NOT yet named
    in the parameters (each test decides), and a workshop with its own OU."""
    env = m31.env
    company = env.company
    tag = uuid.uuid4().hex[:4].upper()
    Account = env["account.account"].with_company(company)
    cost = Account.create(
        {
            "code": "LC%s" % tag,
            "name": "Labour cost of service %s" % tag,
            "account_type": "expense_direct_cost",
            "company_ids": [(6, 0, company.ids)],
        }
    )
    absorbed = Account.create(
        {
            "code": "LA%s" % tag,
            "name": "Labour absorbed %s" % tag,
            "account_type": "expense",
            "company_ids": [(6, 0, company.ids)],
        }
    )
    journal = env["account.journal"].create(
        {
            "name": "Labour %s" % tag,
            "code": "L%s" % tag,
            "type": "general",
            "company_id": company.id,
        }
    )
    _set(env, JOURNAL_PARAM, journal.code)
    _set(env, COST_PARAM, "")
    _set(env, ABSORBED_PARAM, "")
    ws_ou = env["operating.unit"].create(
        {
            "name": "A02G Depot OU %s" % tag,
            "code": "WG%s" % tag,
            "partner_id": company.partner_id.id,
            "company_id": company.id,
        }
    )
    m31.workshop.sudo().write({"operating_unit_id": ws_ou.id})
    # the depot's staff hold the depot's unit (M31-N4: its jobs are scoped to it)
    for user in (m31.tech, m31.tech2, m31.qc, m31.supv):
        user.sudo().write({"assigned_operating_unit_ids": [(4, ws_ou.id)]})

    def name_accounts():
        _set(env, COST_PARAM, cost.code)
        _set(env, ABSORBED_PARAM, absorbed.code)

    return type(
        "Books",
        (),
        {
            "cost": cost,
            "absorbed": absorbed,
            "journal": journal,
            "ws_ou": ws_ou,
            "name_accounts": staticmethod(name_accounts),
        },
    )


def _ready_with_labour(m, amount=1200.0):
    """A depot job with a supervisor-recorded labour figure (the fixture's
    workshop has no hourly rate), passed through independent QC to Ready."""
    so = m.order()
    a02._approved_estimate(m, so, 30000.0)  # the BRU-WSR-11 cost cap
    job = m.job(so=so)
    _to_repair(m, job)
    job.with_user(m.supv).action_record_labour(amount, note="A02G labour")
    _protocol_passed(m, job)
    job.action_submit_qc()
    _evidence(m, job, "post_repair_photo", "test_log")
    job.with_user(m.qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready"
    return job


def _moves(env, job):
    return env["account.move"].sudo().search([("ref", "=", "LAB/%s" % job.name)])


def _lines(env, move):
    """{(account code, OU code, branch id): signed balance}."""
    dims = env["fix.journal.dimension"].sudo().search([("move_line_id", "in", move.line_ids.ids)])
    by_line = {d.move_line_id.id: d for d in dims}
    out = {}
    for line in move.line_ids:
        d = by_line.get(line.id)
        key = (
            line.account_id.code,
            d.operating_unit_id.code if d and d.operating_unit_id else None,
            d.branch_id.id if d and d.branch_id else None,
        )
        out[key] = round(out.get(key, 0.0) + line.balance, 2)
    return out


def test_labour_posts_once_on_the_order_branch_ou_when_the_accounts_are_named(m31, books):
    env = m31.env
    books.name_accounts()
    job = _ready_with_labour(m31, 1200.0)
    assert job.labour_cost == 1200.0
    assert job.labour_gl_state == "posted"
    (move,) = _moves(env, job)
    assert move.state == "posted" and job.labour_gl_move_id == move
    assert job.labour_gl_amount == 1200.0
    branch = job.order_id.branch_id
    lines = _lines(env, move)
    print("M01-N10 labour entry", lines)
    assert lines == {
        (books.cost.code, branch.operating_unit_id.code, branch.id): 1200.0,
        (books.absorbed.code, books.ws_ou.code, None): -1200.0,
    }
    # the posting log names the workshop source
    log = env["fix.journal.posting.log"].sudo().search([("move_id", "=", move.id)])
    assert log and set(log.mapped("source")) == {"workshop_labour"}
    # M53 is fed the cost facts
    events = (
        env["fix.event.outbox"]
        .sudo()
        .search(
            [("event_type", "=", "workshop.job.labour_absorbed"), ("aggregate_id", "=", job.id)]
        )
    )
    assert len(events) == 1
    # a re-run (the hook, the cron, the button) never posts twice
    assert job._m31_absorb_labour() == {job.id: "posted"}
    env["fix.workshop.job"]._cron_retry_labour_absorption()
    assert len(_moves(env, job)) == 1
    assert (
        env["fix.event.outbox"]
        .sudo()
        .search_count(
            [("event_type", "=", "workshop.job.labour_absorbed"), ("aggregate_id", "=", job.id)]
        )
        == 1
    )


def test_labour_is_deferred_not_guessed_while_the_accounts_are_unset(m31, books):
    env = m31.env
    job = _ready_with_labour(m31, 800.0)
    # the job moved on: the books never block the bench
    assert job.state == "ready"
    assert job.labour_gl_state == "deferred"
    assert not job.labour_gl_move_id and not _moves(env, job)
    assert COST_PARAM in job.labour_gl_note and ABSORBED_PARAM in job.labour_gl_note
    todo = (
        env["mail.activity"]
        .sudo()
        .search([("res_model", "=", "fix.workshop.job"), ("res_id", "=", job.id)])
    )
    assert any("Workshop labour not in the GL" in (a.summary or "") for a in todo)
    # one account only: still nothing
    _set(env, COST_PARAM, books.cost.code)
    env["fix.workshop.job"]._cron_retry_labour_absorption()
    assert job.labour_gl_state == "deferred" and not _moves(env, job)
    # a code not in the chart: still nothing
    _set(env, ABSORBED_PARAM, "NOSUCH9")
    env["fix.workshop.job"]._cron_retry_labour_absorption()
    assert job.labour_gl_state == "deferred" and not _moves(env, job)
    assert "NOSUCH9" in job.labour_gl_note
    # Finance names both: the retry posts it, once, and closes the to-do
    books.name_accounts()
    out = env["fix.workshop.job"]._cron_retry_labour_absorption()
    assert out["posted"] >= 1
    assert job.labour_gl_state == "posted"
    (move,) = _moves(env, job)
    assert round(sum(move.line_ids.mapped("debit")), 2) == 800.0
    env["fix.workshop.job"]._cron_retry_labour_absorption()
    assert len(_moves(env, job)) == 1
    open_todo = (
        env["mail.activity"]
        .sudo()
        .search(
            [
                ("res_model", "=", "fix.workshop.job"),
                ("res_id", "=", job.id),
                ("summary", "=like", "Workshop labour not in the GL%"),
            ]
        )
    )
    assert not open_todo


def test_a_job_with_no_labour_posts_nothing(m31, books):
    env = m31.env
    books.name_accounts()
    job = m31.job()
    _to_repair(m31, job)
    _protocol_passed(m31, job)
    job.action_submit_qc()
    _evidence(m31, job, "post_repair_photo", "test_log")
    job.with_user(m31.qc).action_pass_qc(notes="bench ok")
    assert job.state == "ready"
    assert job.labour_gl_state == "none" and not _moves(env, job)


def test_the_labour_posting_fields_cannot_be_typed(m31, books):
    job = m31.job()
    with pytest.raises(Exception, match=a02.GUARD):
        job.with_user(m31.supv).write({"labour_gl_state": "posted"})
