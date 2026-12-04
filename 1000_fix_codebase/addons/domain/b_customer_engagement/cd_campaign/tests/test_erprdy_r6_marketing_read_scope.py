"""ERP readiness round 6 (CX4 residue, P3): any employee read the campaign
journeys and their steps, triggers, ads and the segment criteria (the
cd_campaign / cd_party_master base.group_user rows). They are marketing's
registers now: the marketing officer and manager read and work them, the
party desk reads the segments, the administrator reads everything (D6), and
a basic employee reads none.
"""

import itertools

import pytest

_SEQ = itertools.count(1)
MODELS = (
    "fix.campaign.journey",
    "fix.campaign.journey.step",
    "fix.campaign.trigger",
    "fix.campaign.ad",
    "fix.segment",
)


def _user(env, *xmlids):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 Marketing %d" % n,
                "login": "r6.mkt.%d@r6.test" % n,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", MODELS)
def test_a_basic_employee_reads_no_marketing_register(odoo_env, model):
    env = odoo_env
    plain = _user(env)
    assert not env[model].with_user(plain).has_access("read")


@pytest.mark.parametrize("model", MODELS)
def test_the_marketing_officer_and_the_administrator_read_them(odoo_env, model):
    env = odoo_env
    for user in (
        _user(env, "cd_campaign.group_marketing_officer"),
        _user(env, "base.group_system"),
    ):
        assert env[model].with_user(user).has_access("read")


def test_the_party_desk_reads_the_segments(odoo_env):
    env = odoo_env
    desk = _user(env, "cd_rbac_ext.group_ws_party_master")
    assert env["fix.segment"].with_user(desk).has_access("read")
