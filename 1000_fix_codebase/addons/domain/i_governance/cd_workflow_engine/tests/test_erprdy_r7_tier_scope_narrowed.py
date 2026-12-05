"""ERP readiness round 7 (PPL5-1 P1 privacy, SVC5-2, PLAT5-1): the DoA "own
tier + own units" read clause of round 6 leaked.

On fix_real every one of the 348 active users is assigned "Main Operating
Unit" (the head-office unit), people records carry no unit, and round 6
(a) read an untiered request as "at or below every tier", (b) gave a record
without a unit to the head office - which everyone holds - and (c) counted
the DOFA tier groups as roles of the record-reader clause (Tier 1 alone read
149 models' approvals). So a Tier-1 team lead read every payroll release,
exit, master change, off-cycle payment and leave approval of the company.

Now the tier clause reads only a request WITH a tier at or below the
holder's highest tier, on a record whose unit is one of the holder's own
units: their default unit plus their assigned units other than the head
office (the head office counts only for head-office staff). A record with no
unit is never read through the tier clause, and a DOFA tier is no role.

Actors mirror the real holders: an abdul.awal-like Tier-1 holder (Main OU +
own branch, default = branch), a Whirlpool-Dhaka Tier-1 team lead, a
shohag.ahmed-like OU1 Tier-1 holder, a Shewrapara branch Tier-2 manager, a
head-office Tier-1 lead and a finance manager. ``odoo_env`` rolls back.
"""

import itertools
from datetime import date

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
TIER = "cd_entity_config.group_dofa_tier_%d"
PEOPLE = (
    "fix.payroll.period",
    "fix.payroll.offcycle",
    "fix.hr.master.change",
    "fix.hr.exit",
    "fix.leave.request",
)


@pytest.fixture
def env(odoo_env):
    for model in (*PEOPLE, "fix.branch", "hr.employee"):
        if model not in odoo_env:
            pytest.skip("%s is not installed" % model)
    return odoo_env


def _ou(env, name):
    n = next(_SEQ)
    company = env.company
    return env["operating.unit"].create(
        {
            "name": "%s R7 %d" % (name, n),
            "code": "R7%s%d" % (name[:3].upper(), n),
            "company_id": company.id,
            "partner_id": company.partner_id.id,
        }
    )


def _user(env, default, assigned, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R7 Tier Scope %d" % n,
                "login": "r7.tier.scope.%d@scope.test" % n,
                "group_ids": [(6, 0, groups)],
                "assigned_operating_unit_ids": [(6, 0, (assigned | default).ids)],
                "default_operating_unit_id": default.id,
            }
        )
    )


@pytest.fixture
def w(env):
    x = type("W", (), {})()
    x.env = env
    company = env.company
    x.main = _ou(env, "Main Operating Unit")
    x.dhaka = _ou(env, "Whirlpool Dhaka")
    x.shewra = _ou(env, "Shewrapara")
    entity = env["fix.entity"].sudo().search([("company_id", "=", company.id)], limit=1)
    if not entity:
        entity = (
            env["fix.entity"]
            .sudo()
            .create(
                {"code": "R7E%d" % company.id, "legal_name": company.name, "company_id": company.id}
            )
        )
    env["ir.config_parameter"].sudo().set_param("cd_gl_ext.default_branch_code", "R7HO")
    env["fix.branch"].sudo().create(
        {
            "code": "R7HO",
            "name": "R7 Head Office",
            "entity_id": entity.id,
            "operating_unit_id": x.main.id,
        }
    )
    # every real user holds the head-office unit; their own branch is the default
    x.awal = _user(env, x.dhaka, x.main, TIER % 1)
    x.wd_lead = _user(env, x.dhaka, x.main, TIER % 1)
    x.shohag = _user(env, x.dhaka, x.main, TIER % 1)
    x.shewra_t2 = _user(env, x.shewra, x.main, TIER % 2)
    x.ho_lead = _user(env, x.main, x.main, TIER % 1)
    x.finance = _user(env, x.dhaka, x.main | x.dhaka | x.shewra, "account.group_account_manager")
    x.requester = _user(env, x.main, x.main)
    x.approver = _user(env, x.main, x.main, TIER % 3)

    def request(record, tier, amount=1000.0):
        req = (
            env["fix.approval.request"]
            .sudo()
            .create(
                {
                    "res_model": record._name,
                    "res_id": record.id,
                    "res_name": record.display_name,
                    "requested_by_id": x.requester.id,
                    "company_id": company.id,
                    "tier": tier,
                    "amount": amount,
                }
            )
        )
        env["fix.workflow.task"].sudo().create(
            {
                "request_id": req.id,
                "res_model": req.res_model,
                "res_id": req.res_id,
                "assigned_user_id": x.approver.id,
                "company_id": company.id,
            }
        )
        env["fix.approval.history"].sudo().create(
            {
                "request_id": req.id,
                "res_model": req.res_model,
                "res_id": req.res_id,
                "event": "requested",
                "user_id": x.requester.id,
                "tier": tier,
                "amount": amount,
            }
        )
        return req

    x.request = request
    x.employee = env["hr.employee"].sudo().create({"name": "R7 Other Employee"})
    return x


