# ERP readiness fix wave (30 Nov 2026), stream svc - M01 x M31.
#
# D5 (owner decision 1)  the front desk cancelled an order in repair and the
#     cascade cancelled the workshop job and returned its parts as the
#     superuser. Now: once the workshop job has started only a Workshop
#     Supervisor or a Branch Manager cancels, with a written reason, and the
#     job is cancelled with the canceller's own authority.
# D6  the order screen's Create Workshop Job failed for the front desk (R-08)
#     with an AccessError; the hand-off now creates the DRAFT job for the
#     workshop supervisor to route, without giving the front desk workshop
#     rights.
#
# Role users are created here; `odoo_env` rolls everything back.
# ruff: noqa: F811  (fixtures are imported and used as parameters)
import pytest
from odoo.addons.cd_workshop.tests.test_a02_p0_m31 import (  # noqa: F401
    _set_order_state,
    _user,
    call,
    m31,
)
from odoo.exceptions import AccessError, UserError

FRONT_DESK = "cd_front_desk.group_fd_queue_agent"
BRANCH_MANAGER = "cd_entity_config.group_dofa_tier_2"


def _set_job_state(job, state):
    """Test setup only: the bench work M31 tests elsewhere."""
    job.env.cr.execute("UPDATE fix_workshop_job SET state=%s WHERE id=%s", (state, job.id))
    job.invalidate_recordset(["state"])


@pytest.fixture
def svc(m31):
    env = m31.env
    m31.fd, _ = _user(env, "frontdesk", [env.ref(FRONT_DESK)])
    # the branch manager role (R-06): DOFA tier 2 and the M04 branch manager,
    # which works the branch's service orders (N1, owner decision 2)
    m31.bm, _ = _user(
        env,
        "branchmgr",
        [env.ref(BRANCH_MANAGER), env.ref("cd_front_desk.group_fd_branch_manager")],
    )
    return m31


def _in_repair(svc):
    order = svc.order("in_repair")
    job = svc.job(so=order)
    _set_job_state(job, "in_repair")
    return order, job


# ------------------------------------------------------------------ D5
def test_d5_front_desk_cannot_cancel_an_order_whose_repair_started(svc):
    order, job = _in_repair(svc)
    with pytest.raises(UserError, match="only a Workshop Supervisor or a Branch Manager"):
        order.with_user(svc.fd).action_cancel(reason_code="customer_declined", note="changed mind")
    order.invalidate_recordset()
    job.invalidate_recordset()
    assert order.state == "in_repair" and job.state == "in_repair"


def test_d5_a_started_job_alone_makes_the_repair_started(svc):
    # the order is still 'approved' but the bench has the device in diagnosis
    order = svc.order("approved")
    job = svc.job(so=order)
    _set_job_state(job, "diagnostic")
    with pytest.raises(UserError, match="only a Workshop Supervisor or a Branch Manager"):
        order.with_user(svc.fd).action_cancel(reason_code="customer_declined", note="no")


def test_d5_the_reason_is_mandatory_once_the_repair_started(svc):
    order, _job = _in_repair(svc)
    with pytest.raises(UserError, match="write why"):
        order.with_user(svc.supv).action_cancel(reason_code="customer_declined")


@pytest.mark.parametrize("who", ["supv", "bm"])
def test_d5_supervisor_or_branch_manager_cancels_with_their_own_authority(svc, who):
    order, job = _in_repair(svc)
    canceller = getattr(svc, who)
    order.with_user(canceller).action_cancel(
        reason_code="customer_declined", note="customer withdrew the device"
    )
    order.invalidate_recordset()
    job.invalidate_recordset()
    assert order.state == "cancelled"
    assert job.state == "cancelled"
    assert job.cancelled_by_id == canceller
    assert "customer withdrew the device" in (job.cancel_reason or "")


def test_d5_the_job_cascade_checks_the_cancellers_authority(svc):
    """The cascade calls the job's cancel as the canceller: a user without the
    workshop authority is refused there too (it was a blind superuser call)."""
    _order, job = _in_repair(svc)
    with pytest.raises(UserError, match="Cancelling a workshop job"):
        job.with_user(svc.fd).action_cancel(reason="cascade as the front desk")
    job.invalidate_recordset()
    assert job.state == "in_repair"


def test_d5_front_desk_still_cancels_before_the_job_starts(svc):
    order = svc.order("approved")
    job = svc.job(so=order)
    assert job.state in ("draft", "intake")
    order.with_user(svc.fd).action_cancel(reason_code="customer_declined")
    order.invalidate_recordset()
    job.invalidate_recordset()
    assert order.state == "cancelled" and job.state == "cancelled"


# ------------------------------------------------------------------ D6
def test_d6_front_desk_hands_the_order_to_the_workshop_from_the_screen(svc, call):
    env = svc.env
    order = svc.order("approved")
    # the hand-off button: the real /p03/model/action handler, as the front desk
    res = call(
        env(user=svc.fd),
        "model_action",
        model="fix.service.order",
        ids=[order.id],
        method="action_create_workshop_job",
    )
    assert res.get("success", True) and "error" not in res, res
    job = env["fix.workshop.job"].search([("order_id", "=", order.id)])
    assert len(job) == 1
    assert job.state == "draft" and job.repair_level == "l1"
    assert job.create_uid == svc.fd
    # a second press does not create a second live job
    with pytest.raises(UserError, match="already has a live workshop job"):
        order.with_user(svc.fd).action_create_workshop_job()


def test_d6_the_hand_off_grants_the_front_desk_no_workshop_powers(svc):
    env = svc.env
    order = svc.order("approved")
    # an L3 routing asked by the front desk is the supervisor's decision: L1
    jobs = order.with_user(svc.fd).action_create_workshop_job(repair_level="l3")
    job = env["fix.workshop.job"].browse(jobs.ids)
    assert job.repair_level == "l1"
    with pytest.raises(AccessError), env.cr.savepoint():
        env["fix.workshop.job"].with_user(svc.fd).create(
            {"workshop_id": svc.workshop.id, "fault_description": "direct", "order_id": order.id}
        )
    with pytest.raises((UserError, AccessError)), env.cr.savepoint():
        job.with_user(svc.fd).action_cancel(reason="not mine")


def test_d6_a_user_with_no_hand_off_role_is_refused(svc):
    order = svc.order("approved")
    with pytest.raises(UserError, match="front desk, service supervisor or workshop role"):
        order.with_user(svc.plain).action_create_workshop_job()
