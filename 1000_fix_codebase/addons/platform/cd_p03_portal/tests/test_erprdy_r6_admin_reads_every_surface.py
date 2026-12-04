"""ERP readiness round 6 (PLAT4-5, P3): the administrator (base.group_system)
was refused on 39 screens - all 14 M18 e-waste registers, fix.sod.test (the
M29 / M60 SoD results report and its exports) and the M34 throttle - because
rounds 4 and 5 moved each register's base.group_user row to its roles and
some modules never added the D6 "admins read every register" row.

Owner decision D6: an administrator reads every register. Asserted for every
model a P03 workspace surface serves.
"""

from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api


def test_an_administrator_reads_every_model_a_p03_surface_serves(odoo_env):
    env = odoo_env
    admin = env.ref("base.user_admin")
    assert admin.has_group("base.group_system")
    refused = sorted(
        model
        for model in api.SURFACES
        if model in env
        and not env[model]._abstract
        and not env[model]._transient
        and not env[model].with_user(admin).has_access("read")
    )
    assert not refused, "the administrator cannot read: " + ", ".join(refused)
