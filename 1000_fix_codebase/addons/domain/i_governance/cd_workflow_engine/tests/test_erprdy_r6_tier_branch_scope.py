"""ERP readiness round 6, owner decision "own tier + branch".

Round 5 listed every DOFA tier as a read-all role, so the 68 tier-1 holders
(team leads, branch managers) read every approval request company-wide:
Head Office payroll, settlements, leave. Now a DOFA tier holder reads an
approval request - and its tasks and history - only when it is routed at or
below their tier AND its record belongs to one of their operating units (a
record with no unit belongs to its company's head office); or they read the
record anyway, or they are on it (requester, assignee, history). Finance
managers, DoA administrators, the GRC officer, auditors and the platform /
system administrators keep company-wide read.

Proved with a tier-1 branch manager of a Jashore unit, a Head Office tier-1
holder, a finance manager and a QMS auditor, on real payroll periods (a
company-wide one, a Head Office one, a Jashore one) and the routed
approver's inbox. ``odoo_env`` rolls back.
"""

import itertools
from datetime import date

import pytest
from odoo.exceptions import AccessError
from odoo.service.model import call_kw

_SEQ = itertools.count(1)
TIER = "cd_entity_config.group_dofa_tier_%d"


@pytest.fixture
def env(odoo_env):
    if "fix.payroll.period" not in odoo_env or "fix.branch" not in odoo_env:
        pytest.skip("cd_payroll_bd / cd_entity_config is not installed")
    return odoo_env


def _ou(env, name):
    n = next(_SEQ)
    company = env.company
    return env["operating.unit"].create(
        {
            "name": "%s R6 %d" % (name, n),
            "code": "R6%s%d" % (name[:3].upper(), n),
            "company_id": company.id,
            "partner_id": company.partner_id.id,
        }
    )


def _user(env, units, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 Tier Scope %d" % n,
                "login": "r6.tier.scope.%d@scope.test" % n,
                "group_ids": [(6, 0, groups)],
                "assigned_operating_unit_ids": [(6, 0, units.ids)],
                "default_operating_unit_id": units[:1].id,
            }
        )
    )


@pytest.fixture
def w(env):
    x = type("W", (), {})()
    x.env = env
    company = env.company
    x.jashore = _ou(env, "Jashore")
    x.ho = _ou(env, "Head Office")
    entity = env["fix.entity"].sudo().search([("company_id", "=", company.id)], limit=1)
    if not entity:
        entity = (
            env["fix.entity"]
            .sudo()
            .create(
                {"code": "R6E%d" % company.id, "legal_name": company.name, "company_id": company.id}
            )
        )
    env["ir.config_parameter"].sudo().set_param("cd_gl_ext.default_branch_code", "R6HO")
    env["fix.branch"].sudo().create(
        {
            "code": "R6HO",
            "name": "R6 Head Office",
            "entity_id": entity.id,
            "operating_unit_id": x.ho.id,
        }
    )
    x.jashore_mgr = _user(env, x.jashore, TIER % 1)
    x.ho_lead = _user(env, x.ho, TIER % 1)
    x.finance = _user(env, x.jashore, "account.group_account_manager")
    x.auditor = _user(env, x.jashore, "cd_qms_process.group_qms_auditor")
    x.requester = _user(env, x.ho)
    Period = env["fix.payroll.period"].sudo()

    def period(name, ou, month):
        return Period.create(
            {
                "name": "R6 %s %d" % (name, next(_SEQ)),
                "company_id": company.id,
                "operating_unit_id": ou.id if ou else False,
                "period_start": date(2026, month, 1),
                "period_end": date(2026, month, 28),
            }
        )

    def request(record, tier, amount):
        return (
            env["fix.approval.request"]
            .sudo()
            .create(
                {
                    "res_model": record._name,
                    "res_id": record.id,
                    "res_name": record.name,
                    "requested_by_id": x.requester.id,
                    "company_id": company.id,
                    "tier": tier,
                    "amount": amount,
                }
            )
        )

    x.payroll_company = request(period("company payroll", None, 1), "tier_1", 154287.8)
    x.payroll_ho = request(period("HO payroll", x.ho, 2), "tier_1", 96000.0)
    x.payroll_jashore = request(period("Jashore payroll", x.jashore, 3), "tier_1", 42000.0)
    x.payroll_jashore_t3 = request(period("Jashore bonus", x.jashore, 4), "tier_3", 300000.0)
    x.ho_requests = x.payroll_company | x.payroll_ho
    return x


def _found(w, user, ids):
    return w.env["fix.approval.request"].with_user(user).search([("id", "in", ids.ids)])


def test_a_jashore_tier1_manager_no_longer_reads_head_office_payroll(w):
    found = _found(w, w.jashore_mgr, w.ho_requests | w.payroll_jashore | w.payroll_jashore_t3)
    assert not (found & w.ho_requests)
    with pytest.raises(AccessError):
        w.payroll_ho.with_user(w.jashore_mgr).read(["amount", "requested_by_id"])
    rows = call_kw(
        w.env["fix.approval.request"].with_user(w.jashore_mgr),
        "search_read",
        [[("id", "in", w.ho_requests.ids)]],
        {"fields": ["amount"]},
    )
    assert rows == []


def test_the_tier_holder_reads_their_own_units_requests_at_or_below_their_tier(w):
    found = _found(w, w.jashore_mgr, w.payroll_jashore | w.payroll_jashore_t3)
    assert w.payroll_jashore in found
    # a Tier-3 bonus at their own branch is above a Tier-1 holder
    assert w.payroll_jashore_t3 not in found


def test_a_head_office_tier1_lead_reads_head_office_payroll_only(w):
    # round 7 (PPL5-1): a company-wide period carries no unit and is no longer
    # given to the head office - no tier holder reads it through the tier clause
    found = _found(w, w.ho_lead, w.ho_requests | w.payroll_jashore)
    assert found == w.payroll_ho


def test_finance_manager_and_auditor_still_read_every_request(w):
    every = w.ho_requests | w.payroll_jashore | w.payroll_jashore_t3
    for user in (w.finance, w.auditor):
        assert _found(w, user, every) == every


def test_the_routed_approvers_inbox_still_works(w):
    """The Jashore manager is handed a Head Office task: they read it (and its
    request) because they are on it, and decide it from the inbox."""
    req = w.payroll_ho
    task = (
        w.env["fix.workflow.task"]
        .sudo()
        .create(
            {
                "request_id": req.id,
                "res_model": req.res_model,
                "res_id": req.res_id,
                "assigned_user_id": w.jashore_mgr.id,
                "company_id": req.company_id.id,
            }
        )
    )
    inbox = (
        w.env["fix.workflow.task"]
        .with_user(w.jashore_mgr)
        .search_read([("is_mine", "=", True), ("state", "=", "pending")], ["amount"])
    )
    assert [r["amount"] for r in inbox if r["id"] == task.id] == [96000.0]
    assert _found(w, w.jashore_mgr, req) == req
    # the Head Office request's other tasks stay out of a branch lead's reach
    assert not (
        w.env["fix.workflow.task"]
        .with_user(w.jashore_mgr)
        .search([("request_id", "=", w.payroll_company.id)])
    )
