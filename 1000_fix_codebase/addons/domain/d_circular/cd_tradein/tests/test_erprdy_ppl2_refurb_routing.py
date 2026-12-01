# ruff: noqa: F811 - the shared pytest fixture is imported by name and taken as an argument
# ERP readiness round 2 (1 Dec 2026), owner decision 4: a refurbished-unit
# markdown and a typed refurbishment step cost are decided from the M63
# inbox (a pricing manager / a refurbishment supervisor who did not ask for
# it). The direct press is refused, the maker is never routed and is refused
# if a task reaches him, an inbox rejection rejects, a recall withdraws.
import pytest
from odoo.addons.cd_tradein.tests.test_a05_erp_m14 import (  # noqa: F401
    finish_steps,
    listed,
    paid,
    refurbishing,
    w,
)
from odoo.addons.cd_workflow_engine.tests.approval_helpers import (
    approve_via_inbox,
    assigned,
    inbox_task,
)
from odoo.exceptions import UserError


def _markdown(w, price=11500.0):
    rec = listed(w)
    md = (
        w.env["fix.refurb.markdown"]
        .with_user(w.pricer)
        .create({"tradein_id": rec.id, "new_price": price, "reason": "Aged 180 days"})
    )
    md.with_user(w.pricer).action_request()
    return rec, md


def test_a_markdown_is_rejected_from_the_inbox_and_recalled_by_its_asker(w):
    rec, md = _markdown(w)
    assert md.approval_state == "pending" and md.state == "pending"
    assert md.approval_request_id.amount == pytest.approx(md.current_price - 11500.0)
    price = rec.listing_price
    inbox_task(md, w.pricer2).with_user(w.pricer2).action_reject(comment="Not aged enough")
    md.invalidate_recordset()
    assert (md.state, md.approval_state) == ("rejected", "rejected")
    assert rec.listing_price == price
    # asked again, then recalled: back to draft, nothing awaits a decision
    md.with_user(w.pricer).action_request()
    assert md.approval_state == "pending"
    md.with_user(w.pricer).action_recall_approval()
    assert (md.state, md.approval_state) == ("draft", "none")


def test_a_typed_step_cost_is_never_decided_by_who_typed_it(w):
    rec = paid(w)
    refurbishing(w, rec)
    step = rec.refurbishment_ids.filtered(lambda s: s.state == "pending")[:1]
    step.with_user(w.tech).write({"parts_cost": 900.0})
    finish_steps(w, rec)
    w.supervisor.group_ids |= w.env.ref("base.group_user")
    with pytest.raises(UserError, match="approver's inbox"), w.env.cr.savepoint():
        step.with_user(w.supervisor).action_approve_cost()
    step.with_user(w.tech).action_request_approval()
    assert step.approval_request_id.amount == 900.0
    assert w.tech not in assigned(step) and w.supervisor in assigned(step)
    # a task forged to the typer is refused at the decision
    step.approval_request_id.sudo()._open_tasks([(w.tech, None)])
    with pytest.raises(UserError), w.env.cr.savepoint():
        inbox_task(step, w.tech).with_user(w.tech).action_approve()
    approve_via_inbox(step, w.supervisor)
    assert step.cost_approved_by_id == w.supervisor
    assert rec.steps_cost == 900.0
    with pytest.raises(UserError, match="needs no approval"), w.env.cr.savepoint():
        step.with_user(w.tech).action_request_approval()
