# ERP readiness wave (30 Nov 2026), owner decision 4: every finance approve
# button goes through the M63 approval engine. These tests call the real
# methods: a direct Approve is refused, the request reaches the holders of the
# coded group but never the maker, the inbox decision applies the record's own
# approve method, and on money records the tier follows the amount (the CFO
# band routes only to DOFA Tier 4 holders who also hold the finance role).
import pytest
from odoo import fields
from odoo.addons.cd_gl_ext.tests.routing_helpers import (
    ACC_MGR,
    ACC_USER,
    DOFA_T4,
    assert_routed_models,
    assigned,
    inbox_task,
    role_user,
)
from odoo.exceptions import AccessError, UserError

pytestmark = [pytest.mark.financial]


@pytest.fixture
def u(odoo_env):
    env = odoo_env
    bdt = env.ref("base.BDT")
    if env.company.currency_id != bdt:
        env.company.sudo().write({"currency_id": bdt.id})

    class U:
        pass

    x = U()
    x.env = env
    x.acct = role_user(env, "rt_gl_acct", [ACC_USER])
    x.mgr = role_user(env, "rt_gl_mgr", [ACC_USER, ACC_MGR])
    x.mgr2 = role_user(env, "rt_gl_mgr2", [ACC_USER, ACC_MGR])
    x.cfo = role_user(env, "rt_gl_cfo", [ACC_USER, ACC_MGR, DOFA_T4])
    return x


def test_every_gl_approval_is_routed_and_refuses_a_direct_approve(u):
    assert_routed_models(u.env, "cd_gl_ext")


def _rate(u, rate=122.5):
    u.env.ref("base.USD").sudo().active = True
    entry = (
        u.env["fix.currency.rate.entry"]
        .with_user(u.acct)
        .create(
            {
                "currency_id": u.env.ref("base.USD").id,
                "rate_type": "closing",
                "rate_date": fields.Date.context_today(u.env["account.move"]),
                "rate_bdt": rate,
                "source": "bangladesh_bank",
                "source_ref": "BB circular",
            }
        )
    )
    entry.with_user(u.acct).action_submit()
    return entry


def test_an_exchange_rate_is_approved_from_the_inbox_never_by_its_maker(u):
    entry = _rate(u)
    # pressing Approve on the record is refused, even for a manager
    with pytest.raises(UserError, match="approver's inbox"):
        entry.with_user(u.mgr).action_approve()
    # nothing to request on a draft; the entrant requests on the submitted rate
    entry.with_user(u.acct).action_request_approval()
    assert entry.approval_state == "pending"
    routed = assigned(entry)
    assert u.mgr in routed and u.mgr2 in routed
    assert u.acct not in routed, "the maker received the approval"
    # a role-less holder of the Accountant group is not the Administrator
    assert not inbox_task(entry, u.acct)
    inbox_task(entry, u.mgr).with_user(u.mgr).action_approve()
    assert entry.state == "approved" and entry.approved_by_id == u.mgr
    assert entry.approval_state == "approved"


def test_a_manager_who_entered_the_rate_gets_no_task_and_cannot_decide(u):
    u.env.ref("base.USD").sudo().active = True
    entry = (
        u.env["fix.currency.rate.entry"]
        .with_user(u.mgr)
        .create(
            {
                "currency_id": u.env.ref("base.USD").id,
                "rate_type": "spot",
                "rate_date": fields.Date.context_today(u.env["account.move"]),
                "rate_bdt": 121.0,
                "source": "bangladesh_bank",
                "source_ref": "BB",
            }
        )
    )
    entry.with_user(u.mgr).action_submit()
    entry.with_user(u.acct).action_request_approval()
    assert u.mgr not in assigned(entry)
    # even with the task in hand (forged context), the maker is refused
    task = inbox_task(entry, u.mgr2)
    with pytest.raises(UserError, match="Segregation of duties"):
        entry.with_user(u.mgr).with_context(fix_approval_task=task)._fin_check_routed_decision()


def test_a_direct_role_check_still_applies_inside_the_inbox(u):
    """A user who is handed a task but lacks the group is refused (the coded
    group, never the rule book, authorises)."""
    entry = _rate(u, rate=119.0)
    entry.with_user(u.acct).action_request_approval()
    task = inbox_task(entry, u.mgr)
    plain = role_user(u.env, "rt_gl_plain", [ACC_USER])
    with pytest.raises(AccessError):
        entry.with_user(plain).with_context(fix_approval_task=task)._fin_check_routed_decision()
