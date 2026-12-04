# ERP readiness round 5 (owner decision 2): read scope is role-based, so a
# module's KPI tiles are computed for every role that works one of its
# registers (p03_read_scope.kpis_visible) - and such a role may not read all
# of the module's registers. Round 4 found tiles that read another role's
# register as the caller and took the page down with an AccessError (M62).
#
# For every workspace module with KPI tiles and every role group that reads
# one of its area's registers: a user holding base.group_user + that one role
# who may see the tiles gets them computed without an AccessError on a
# register moved in round 5 (a tile over a register the role may not read is
# withheld, never a crash). Refusals on registers moved in earlier rounds are
# outside this round's scope and are not asserted here.
import importlib
import itertools
import re

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.addons.cd_p03_portal.models.fix_jml_event_permissions import AREAS
from odoo.exceptions import AccessError

from .test_erprdy_r5_area_read_moves import MOVED

_SEQ = itertools.count(1)
_R5_MOVED = {model for model, _role in MOVED}
_REFUSED_MODEL = re.compile(r"\((fix\.[a-z0-9_.]+)\) records")
_SKIP_GROUPS = ("base.group_user", "base.group_portal", "base.group_public", "base.group_system")


def _kpi_modules():
    out = []
    for area in AREAS:
        pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
        for code, mod in sorted(getattr(pkg, "MODULES", {}).items()):
            if callable(getattr(mod, "kpis", None)):
                out.append((code, mod))
    return out


KPI_MODULES = _kpi_modules()


def _reading_groups(env, models_):
    skip = {env.ref(x).id for x in _SKIP_GROUPS}
    rows = (
        env["ir.model.access"]
        .sudo()
        .search(
            [
                ("model_id.model", "in", sorted(models_)),
                ("perm_read", "=", True),
                ("group_id", "!=", False),
            ]
        )
    )
    outside = env.ref("base.group_portal") | env.ref("base.group_public")
    # an internal role only: a group that is (or implies) portal / public
    # cannot sit beside base.group_user
    return rows.mapped("group_id").filtered(
        lambda g: g.id not in skip and not g.share and not (g.all_implied_ids & outside)
    )


def _holder(env, group, cache):
    if group.id not in cache:
        n = next(_SEQ)
        cache[group.id] = (
            env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "R5 KPI Role %d" % n,
                    "login": "r5.kpi.role.%d@scope.test" % n,
                    "group_ids": [(6, 0, [env.ref("base.group_user").id, group.id])],
                }
            )
        )
    return cache[group.id]


@pytest.mark.parametrize("code, mod", KPI_MODULES, ids=[c for c, _m in KPI_MODULES])
def test_r5_every_role_that_sees_a_modules_tiles_gets_them(odoo_env, code, mod):
    models_ = {m for m in read_scope._module_models(code) if m in odoo_env}
    cache = {}
    crashed = []
    for group in _reading_groups(odoo_env, models_):
        user = _holder(odoo_env, group, cache)
        uenv = odoo_env(user=user.id)
        if not read_scope.kpis_visible(uenv, code):
            continue
        try:
            with odoo_env.cr.savepoint():
                mod.kpis(uenv)
        except AccessError as exc:
            # the register named in the refusal (the last one: "Failed to read
            # field X: ... (fix.model) records") decides whose regression it is
            hits = _REFUSED_MODEL.findall(str(exc))
            if hits and hits[-1] in _R5_MOVED:
                crashed.append("%s: %s" % (group.full_name, str(exc).split("\n")[0][:160]))
    assert not crashed, "%s tiles crash for:\n%s" % (code, "\n".join(crashed))
