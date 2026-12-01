"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 on counter baskets.

A user holding only base.group_user read every counter basket and its lines
(what each customer bought and paid). They are read by the cashiers and branch
managers who ring them, and by finance (read). ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)


def _user(env, tag, *groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC2 FDF %s %d" % (tag, n),
                "login": "svc2.fdf.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", ["fix.counter.basket", "fix.counter.basket.line"])
def test_counter_baskets_are_the_counters_and_finances(odoo_env, model):
    plain = _user(odoo_env, "plain")
    with pytest.raises(AccessError):
        odoo_env[model].with_user(plain).search([], limit=1)
    for group in ("cd_front_desk.group_fd_cashier", "cd_front_desk.group_fd_branch_manager"):
        user = _user(odoo_env, "counter", group)
        odoo_env[model].with_user(user).check_access("read")
        odoo_env[model].with_user(user).check_access("create")
    finance = _user(odoo_env, "finance", "account.group_account_invoice")
    odoo_env[model].with_user(finance).check_access("read")
    with pytest.raises(AccessError):
        odoo_env[model].with_user(finance).check_access("write")
