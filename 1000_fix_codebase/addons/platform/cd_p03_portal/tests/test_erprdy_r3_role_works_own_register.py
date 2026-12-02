# ERP readiness round-3 journeys (2 Dec 2026), D3 (P1 over-grant).
#
# p03_read_scope decided "works the register" by AREA: one read row anywhere
# in an area made a role work every register of it. Field service users
# (124 real) ran the M19 Partner Ledger and read the GL take-on registers;
# DOFA tier-1 holders and branch managers listed the access requests and SoD
# tests of A12. A role works a register when one of its groups reads THAT
# model (or is a role of the addon defining it); a register the baseline
# itself reads (a reference list) is still worked by the roles of its area.
import itertools

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope

_SEQ = itertools.count(1)


def _env(odoo_env, *xmlids):
    n = next(_SEQ)
    groups = [odoo_env.ref("base.group_user").id] + [odoo_env.ref(x).id for x in xmlids]
    user = (
        odoo_env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 D3 %d" % n,
                "login": "r3.d3.%d@scope.test" % n,
                "group_ids": [(6, 0, groups)],
            }
        )
    )
    return odoo_env(user=user.id)


def test_a_field_technician_works_field_orders_not_the_general_ledger(odoo_env):
    env = _env(odoo_env, "cd_field_service.group_fix_field_service_user")
    assert read_scope.works_model(env, "fix.field.order")
    assert not read_scope.works_model(env, "fix.ledger.takeon.batch")
    assert not read_scope.works_model(env, "fix.legacy.ledger.line")
    assert not read_scope.works_module(env, "M19")
    assert read_scope.works_module(env, "M02")


@pytest.mark.parametrize(
    "role", ["cd_entity_config.group_dofa_tier_1", "cd_front_desk.group_fd_branch_manager"]
)
def test_an_approver_does_not_work_the_access_registers(odoo_env, role):
    env = _env(odoo_env, role)
    for model in ("fix.role.assignment",):
        assert not read_scope.works_model(env, model), model


def test_the_roles_that_read_a_register_still_work_it(odoo_env):
    env = _env(odoo_env, "cd_rbac_ext.group_security_officer")
    assert read_scope.works_model(env, "fix.sod.test")
    fin = _env(odoo_env, "account.group_account_user")
    assert read_scope.works_module(fin, "M19")
