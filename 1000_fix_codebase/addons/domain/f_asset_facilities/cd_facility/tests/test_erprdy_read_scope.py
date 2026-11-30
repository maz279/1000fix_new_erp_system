# ERP readiness wave (30 Nov 2026), owner decision 2: a site's lease terms,
# landlord charges, utility accounts and project costs are read by the
# facility roles that work them, not by every employee.
import pytest
from odoo.exceptions import AccessError

MONEY = (
    "fix.site.lease",
    "fix.site.lease.event",
    "fix.site.utility.account",
    "fix.site.charge",
    "fix.site.project.cost",
)


def _user(env, login, groups=()):
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ERPRDY FAC %s" % login,
                "login": "erprdy.fac.%s@test.local" % login,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", MONEY)
def test_site_money_is_read_by_the_facility_manager_only(odoo_env, model):
    with pytest.raises(AccessError):
        odoo_env[model].with_user(_user(odoo_env, "plain")).check_access("read")
    fm = _user(odoo_env, "fm", ["cd_facility.group_facility_manager"])
    odoo_env[model].with_user(fm).check_access("read")
