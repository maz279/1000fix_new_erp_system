"""ERP readiness round 6 (PLAT4-2, P3): fix.sod.mitigation was readable by
base.group_user, and through round 5's "reader of the record" clause that
opened its approval requests and history to every employee.

An employee still ASKS for an exception (the ACL wave's self-service row),
but now READS only the exceptions they asked for or that cover them, and the
ones whose approval task is theirs; the access approver, security officer /
auditor, SoD exception approver, GRC officer and QMS / external auditors
read every row. And in general the record-reader clause counts only a reader
who reads the record through a ROLE ACL - a register every employee reads (a
reference list such as the partner book, a self-service row) no longer
exposes its approvals to everyone.
"""

import itertools
from datetime import date, timedelta

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 Reader %d" % n,
                "login": "r6.reader.%d@r6.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def _request(env, record, requester):
    return (
        env["fix.approval.request"]
        .sudo()
        .create(
            {
                "res_model": record._name,
                "res_id": record.id,
                "res_name": record.display_name,
                "requested_by_id": requester.id,
                "company_id": env.company.id,
                "tier": "tier_2",
                "amount": 1.0,
            }
        )
    )


def test_a_register_every_employee_reads_does_not_expose_its_approvals(odoo_env):
    env = odoo_env
    plain, requester = _user(env), _user(env)
    partner = env["res.partner"].create({"name": "R6 reference partner"})
    assert partner.with_user(plain).has_access("read")  # everyone reads the partner book
    req = _request(env, partner, requester)
    assert not env["fix.approval.request"].with_user(plain).search([("id", "=", req.id)])
    with pytest.raises(AccessError):
        req.with_user(plain).read(["amount"])
    # the requester still reads it
    assert env["fix.approval.request"].with_user(requester).search([("id", "=", req.id)])


def test_the_sod_mitigation_register_and_its_approvals_are_for_its_roles(odoo_env):
    env = odoo_env
    if "fix.sod.mitigation" not in env:
        pytest.skip("cd_rbac_ext is not installed")
    plain, requester = _user(env), _user(env)
    approver = _user(env, "cd_rbac_ext.group_access_approver")
    auditor = _user(env, "cd_rbac_ext.group_security_auditor")
    control = env["fix.sod.control"].sudo().search([], limit=1)
    if not control:
        pytest.skip("no SoD control seeded")
    mitigation = (
        env["fix.sod.mitigation"]
        .sudo()
        .create(
            {
                "control_id": control.id,
                "user_id": requester.id,
                "mitigating_control": "Weekly review of the conflicting postings",
                "reason": "R6 probe",
                "valid_until": date.today() + timedelta(days=30),
            }
        )
    )
    # a colleague with no part in it reads neither the exception nor its approval
    assert not env["fix.sod.mitigation"].with_user(plain).search([("id", "=", mitigation.id)])
    with pytest.raises(AccessError):
        mitigation.with_user(plain).read(["reason"])
    req = _request(env, mitigation, requester)
    assert not env["fix.approval.request"].with_user(plain).search([("id", "=", req.id)])
    # the covered user (the requester here) reads their own
    assert mitigation.with_user(requester).read(["reason"])
    for user in (approver, auditor):
        assert mitigation.with_user(user).read(["reason"])
        assert env["fix.approval.request"].with_user(user).search([("id", "=", req.id)])
