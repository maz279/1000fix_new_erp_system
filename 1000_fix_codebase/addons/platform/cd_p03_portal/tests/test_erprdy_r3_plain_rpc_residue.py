# ERP readiness round-3 journeys (2 Dec 2026), D5 (P2, owner decision 2).
#
# A plain employee still read through JSON-RPC: every access request (also
# wrote / created), the SoD tests, the event outbox and its consumers and
# deliveries (payloads with amounts, employee names and e-mails), the DOFA
# ladders and thresholds, the MDM duplicate pairs, the risk register and the
# GRC SoD rules / authority register; and created draft QMS checklists.
# Those reads now belong to the roles that work them; the genuine reference
# lists stay readable by everyone.
import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

CLOSED = (
    "fix.sod.test",
    "fix.event.outbox",
    "fix.event.consumer",
    "fix.event.consumer.delivery",
    "fix.dofa.ladder",
    "fix.dofa.threshold",
    "fix.mdm.duplicate",
    "fix.risk.register",
    "fix.grc.sod.rule",
    "fix.grc.authority",
)
REFERENCE = ("fix.role", "fix.sod.control", "hr.employee")


def _user(env, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 D5 %d" % n,
                "login": "r3.d5.%d@rpc.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )


def test_a_plain_employee_reads_none_of_the_role_registers(odoo_env):
    plain = _user(odoo_env)
    for model in CLOSED:
        with pytest.raises(AccessError):
            odoo_env[model].with_user(plain).check_access("read")
    with pytest.raises(AccessError):
        odoo_env["fix.qms.checklist"].with_user(plain).check_access("create")
    for model in REFERENCE:
        odoo_env[model].with_user(plain).check_access("read")


def test_access_requests_are_read_by_their_requester_and_the_approvers(odoo_env):
    env = odoo_env
    asker, other = _user(env), _user(env)
    approver = _user(env, "cd_rbac_ext.group_access_approver")
    role = env["fix.role"].sudo().search([], limit=1)
    assert role, "the test database carries the role catalogue"
    mine = (
        env["fix.access.request"]
        .with_user(asker)
        .create({"user_id": asker.id, "role_id": role.id, "reason": "R3 D5 probe"})
    )
    theirs = (
        env["fix.access.request"]
        .with_user(other)
        .create({"user_id": other.id, "role_id": role.id, "reason": "R3 D5 probe"})
    )
    Req = env["fix.access.request"]
    ids = (mine | theirs).ids
    assert Req.with_user(asker).search([("id", "in", ids)]) == mine
    with pytest.raises(AccessError):
        theirs.with_user(asker).read(["user_id"])
    assert Req.with_user(approver).search_count([("id", "in", ids)]) == 2


@pytest.mark.parametrize(
    "role",
    [
        "cd_entity_config.group_dofa_tier_1",
        "account.group_account_manager",
        "cd_rbac_ext.group_security_officer",
        "cd_grc.group_grc_officer",
        "cd_party_master.group_party_data_steward",
        "cd_service_order.group_so_qc_inspector",
    ],
)
def test_the_roles_keep_their_reads(odoo_env, role):
    user = _user(odoo_env, role)
    wanted = {
        "cd_entity_config.group_dofa_tier_1": ("fix.dofa.ladder", "fix.dofa.threshold"),
        "account.group_account_manager": ("fix.dofa.ladder", "fix.dofa.threshold"),
        "cd_rbac_ext.group_security_officer": ("fix.sod.test",),
        "cd_grc.group_grc_officer": ("fix.risk.register", "fix.grc.sod.rule", "fix.grc.authority"),
        "cd_party_master.group_party_data_steward": ("fix.mdm.duplicate",),
        "cd_service_order.group_so_qc_inspector": ("fix.qms.checklist",),
    }[role]
    for model in wanted:
        odoo_env[model].with_user(user).check_access("read")
    if role == "cd_service_order.group_so_qc_inspector":
        odoo_env["fix.qms.checklist"].with_user(user).check_access("create")
