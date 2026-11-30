# ERP readiness wave (30 Nov 2026), owner decision 2: a driver's traffic fines
# are read by the fleet officers and DOFA approvers who work them, not by every
# employee.
import pytest
from odoo.exceptions import AccessError


def _user(env, login, groups=()):
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ERPRDY VEH %s" % login,
                "login": "erprdy.veh.%s@test.local" % login,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def test_a_plain_employee_reads_no_penalty_and_the_fleet_officer_does(odoo_env):
    Penalty = odoo_env["fix.vehicle.penalty"]
    with pytest.raises(AccessError):
        Penalty.with_user(_user(odoo_env, "plain")).check_access("read")
    Penalty.with_user(_user(odoo_env, "fleet", ["fleet.fleet_group_user"])).check_access("read")
