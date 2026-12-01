# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - finance area.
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
    ("fix.vendor.invoice", False, "1000", "account.group_account_user"),
    ("fix.vendor.invoice.line", False, "1000", "account.group_account_user"),
    ("fix.purchase.advance.application", False, "1000", "account.group_account_user"),
    ("fix.ap.lc.advance.application", False, "1000", "account.group_account_user"),
    ("fix.ap.retention", False, "1000", "account.group_account_user"),
    ("fix.ar.invoice", False, "1000", "account.group_account_user"),
    ("fix.ar.invoice.line", False, "1000", "account.group_account_user"),
    ("fix.billable.event", False, "1000", "account.group_account_user"),
    ("fix.ar.receipt", False, "1000", "account.group_account_user"),
    ("fix.ar.dispute", False, "1000", "account.group_account_user"),
    ("fix.ar.aging.snapshot", False, "1000", "account.group_account_user"),
    ("fix.ar.aging.line", False, "1000", "account.group_account_user"),
    ("fix.ar.payment.link", False, "1000", "account.group_account_user"),
    ("fix.ar.dunning.policy", False, "1000", "account.group_account_user"),
    ("fix.ar.collection.case", False, "1000", "account.group_account_user"),
    ("fix.ar.promise", False, "1000", "account.group_account_user"),
    ("fix.ar.payment.plan", False, "1000", "account.group_account_user"),
    ("fix.ar.payment.plan.line", False, "1000", "account.group_account_user"),
    ("fix.ar.invoice.delivery", False, "1000", "account.group_account_user"),
    ("fix.ar.statement", False, "1000", "account.group_account_user"),
    ("fix.ar.deposit", False, "1000", "account.group_account_user"),
    ("fix.ar.refund", False, "1000", "account.group_account_user"),
    ("fix.ar.unbilled.exception", False, "1000", "account.group_account_user"),
    ("fix.credit.limit.change", False, "1110", "account.group_account_user"),
    ("fix.payment.execution", False, "1000", "account.group_account_user"),
    ("fix.commission.ledger", False, "1000", "account.group_account_user"),
    ("fix.seller.statement", False, "1000", "account.group_account_user"),
    ("fix.entity.jurisdiction", False, "1000", "account.group_account_user"),
    ("fix.jurisdiction.residency.rule", False, "1000", "account.group_account_user"),
    ("fix.country.onboarding", False, "1000", "account.group_account_user"),
    ("fix.translation.entry", False, "1000", "account.group_account_user"),
    ("fix.rendering.verification", False, "1000", "account.group_account_user"),
]

KEPT = [
    # (model, rights a plain employee keeps: self-service, own-record rule)
    (
        "fix.expense.claim",
        ("read", "write", "create"),
    ),  # own expense claim self-service: the employee files and reads
    (
        "fix.expense.claim.line",
        ("read", "write", "create", "unlink"),
    ),  # own expense claim self-service: the employee files and reads
    (
        "fix.expense.grade",
        ("read",),
    ),  # reference list an employee's own expense claim picks from (n
    (
        "fix.expense.category",
        ("read",),
    ),  # reference list an employee's own expense claim picks from (n
    ("fix.expense.rate", ("read",)),  # reference list an employee's own expense claim picks from (n
    (
        "fix.expense.policy",
        ("read",),
    ),  # reference list an employee's own expense claim picks from (n
    (
        "fix.employee.advance",
        ("read",),
    ),  # own advance read (self-service): ir.rule 'own advances' limi
    (
        "fix.payment.method",
        ("read",),
    ),  # public list of accepted payment methods (cash, bKash, card)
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
                "name": "ACL finance %d" % n,
                "login": "acl.fin.%d@acl.test" % n,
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
