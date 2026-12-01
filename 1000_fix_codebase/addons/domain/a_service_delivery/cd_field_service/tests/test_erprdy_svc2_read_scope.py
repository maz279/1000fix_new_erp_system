"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2: the field
technician works the M01 order of an on-site job.

The M01 registers left base.group_user (a plain employee is refused them,
cd_service_order/tests/test_erprdy_svc2_read_scope.py); the field-service
roles carry them as the base row did, so an on-site job keeps its order,
estimate, QC checklist and parts. ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
REGISTERS = (
    "fix.service.order",
    "fix.work.order",
    "fix.work.order.part",
    "fix.estimate",
    "fix.estimate.line",
    "fix.qc.checklist",
    "fix.qc.item",
)


def _user(env, tag, *groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC2 FS %s %d" % (tag, n),
                "login": "svc2.fs.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", REGISTERS)
def test_the_field_roles_work_the_order_a_plain_employee_cannot_read(odoo_env, model):
    for group in (
        "cd_field_service.group_fix_field_service_user",
        "cd_field_service.group_fix_field_service_manager",
    ):
        user = _user(odoo_env, "field", group)
        for operation in ("read", "write", "create"):
            odoo_env[model].with_user(user).check_access(operation)
    with pytest.raises(AccessError):
        odoo_env[model].with_user(_user(odoo_env, "plain")).check_access("read")
