"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 at the front desk.

A user holding only base.group_user read every high-value cash ID check
(customer, amount, last 4 digits of the NID), every cash drawer, counter sale
and walk-in intake, and could create queue tokens and intakes. The M04
registers are now read by the front-desk roles (queue agent, cashier, branch
manager, refund approver), the service-order cashier where the counter
settles an order, and finance (read) for the money; the front-desk roles also
work the M01 service orders (cd_service_order's own rows cover the
workspaces). ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

AGENT = "cd_front_desk.group_fd_queue_agent"
CASHIER = "cd_front_desk.group_fd_cashier"
MANAGER = "cd_front_desk.group_fd_branch_manager"
REFUND = "cd_front_desk.group_fd_refund_approver"
SO_CASHIER = "cd_service_order.group_so_cashier"
WS_FRONT_DESK = "cd_rbac_ext.group_ws_front_desk"
FINANCE = "account.group_account_invoice"

FRONT_DESK_REGISTERS = (
    "fix.token.queue",
    "fix.walkin.intake",
    "fix.cash.shift",
    "fix.counter.sale",
    "fix.branch.checklist",
    "fix.branch.checklist.line",
    "fix.cash.movement",
    "fix.shift.handover",
    "fix.cash.id.check",
)


def _user(env, tag, *groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC2 FD %s %d" % (tag, n),
                "login": "svc2.fd.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", FRONT_DESK_REGISTERS)
def test_a_plain_employee_is_refused_every_front_desk_register(odoo_env, model):
    plain = _user(odoo_env, "plain")
    Model = odoo_env[model].with_user(plain)
    for operation in ("read", "write", "create"):
        with pytest.raises(AccessError):
            Model.check_access(operation)
    with pytest.raises(AccessError):
        Model.search([], limit=1)


def test_a_plain_employee_cannot_read_a_high_value_cash_id_check(odoo_env):
    plain = _user(odoo_env, "plain")
    Check = odoo_env["fix.cash.id.check"].with_user(plain)
    with pytest.raises(AccessError):
        Check.search_read([], ["partner_id", "amount", "nid_last4"])
    with pytest.raises(AccessError):
        Check.read_group([], ["amount:sum"], [])


def test_the_cash_id_check_is_the_cashiers_and_the_branch_managers(odoo_env):
    Check = odoo_env["fix.cash.id.check"]
    for groups in ((CASHIER,), (MANAGER,), (SO_CASHIER,)):
        user = _user(odoo_env, "cash", *groups)
        Check.with_user(user).check_access("read")
        Check.with_user(user).check_access("create")
        with pytest.raises(AccessError):
            Check.with_user(user).check_access("write")
    # a queue agent and finance do not read the customer's NID evidence
    for groups in ((AGENT,), (FINANCE,)):
        with pytest.raises(AccessError):
            Check.with_user(_user(odoo_env, "other", *groups)).check_access("read")


@pytest.mark.parametrize("groups", [(AGENT,), (CASHIER,), (MANAGER,), (WS_FRONT_DESK,)])
def test_the_front_desk_roles_work_the_queue_intake_and_service_orders(odoo_env, groups):
    user = _user(odoo_env, "desk", *groups)
    for model in ("fix.token.queue", "fix.walkin.intake", "fix.service.order", "fix.estimate"):
        for operation in ("read", "write", "create"):
            odoo_env[model].with_user(user).check_access(operation)


def test_the_refund_approver_reads_the_order_it_refunds(odoo_env):
    user = _user(odoo_env, "refund", REFUND)
    odoo_env["fix.service.order"].with_user(user).check_access("read")
    odoo_env["fix.counter.sale"].with_user(user).check_access("read")
    with pytest.raises(AccessError):
        odoo_env["fix.service.order"].with_user(user).check_access("write")


def test_finance_reads_the_drawer_money_only(odoo_env):
    finance = _user(odoo_env, "finance", FINANCE)
    for model in ("fix.cash.shift", "fix.counter.sale", "fix.cash.movement"):
        odoo_env[model].with_user(finance).check_access("read")
        with pytest.raises(AccessError):
            odoo_env[model].with_user(finance).check_access("write")
    with pytest.raises(AccessError):
        odoo_env["fix.token.queue"].with_user(finance).check_access("read")
