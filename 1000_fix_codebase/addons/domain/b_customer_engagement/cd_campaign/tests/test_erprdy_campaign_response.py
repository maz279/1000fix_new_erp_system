# ruff: noqa: F811 - pytest fixtures imported from the suite that defines them
# ERP readiness wave (30 Nov 2026), stream cx, D12: a campaign response is
# attributed to a named party only when that party was a consented recipient
# of the campaign, or holds a granted marketing consent for its channel now.
# Recorded by a marketing user (not the superuser); rolled back per test.
import pytest
from odoo.addons.cd_campaign.tests.test_campaign_live import (  # noqa: F401
    _campaign,
    _consent,
    env,
)
from odoo.exceptions import UserError


@pytest.fixture
def marketer(env):
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "D12 Marketer",
                "login": "d12-marketer@erprdy.invalid",
                "group_ids": [
                    (
                        6,
                        0,
                        [
                            env.ref("base.group_user").id,
                            env.ref("cd_campaign.group_marketing_manager").id,
                        ],
                    )
                ],
            }
        )
    )


def test_d12_non_recipient_without_consent_is_refused(env, marketer):
    campaign = _campaign(env, channel="email", budget=1000.0)
    recipient, stranger, opted = (
        env["res.partner"].create({"name": "D12 %s" % n})
        for n in ("Recipient", "Stranger", "Opted")
    )
    campaign._guarded().write({"recipient_ids": [(6, 0, recipient.ids)]})
    _consent(env, opted, "email")
    Response = env["fix.campaign.response"].with_user(marketer)
    with pytest.raises(UserError, match="not a recipient"), env.cr.savepoint():
        Response.create(
            {"campaign_id": campaign.id, "partner_id": stranger.id, "response_type": "click"}
        )
    # a recipient, a consenting party, and an anonymous response are attributed
    Response.create(
        {"campaign_id": campaign.id, "partner_id": recipient.id, "response_type": "click"}
    )
    Response.create({"campaign_id": campaign.id, "partner_id": opted.id, "response_type": "form"})
    Response.create({"campaign_id": campaign.id, "response_type": "call"})
    assert campaign.response_count == 3
    assert stranger not in campaign.response_ids.mapped("partner_id")
