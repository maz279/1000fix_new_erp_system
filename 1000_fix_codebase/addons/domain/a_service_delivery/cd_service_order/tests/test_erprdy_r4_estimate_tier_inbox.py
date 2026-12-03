"""ERP readiness round 4 (3 Dec 2026), approver edit rights - the estimate.

An estimate discount above the agent's band is a DOFA decision routed to the
tier holder of its band (the M11 ladder). Round 3 gave the DOFA tier groups
write on fix.estimate so that holder could stamp the approval from the M63
inbox; every tier holder could then edit any estimate. The tier groups now
read it only, and the routed tier holder's inbox decision applies under the
engine's authority (fix.approvable.mixin _approval_engine_env). The DOFA
stamp is written by fix.dofa.mixin as the approver, without sudo of its own,
so this is the path that needs the engine.
"""

from __future__ import annotations

import pytest
from odoo.addons.cd_service_order.tests.test_e3_discount_ladder import (  # noqa: F401
    _discounted,
    ladder,
)
from odoo.addons.cd_service_order.tests.test_service_order_models import (  # noqa: F401
    base,
)
from odoo.exceptions import AccessError, UserError

TIER3 = "cd_entity_config.group_dofa_tier_3"


def _director(env, login):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R4 Estimate Director %s" % login,
                "login": login,
                "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref(TIER3).id])],
            }
        )
    )


def _routed_estimate(base, director):  # noqa: F811
    est = _discounted(base, 25.0)
    assert est._dofa_current_tier() == "tier_3"
    est.write({"dofa_justification": "Corporate account, three devices in one job"})
    est.action_request_approval(justification="corporate discount")
    req = est.approval_request_id
    assert req.tier == "tier_3", req.tier
    task = req.task_ids.filtered(lambda t: t.assigned_user_id == director)
    assert task, req.task_ids.mapped("assigned_user_id.name")
    return est, req, task


def test_r4_the_routed_tier_holder_stamps_the_discount_from_the_inbox(base, ladder):  # noqa: F811
    director = _director(base.env, "r4.est.director@so.test")
    est, req, task = _routed_estimate(base, director)
    task.with_user(director).action_approve(comment="within tier 3")
    assert req.state == "approved"
    assert est.dofa_approved and est.dofa_approved_by == director
    assert est.dofa_approved_tier == "tier_3"


def test_r4_the_tier_holder_cannot_edit_the_estimate_directly(base, ladder):  # noqa: F811
    director = _director(base.env, "r4.est.director2@so.test")
    est, _req, _task = _routed_estimate(base, director)
    with pytest.raises(AccessError), base.env.cr.savepoint():
        est.with_user(director).write({"dofa_justification": "edited by the director"})
    # nor may the tier holder press the approve button outside the inbox
    with pytest.raises((AccessError, UserError)), base.env.cr.savepoint():
        est.with_user(director).action_dofa_approve()
    assert not est.dofa_approved
    assert est.dofa_justification != "edited by the director"
