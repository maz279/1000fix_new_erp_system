# ruff: noqa: F811 (the m31 fixture is imported, and named as test parameters)
"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 on the bench.

A user holding only base.group_user read every workshop job (the
"internal base" read row). A job is now read by the workshop roles that work
it, by the service-order roles whose order it repairs (front desk and service
workspaces, M01 cashier / QC / supervisor / commercial approver) and by
finance (read); the bench technician works the M01 order, estimate and QC
checklist of the job. ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.addons.cd_workshop.tests._m45_decided import calibrations_decided  # noqa: F401
from odoo.addons.cd_workshop.tests.test_a02_p0_m31 import m31  # noqa: F401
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
                "name": "SVC2 WS %s %d" % (tag, n),
                "login": "svc2.ws.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def test_a_plain_employee_is_refused_the_workshop_job(m31):
    job = m31.job()
    plain = m31.plain
    Job = m31.env["fix.workshop.job"].with_user(plain)
    for operation in ("read", "write", "create"):
        with pytest.raises(AccessError):
            Job.check_access(operation)
    with pytest.raises(AccessError):
        job.with_user(plain).read(["name", "state", "order_id"])
    with pytest.raises(AccessError):
        Job.search([("id", "=", job.id)])
    with pytest.raises(AccessError):
        job.with_user(plain).write({"diagnostic_findings": "x"})


def test_the_bench_works_the_job_and_its_order(m31):
    job = m31.job()
    for user in (m31.tech, m31.qc, m31.supv):
        assert job.with_user(user).read(["state"])
        assert job.order_id.with_user(user).read(["name", "state"])
        for model in ("fix.service.order", "fix.estimate", "fix.qc.checklist", "fix.qc.item"):
            m31.env[model].with_user(user).check_access("write")
    job.with_user(m31.tech).write({"diagnostic_findings": "flex cable torn"})


@pytest.mark.parametrize(
    "group",
    [
        "cd_rbac_ext.group_ws_front_desk",
        "cd_rbac_ext.group_ws_service_orders",
        "cd_service_order.group_so_cashier",
        "cd_service_order.group_so_qc_inspector",
        "cd_service_order.group_so_supervisor",
        "account.group_account_invoice",
    ],
)
def test_the_service_roles_read_the_job_of_their_order_but_do_not_work_it(m31, group):
    job = m31.job()
    user = _user(m31.env, "svc", group)
    assert job.with_user(user).read(["state"])
    with pytest.raises(AccessError):
        job.with_user(user).write({"diagnostic_findings": "x"})
