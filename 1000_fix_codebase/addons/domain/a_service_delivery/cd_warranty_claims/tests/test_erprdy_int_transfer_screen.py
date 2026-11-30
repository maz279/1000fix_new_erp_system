# ERP readiness integration (30 Nov 2026), item 4: the M09 transfer screen
# offered "Approve Transfer", a direct press on a model the engine now routes
# (owner decision 4), so the button only ever answered with a refusal. The
# screen now offers Request / Recall through /p03/model/action; the decision is
# taken from a second Warranty Officer's M63 inbox, never by the recorder.
from types import SimpleNamespace

from odoo.addons.cd_workflow_engine.tests.approval_helpers import approve_via_inbox, assigned


def _action(env, user, model, ids, method, **kwargs):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g

    fn = getattr(
        g.P03GenericApiController.model_action,
        "original_endpoint",
        g.P03GenericApiController.model_action,
    )
    old = getattr(g, "request", None)
    g.request = SimpleNamespace(env=env(user=user.id))
    try:
        return fn(g.P03GenericApiController(), model=model, ids=ids, method=method, kwargs=kwargs)
    finally:
        g.request = old


def test_the_transfer_screen_requests_and_recalls_and_never_approves(wc):
    env = wc.env
    stranger = env["res.partner"].create({"name": "Screen Second Owner"})
    tr = (
        env["fix.warranty.transfer"]
        .with_user(wc.officer)
        .create(
            {
                "name": "TR-SCREEN",
                "warranty_id": wc.warranty.id,
                "effective_date": wc.today,
                "from_partner_id": wc.customer.id,
                "to_partner_id": stranger.id,
            }
        )
    )
    assert tr.approval_state == "pending"
    # a direct Approve is not offered on the screen any more, to anyone
    for who in (wc.officer, wc.officer2):
        res = _action(env, who, "fix.warranty.transfer", tr.ids, "action_approve")
        assert res["success"] is False and "not available" in res["error"]
    assert tr.state == "draft"
    # the recorder recalls the routed request, then asks again
    res = _action(env, wc.officer, "fix.warranty.transfer", tr.ids, "action_recall_approval")
    assert res["success"], res
    assert tr.approval_state != "pending"
    res = _action(
        env,
        wc.officer,
        "fix.warranty.transfer",
        tr.ids,
        "action_request_approval",
        justification="buyer's receipt attached",
    )
    assert res["success"], res
    assert tr.approval_state == "pending" and wc.officer not in assigned(tr)
    approve_via_inbox(tr, wc.officer2)
    assert (tr.state, tr.approved_by_id) == ("approved", wc.officer2)
