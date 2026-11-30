# ERP readiness 30 Nov 2026 (cd_rbac_ext), on the live ORM:
#
#  * SOD-29 at the duty level (ppl audit J8a): a Payroll Manager given the
#    payroll Disbursement Releaser group was NOT refused, because SOD-29 pairs the
#    ROLES R-30 x R-03 while the reviewed map gives the releaser group to R-26. The
#    group pair FSOD-03 is now refused at the grant like SOD-03 / FSOD-01 / SOD-04.
#  * The role -> group map is applied again after every install / upgrade run: a
#    clean install of the 83 addons left 20 roles mapped to no group, because the
#    groups they name load after cd_rbac_ext.
#  * The security audit trail is read by administrators and auditors only.
import itertools

import pytest
from odoo.exceptions import AccessError, UserError, ValidationError

_SEQ = itertools.count(1)
MANAGER = "cd_payroll_bd.group_payroll_manager"
RELEASER = "cd_payroll_bd.group_payroll_release"


def _user(env, label, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "RDY %s %d" % (label, n),
                "login": "rdy.rbac.%s.%d@test.local" % (label.lower(), n),
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.fixture
def admin(odoo_env):
    """The Odoo administrator through the ORM - not the superuser, so the grant
    path enforces SoD the way it does for a person."""
    user = odoo_env.ref("base.user_admin")
    assert user.id != 1
    return user


def _grant(env, granter, user, xmlid):
    env["res.users"].with_user(granter).browse(user.id).write(
        {"group_ids": [(4, env.ref(xmlid).id)]}
    )


def test_fsod03_is_shipped_and_measurable(odoo_env):
    control = odoo_env["fix.sod.control"].search([("code", "=", "FSOD-03")])
    assert control and control.control_type == "group" and control.conflict_action == "block"
    assert control.measurable


@pytest.mark.parametrize("first,second", [(MANAGER, RELEASER), (RELEASER, MANAGER)])
def test_sod29_payroll_manager_plus_releaser_is_refused_at_the_grant(
    odoo_env, admin, first, second
):
    env = odoo_env
    target = _user(env, "Payroll")
    _grant(env, admin, target, first)
    with pytest.raises(ValidationError, match="FSOD-03"), env.cr.savepoint():
        _grant(env, admin, target, second)
    env.cr.execute(
        "SELECT 1 FROM res_groups_users_rel WHERE uid = %s AND gid = %s",
        (target.id, env.ref(second).id),
    )
    assert not env.cr.fetchone()


def test_sod29_a_new_user_with_both_groups_is_refused(odoo_env, admin):
    env = odoo_env
    with pytest.raises(ValidationError, match="FSOD-03"), env.cr.savepoint():
        env["res.users"].with_user(admin).with_context(no_reset_password=True).create(
            {
                "name": "RDY both",
                "login": "rdy.both@test.local",
                "group_ids": [
                    (
                        6,
                        0,
                        [env.ref("base.group_user").id, env.ref(MANAGER).id, env.ref(RELEASER).id],
                    )
                ],
            }
        )


def test_sod29_an_approved_exception_lets_the_grant_through(odoo_env, admin):
    env = odoo_env
    from odoo import fields
    from odoo.addons.cd_p03_portal.tests.routed_approval import inbox_approve

    target = _user(env, "Covered", MANAGER)
    requester = _user(env, "Requester")
    approver = _user(env, "SodApprover", "cd_rbac_ext.group_fix_sod_exception_approver")
    control = env["fix.sod.control"].search([("code", "=", "FSOD-03")])
    today = fields.Date.context_today(env["fix.sod.mitigation"])
    exception = (
        env["fix.sod.mitigation"]
        .with_user(requester)
        .create(
            {
                "control_id": control.id,
                "user_id": target.id,
                "mitigating_control": "Second release signature at the bank",
                "reason": "Month-end cover while the releaser is on leave",
                "valid_from": today,
                "valid_until": today,
            }
        )
    )
    inbox_approve(exception, approver)
    assert exception.state == "approved"
    _grant(env, admin, target, RELEASER)
    assert target.has_group(RELEASER)


def test_the_role_map_is_reapplied_when_a_role_lost_its_groups(odoo_env):
    env = odoo_env
    Role = env["fix.role"]
    role = Role.search([("code", "=", "R-13")])
    shipped = role.group_ids
    assert shipped, "R-13 ships mapped (data/fix_role_group_map.xml)"
    role.write({"group_ids": [(5, 0, 0)]})
    assert not role.group_ids
    assert Role._fix_reapply_role_group_map()
    role.invalidate_recordset()
    assert role.group_ids == shipped
    # with every addon installed, no active role is left without a group
    assert not Role.search([("active", "=", True)]).filtered(lambda r: not r.group_ids)


def test_the_role_map_hook_runs_only_on_install_or_upgrade(odoo_env):
    env = odoo_env
    Role = env["fix.role"]
    calls = []
    original = type(Role)._fix_reapply_role_group_map
    try:
        type(Role)._fix_reapply_role_group_map = lambda self: calls.append(1) or True
        saved = list(env.registry.updated_modules)
        env.registry.updated_modules[:] = []
        Role._register_hook()
        assert calls == []
        env.registry.updated_modules[:] = ["cd_rbac_ext"]
        Role._register_hook()
        assert calls == [1]
    finally:
        env.registry.updated_modules[:] = saved
        type(Role)._fix_reapply_role_group_map = original


def test_security_audit_trail_is_closed_to_a_plain_employee(odoo_env):
    env = odoo_env
    env["fix.security.audit"].log_event("rdy.rbac", "res.users,1", "probe")
    plain = _user(env, "Plain")
    auditor = _user(env, "Auditor", "cd_rbac_ext.group_security_auditor")
    with pytest.raises(AccessError):
        env["fix.security.audit"].with_user(plain).search([])
    assert env["fix.security.audit"].with_user(auditor).search_count([]) >= 1
    # the plain employee still writes the trail through their own actions
    env["fix.security.audit"].with_user(plain).log_event("rdy.rbac", "res.users,1", "own act")


def test_a_plain_employee_still_files_an_access_request(odoo_env):
    env = odoo_env
    plain = _user(env, "Filer")
    role = env["fix.role"].search([("code", "=", "R-13")])
    req = (
        env["fix.access.request"]
        .with_user(plain)
        .create({"user_id": plain.id, "role_id": role.id, "reason": "queue duty"})
    )
    assert req.requested_by_id == plain
    with pytest.raises((UserError, AccessError)):
        req.with_user(plain).action_approve()


# ---------------------------------------------------------------- performance
def test_bulk_role_holdings_give_the_per_user_answer(odoo_env):
    env = odoo_env
    Sod = env["fix.sod.control"]
    users = env["res.users"].sudo().search([("active", "=", True), ("share", "=", False)])
    bulk = Sod.user_held_roles_bulk(users)
    for user in users:
        assert bulk[user.id] == Sod.user_held_roles(user), user.login


def test_violation_report_reads_users_set_based(odoo_env):
    """M29 SoD violations took ~3 s alone and 50 s under load: one assignment
    search, one employee search, a fresh role map and a group re-read per user.
    The report now reads them in bulk: twenty more users cost the report a
    near-constant number of queries, where the per-user gate costs several
    each, and the report finds exactly what the per-user gate finds."""
    env = odoo_env
    Sod = env["fix.sod.control"]

    def report_queries():
        env.invalidate_all()
        before = env.cr.sql_log_count
        report = Sod.fix_report_violations()
        return env.cr.sql_log_count - before, report

    def per_user_queries():
        env.invalidate_all()
        users = env["res.users"].sudo().search([("active", "=", True)])
        index = Sod._fix_index()
        before = env.cr.sql_log_count
        found = {u.id: Sod._fix_conflicts(user=u, index=index) for u in users}
        return env.cr.sql_log_count - before, found

    env.flush_all()
    bulk_before, _ = report_queries()
    gate_before, _ = per_user_queries()
    for n in range(20):
        _user(env, "Bulk%d" % n, "hr.group_hr_user")
    env.flush_all()
    bulk_after, report = report_queries()
    gate_after, per_user = per_user_queries()
    assert bulk_after - bulk_before <= 6, (bulk_before, bulk_after)
    assert gate_after - gate_before >= 40, (gate_before, gate_after)
    found = {(r["user_id"], r["control"]) for r in report["violations"]}
    expected = {(uid, c.code) for uid, controls in per_user.items() for c in controls}
    assert found == expected