def _people_requests(w):
    env, emp = w.env, w.employee
    leave_type = env["fix.leave.type"].sudo().search([], limit=1)
    if not leave_type:
        leave_type = env["fix.leave.type"].sudo().create({"name": "R7 Casual", "code": "R7CL"})
    records = [
        env["fix.payroll.period"]
        .sudo()
        .create(
            {
                "name": "R7 payroll release %d" % next(_SEQ),
                "company_id": env.company.id,
                "period_start": date(2026, 10, 1),
                "period_end": date(2026, 10, 31),
            }
        ),
        env["fix.payroll.offcycle"].sudo().create({"employee_id": emp.id, "amount": 25000.0}),
        env["fix.hr.master.change"]
        .sudo()
        .create({"employee_id": emp.id, "reason": "R7 grade change"}),
        env["fix.hr.exit"].sudo().create({"employee_id": emp.id}),
        env["fix.leave.request"]
        .sudo()
        .create(
            {
                "employee_id": emp.id,
                "leave_type_id": leave_type.id,
                "date_from": date(2026, 12, 20),
                "date_to": date(2026, 12, 21),
            }
        ),
    ]
    return w.env["fix.approval.request"].sudo().browse([w.request(r, "tier_1").id for r in records])


def _seen(w, user, model, domain):
    return w.env[model].with_user(user).search(domain)


def test_a_tier1_holder_on_main_ou_reads_no_people_approval_of_others(w):
    reqs = _people_requests(w)
    for user in (w.awal, w.ho_lead):
        assert not _seen(w, user, "fix.approval.request", [("id", "in", reqs.ids)])
        assert not _seen(w, user, "fix.workflow.task", [("request_id", "in", reqs.ids)])
        assert not _seen(w, user, "fix.approval.history", [("request_id", "in", reqs.ids)])
        with pytest.raises(AccessError):
            reqs[:1].with_user(user).read(["amount"])
        with pytest.raises(AccessError):
            reqs.task_ids[:1].with_user(user).read(["amount"])
    # the requester and the routed approver keep their own
    assert _seen(w, w.requester, "fix.approval.request", [("id", "in", reqs.ids)]) == reqs
    tasks = _seen(w, w.approver, "fix.workflow.task", [("request_id", "in", reqs.ids)])
    assert tasks == reqs.task_ids
    # finance reads all
    assert _seen(w, w.finance, "fix.approval.request", [("id", "in", reqs.ids)]) == reqs


def _payroll(w, ou):
    return (
        w.env["fix.payroll.period"]
        .sudo()
        .create(
            {
                "name": "R7 period %d" % next(_SEQ),
                "company_id": w.env.company.id,
                "operating_unit_id": ou.id,
                "period_start": date(2026, 11, 1),
                "period_end": date(2026, 11, 30),
            }
        )
    )


def test_a_dhaka_tier1_lead_reads_no_tier2_and_no_head_office_request(w):
    ho_t1 = w.request(_payroll(w, w.main), "tier_1")
    dhaka_t2 = w.request(_payroll(w, w.dhaka), "tier_2")
    dhaka_t1 = w.request(_payroll(w, w.dhaka), "tier_1")
    found = _seen(
        w, w.wd_lead, "fix.approval.request", [("id", "in", (ho_t1 | dhaka_t2 | dhaka_t1).ids)]
    )
    assert found == dhaka_t1
    # a head-office Tier-1 lead (default = head office) reads the head-office one
    found = _seen(w, w.ho_lead, "fix.approval.request", [("id", "in", (ho_t1 | dhaka_t1).ids)])
    assert found == ho_t1


def test_a_branch_tier2_holder_still_reads_tier1_and_tier2_of_their_branch(w):
    t1 = w.request(_payroll(w, w.shewra), "tier_1")
    t2 = w.request(_payroll(w, w.shewra), "tier_2")
    t3 = w.request(_payroll(w, w.shewra), "tier_3")
    ho = w.request(_payroll(w, w.main), "tier_1")
    dhaka = w.request(_payroll(w, w.dhaka), "tier_1")
    every = t1 | t2 | t3 | ho | dhaka
    found = _seen(w, w.shewra_t2, "fix.approval.request", [("id", "in", every.ids)])
    assert found == t1 | t2
    tasks = _seen(w, w.shewra_t2, "fix.workflow.task", [("request_id", "in", every.ids)])
    assert tasks == (t1 | t2).task_ids
    assert _seen(w, w.finance, "fix.approval.request", [("id", "in", every.ids)]) == every


def test_untiered_group_routed_approvals_are_not_read_through_the_tier_clause(w):
    """PLAT5-1: access requests, SoD exceptions, MDM changes are routed to a
    group with no tier - a shohag.ahmed-like OU1 Tier-1 holder reads none."""
    env = w.env
    records = []
    if "fix.mdm.change.request" in env:
        records.append(
            env["fix.mdm.change.request"]
            .sudo()
            .create(
                {
                    "title": "R7 MDM change",
                    "model_name": "res.partner",
                    "record_id": env.company.partner_id.id,
                    "proposed_changes": '{"phone": "01711111111"}',
                    "operating_unit_id": w.dhaka.id,
                }
            )
        )
    records.append(_payroll(w, w.dhaka))  # an untiered request on a branch record
    reqs = env["fix.approval.request"].sudo().browse([w.request(r, False).id for r in records])
    assert not _seen(w, w.shohag, "fix.approval.request", [("id", "in", reqs.ids)])
    assert not _seen(w, w.shohag, "fix.workflow.task", [("request_id", "in", reqs.ids)])


def test_a_dofa_tier_is_not_a_record_reader_role(w):
    Scope = w.env["fix.approval.request"]
    # a tier-5 holder with no other role reads no model "by role" (Tier 1
    # carries a read ACL on 149 models, fix.ar.refund among them)
    t5 = _user(w.env, w.dhaka, w.main, TIER % 5)
    assert not Scope.with_user(t5)._approval_reads_model_by_role("fix.ar.refund")
    tiers = set(Scope._approval_tier_group_ids())
    assert {w.env.ref(TIER % n).id for n in range(1, 6)} <= tiers
