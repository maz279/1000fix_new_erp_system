# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - people area.
#
# Read scope is role-based. A user holding ONLY base.group_user (a basic
# employee) used to read - and in places create, change and delete - this
# area's registers through JSON-RPC, because the model ACL granted
# base.group_user. The rows now grant the role groups that work each
# register; a plain employee keeps read only where the register is not
# sensitive (the next wave moves those), and keeps write only on the
# self-service rows listed in KEPT (each limited by an own-record rule).
#
# Every case runs the real ORM call as the user: a plain employee is refused
# create / write / unlink (and read on a sensitive register); a holder of one
# role group that works the register still reads it (and writes it where the
# role writes).
import itertools

import pytest
from odoo.exceptions import AccessError

CASES = [
    # (model, plain employee keeps read, the rights base.group_user had (rwcu), a role group that works it)
    ("fix.org.position", False, "1000", "hr.group_hr_user"),
    ("fix.attendance.lock", False, "1000", "hr.group_hr_user"),
    ("fix.biometric.device", False, "1000", "hr.group_hr_user"),
    ("fix.hr.oncall", False, "1000", "hr.group_hr_user"),
    ("fix.working.time.rule", False, "1000", "hr.group_hr_user"),
    ("fix.roster.publication", False, "1000", "hr.group_hr_user"),
    ("fix.capacity.forecast", False, "1000", "hr.group_hr_user"),
    # round 6 (PPL4 NEW-4): an employee reads their OWN rows (own-record rule)
    ("fix.certification", True, "1000", "hr.group_hr_user"),
    # round 6 (PPL4 NEW-4): an employee reads their OWN rows (own-record rule)
    ("fix.training.enrollment", True, "1000", "hr.group_hr_user"),
    ("fix.audit.evidence", False, "1000", "hr.group_hr_user"),
    ("fix.certification.waiver", False, "1000", "hr.group_hr_user"),
    ("fix.training.session", False, "1000", "hr.group_hr_user"),
    ("fix.role.competency", False, "1000", "hr.group_hr_user"),
    ("fix.training.plan", False, "1000", "hr.group_hr_user"),
    ("fix.training.effectiveness", False, "1000", "hr.group_hr_user"),
    ("fix.incentive.scheme", False, "1000", "hr.group_hr_user"),
    ("fix.kpi.definition", False, "1000", "hr.group_hr_user"),
    ("fix.approval.matrix", False, "1000", "cd_workflow_engine.group_doa_administrator"),
]

