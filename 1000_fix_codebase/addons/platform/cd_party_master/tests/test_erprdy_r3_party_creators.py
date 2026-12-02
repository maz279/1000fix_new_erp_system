# ERP readiness round-3 journeys (2 Dec 2026), CX3-3 (P2, role composition).
#
# The roles that register parties - the contact-centre agent, the front desk
# (Workspace: Service Intake), the party desk (Workspace: Party Master) and
# the party data steward - did not carry Contact Creation
# (base.group_partner_manager), so a holder of only the role was refused
# "You are not allowed to create 'Contact' (res.partner) records". The role
# alone now works; a plain employee still creates no party.
import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

CREATORS = (
    "cd_contact_centre.group_cc_agent",
    "cd_rbac_ext.group_ws_front_desk",
    "cd_rbac_ext.group_ws_party_master",
    "cd_party_master.group_party_data_steward",
)


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 party creator %d" % n,
                "login": "r3.party.creator.%d@party.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.mark.parametrize("role", CREATORS)
def test_the_role_alone_registers_a_party(odoo_env, role):
    user = _user(odoo_env, role)
    assert user.has_group("base.group_partner_manager")
    party = (
        odoo_env["res.partner"]
        .with_user(user)
        .create({"name": "R3 walk-in %d" % next(_SEQ), "phone": "0171%07d" % next(_SEQ)})
    )
    assert party.exists()


def test_a_plain_employee_registers_no_party(odoo_env):
    user = _user(odoo_env)
    assert not user.has_group("base.group_partner_manager")
    with pytest.raises(AccessError):
        odoo_env["res.partner"].with_user(user).create({"name": "R3 plain party"})