KEPT = [
    # (model, rights a plain employee keeps: self-service, own-record rule)
    (
        "fix.employment.contract",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.leave.type", ("read",)),  # reference list a self-service request picks from (no persona
    (
        "fix.leave.request",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    ("fix.hr.transfer", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.hr.exit", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.hr.document", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.hr.dependant", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.hr.education", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.hr.experience",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.hr.master.change",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.hr.probation.review",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.hr.exit.handover",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.attendance.record",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.shift.template",
        ("read",),
    ),  # reference list a self-service request picks from (no persona
    ("fix.roster.slot", ("read",)),  # own roster: the rule shows a basic employee published slots
    ("fix.hr.holiday", ("read",)),  # reference list a self-service request picks from (no persona
    (
        "fix.attendance.regularisation",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.overtime.request",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.night.work.consent",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.biometric.consent",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.roster.change.request",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.attendance.adjustment",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.oncall.callout",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.timesheet.line",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    ("fix.competency", ("read",)),  # reference list a self-service request picks from (no persona
    (
        "fix.training.course",
        ("read",),
    ),  # reference list a self-service request picks from (no persona
    (
        "fix.competency.assessment",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.learning.path",
        ("read",),
    ),  # reference list a self-service request picks from (no persona
    ("fix.ojt.record", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.device.category",
        ("read",),
    ),  # reference list a self-service request picks from (no persona
    (
        "fix.training.need",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.training.feedback",
        ("read", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    ("fix.mentoring", ("read",)),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.mentoring.interaction",
        ("read", "write", "create"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.performance.scorecard",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.incentive.line",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.performance.goal",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.performance.review",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.performance.pip",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.performance.recognition",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.incentive.dispute",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.incentive.clawback",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    ("fix.compensation.proposal", ("read",)),  # the proposer and the deciders (A09 rule)
    (
        "fix.performance.feedback",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.incentive.adjustment",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.job.requisition",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.onboarding.plan",
        ("read",),
    ),  # own-record self-service read: the A09 rule limits a basic em
    (
        "fix.talent.evaluation",
        ("read", "write"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.onboarding.task",
        ("read", "write"),
    ),  # self-service write on own rows, limited by the A09 own-recor
    (
        "fix.onboarding.induction",
        ("read", "write"),
    ),  # self-service write on own rows, limited by the A09 own-recor
]

_SEQ = itertools.count(1)
_MISSING_ID = 2_000_000_000


def _user(env, groups=()):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ACL people %d" % n,
                "login": "acl.ppl.%d@acl.test" % n,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def _target(env, model):
    """An existing row when there is one, else an id no row has: the ACL is
    checked before the row is looked up, so either proves the refusal."""
    rec = env[model].sudo().with_context(active_test=False).search([], limit=1)
    return env[model].browse(rec.id or _MISSING_ID)


@pytest.fixture
def plain(odoo_env):
    user = _user(odoo_env)
    baseline = set(odoo_env.ref("base.group_user").all_implied_ids.ids)
    assert set(user.all_group_ids.ids) <= baseline, "the plain employee must hold nothing else"
    return user


def _acl_refuses(model, right):
    if model is None:
        return False
    try:
        model.check_access(right)
    except AccessError:
        return True
    return False


def _refused(call, model=None, right=None):
    """True when the ORM refuses the call on access rights. A model whose
    override raises a business error, or returns early, before the ORM's
    access check (a create that validates first, an empty write) is then
    asked the same question by the ORM's own check_access(right). The
    savepoint keeps the transaction usable either way."""
    try:
        with _CR[0].savepoint():
            call()
    except AccessError:
        return True
    except Exception:  # a business refusal raised before the ACL check
        return _acl_refuses(model, right)
    return _acl_refuses(model, right)


_CR = [None]


@pytest.fixture(autouse=True)
def _cursor(odoo_env):
    _CR[0] = odoo_env.cr
    yield
    _CR[0] = None


def test_plain_employee_cannot_change_any_register(odoo_env, plain):
    """create / write / unlink as a basic employee: refused on every register."""
    allowed = []
    for model, _plain_reads, _perms, _role in CASES:
        Model = odoo_env[model].with_user(plain)
        target = _target(odoo_env, model).with_user(plain)
        for op, call in (
            ("create", lambda M=Model: M.create({})),
            ("write", lambda t=target: t.write({})),
            ("unlink", lambda t=target: t.unlink()),
        ):
            if not _refused(call, Model, op):
                allowed.append("%s.%s" % (model, op))
    assert not allowed, "a plain employee may still change: %s" % ", ".join(allowed)


def test_plain_employee_read_scope(odoo_env, plain):
    """Read: refused on a sensitive register, kept (for the next wave) on the rest."""
    wrong = []
    for model, plain_reads, _perms, _role in CASES:
        Model = odoo_env[model].with_user(plain)
        refused = _refused(lambda M=Model: M.search([], limit=1))
        if refused == plain_reads:
            wrong.append("%s (%s)" % (model, "refused" if refused else "readable"))
    assert not wrong, "read scope wrong for a plain employee: %s" % ", ".join(wrong)


def test_role_holders_still_work_their_registers(odoo_env):
    """One holder of a role that works each register still reads it, and
    creates / writes it where the role writes."""
    holders, failed = {}, []
    for model, _plain_reads, perms, role in CASES:
        holder = holders.get(role) or holders.setdefault(role, _user(odoo_env, [role]))
        Model = odoo_env[model].with_user(holder)
        rights = ["read"] + [
            r for r, p in zip(("write", "create"), perms[1:3], strict=False) if p == "1"
        ]
        if _refused(lambda M=Model: M.search([], limit=1)):
            failed.append("%s read (%s)" % (model, role))
        for right in rights:
            if _refused(lambda M=Model, r=right: M.check_access(r)):
                failed.append("%s %s (%s)" % (model, right, role))
    assert not failed, "role holders lost access: %s" % ", ".join(failed)


def test_self_service_rows_kept(odoo_env, plain):
    """The self-service rows a basic employee keeps (each one row-limited by
    an own-record rule)."""
    lost = []
    for model, rights in KEPT:
        Model = odoo_env[model].with_user(plain)
        for right in rights:
            if _refused(lambda M=Model, r=right: M.check_access(r)):
                lost.append("%s %s" % (model, right))
    assert not lost, "self-service lost: %s" % ", ".join(lost)


# ---------------------------------------------------------------------------
# Lead request (people journey, 1 Dec): an employee could still edit the text
# of their own APPROVED leave and overtime request. Self-service write is for
# a draft only; HR / attendance roles and the workflow actions still change it.
def _own_employee(env, user):
    return env["hr.employee"].create({"name": "ACL people %s" % user.login, "user_id": user.id})


def test_own_approved_leave_is_not_edited_by_the_employee(odoo_env, plain):
    from datetime import date, timedelta

    from odoo.exceptions import UserError

    env = odoo_env
    emp = _own_employee(env, plain)
    leave_type = env["fix.leave.type"].search([], limit=1)
    assert leave_type, "the test database has a leave type"
    start = date.today() + timedelta(days=60)
    leave = env["fix.leave.request"].create(
        {
            "employee_id": emp.id,
            "leave_type_id": leave_type.id,
            "date_from": start,
            "date_to": start,
        }
    )
    text = next(
        n
        for n in ("reason", "description", "notes", "name")
        if n in leave._fields and leave._fields[n].type in ("char", "text")
    )
    leave.with_user(plain).write({text: "draft edit by the employee"})  # draft: self-service
    leave._guarded().write({"state": "approved"})
    with pytest.raises(UserError, match="only while it is a draft"):
        leave.with_user(plain).write({text: "rewritten after approval"})
    hr = _user(env, ["hr.group_hr_manager"])
    leave.with_user(hr).write({text: "HR note after approval"})


def test_own_approved_overtime_is_not_edited_by_the_employee(odoo_env, plain):
    from datetime import date, timedelta

    from odoo.exceptions import UserError

    env = odoo_env
    emp = _own_employee(env, plain)
    req = env["fix.overtime.request"].create(
        {
            "employee_id": emp.id,
            "date": date.today() - timedelta(days=1),
            "hours": 1.0,
            "reason": "rush job",
        }
    )
    req.with_user(plain).write({"reason": "rush job (draft edit)"})
    req._guarded().write({"state": "approved", "approved_hours": 1.0})
    with pytest.raises(UserError, match="changed only in draft"):
        req.with_user(plain).write({"reason": "rewritten after approval"})
    supervisor = _user(env, ["cd_attendance.group_attendance_supervisor"])
    req.with_user(supervisor).write({"reason": "supervisor note"})
