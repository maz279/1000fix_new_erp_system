# Role-based read scope for the generic P03 engine (owner decision 2, 30 Nov 2026).
#
# The readiness audit (29-30 Nov) signed in as a user holding ONLY
# base.group_user and read company-wide data on 36 modules through the generic
# list, form, report and export endpoints: the security audit trail, all 351
# users with their roles, 332 access requests, the encryption-key register, the
# supplier master, 23,644 parties, stock on hand. The model ACL let them in
# (base.group_user carries read on most registers, so self-service screens
# work) and the engine then read the rows as superuser.
#
# The owner decided: read scope is role-based. A list shows its records to the
# roles that WORK it; a basic employee sees their own records and self-service.
# The security audit trail and the user / role lists are admin and auditor only.
#
# "Works it" is derived from the real access rules, never from a list kept here:
# the caller holds a group OUTSIDE the internal-user baseline (base.group_user
# and everything it implies) that carries a read ACL on this model, or on any
# model served by a workspace module of the same AREA (A02 service operations,
# A06 supply chain, A08 finance, A09 people, ...). The area, not the module, is
# the unit because the core registers of an area are granted to base.group_user
# and worked through the area's role groups: the M01 service order, walk-in
# intake, fault codes and SLA policies carry no ACL row of their own for the
# front desk, whose groups read the M04 counter models - so a front-desk branch
# manager works A02 and sees them, while a van technician (A06 stock, A02 field
# work) sees no finance or people register, and a basic employee sees none.
# A role that carries its authority in code rather than an ACL row of its own
# (the BI company-wide reader, the IoT operator) works the area of the models
# its addon defines.
#
# Everyone else gets their own rows: rows they created, or whose user /
# requester / employee is them (a surface may name its own `self_domain`). A
# surface may also name `readers` - group xmlids, one of which the caller must
# hold to read the whole register (M29 audit trail, users, roles, keys); anyone
# else sees only their own rows there (their own login on the user list).
import logging
import re

from odoo.exceptions import AccessError

# Groups every internal user may carry that are capabilities, not roles: a
# holder does not work a register because of them.
_NOT_A_ROLE = (
    "base.group_partner_manager",
    "base.group_allow_export",
    "base.group_multi_company",
    "base.group_multi_currency",
    "base.group_no_one",
    "base.group_sanitize_override",
    "base.group_private_addresses",
)

_logger = logging.getLogger(__name__)

# Administrators read every register (Settings; Access Rights is admin too).
ADMIN_GROUPS = ("base.group_system",)

# A row is the caller's own when they created it, or when any stored user
# field on it names them (requester, holder, owner, assignee, reviewer: the
# rows a person is asked to act on are theirs to see), or its employee is them.
_NOT_OWNER_FIELDS = ("write_uid",)
_OWNER_EMPLOYEE_FIELDS = ("employee_id",)

_NOTHING = [("id", "=", 0)]

_SIBLINGS = None


_AREA_MODELS = None


def _area_of(label):
    """'A02 · Service Operations' -> 'A02' (a module without an area is its own)."""
    return (label or "").split(" ", 1)[0] or None


def _areas():
    """({area: models served by its modules}, {module: area}), built once per
    process from the module catalogue."""
    global _AREA_MODELS
    if _AREA_MODELS is None:
        from ..models.fix_jml_event_permissions import module_catalogue

        by_area, module_area = {}, {}
        for code, _name, area, models_ in module_catalogue():
            key = _area_of(area) or code
            module_area[code] = key
            by_area.setdefault(key, set()).update(models_)
        _AREA_MODELS = (
            {key: frozenset(models_) for key, models_ in by_area.items()},
            module_area,
        )
    return _AREA_MODELS


def _siblings(model):
    """Every model served by a workspace module of an area that serves
    `model`, `model` included."""
    global _SIBLINGS
    if _SIBLINGS is None:
        by_area, _module_area = _areas()
        out = {}
        for models_ in by_area.values():
            for name in models_:
                out.setdefault(name, set()).update(models_)
        _SIBLINGS = {name: frozenset(group) for name, group in out.items()}
    return _SIBLINGS.get(model, frozenset()) | {model}


def _module_models(module):
    """The models of the area of workspace module `module`."""
    by_area, module_area = _areas()
    return by_area.get(module_area.get(module), frozenset())


def _group_ids(env, xmlids):
    ids = []
    for xmlid in xmlids or ():
        group = env.ref(xmlid, raise_if_not_found=False)
        if group and group._name == "res.groups":
            ids.append(group.id)
    return ids


def working_group_ids(env):
    """The caller's groups that can make them work a register: everything they
    hold beyond the internal-user baseline and the capability groups."""
    user = env.user.sudo()
    base = env.ref("base.group_user").sudo()
    baseline = set(base.all_implied_ids.ids) | set(_group_ids(env, _NOT_A_ROLE))
    return sorted(set(user.all_group_ids.ids) - baseline)


def is_admin(env):
    return env.su or any(env.user.has_group(x) for x in ADMIN_GROUPS)


def _reads_any(env, group_ids, models_):
    if not group_ids or not models_:
        return False
    env.cr.execute(
        """
        SELECT 1
          FROM ir_model_access a
          JOIN ir_model m ON m.id = a.model_id
         WHERE a.active AND a.perm_read
           AND a.group_id = ANY(%s)
           AND m.model = ANY(%s)
         LIMIT 1
        """,
        (list(group_ids), sorted(models_)),
    )
    return bool(env.cr.fetchone())


def _owns_any(env, group_ids, models_):
    """True when one of these groups is a business role (an estate `cd_` addon's
    group) of the addon that DEFINES one of these models. Some roles carry their
    authority in code rather than in an ACL row of their own - the BI company-wide
    reader, the IoT operator who scores predictions - and are still the people
    who work that addon's registers."""
    if not group_ids or not models_:
        return False
    names = sorted("model_%s" % m.replace(".", "_") for m in models_)
    env.cr.execute(
        """
        WITH defining AS (
            SELECT DISTINCT ON (name) name, module
              FROM ir_model_data
             WHERE model = 'ir.model' AND name = ANY(%s)
             ORDER BY name, id
        )
        SELECT 1
          FROM ir_model_data g
          JOIN defining d ON d.module = g.module
         WHERE g.model = 'res.groups'
           AND g.res_id = ANY(%s)
           AND substr(g.module, 1, 3) = 'cd_'
         LIMIT 1
        """,
        (names, list(group_ids)),
    )
    return bool(env.cr.fetchone())


def _baseline_reads(env, model):
    """True when the internal-user baseline itself reads `model` (a genuine
    reference list, owner decision 2)."""
    base = env.ref("base.group_user").sudo()
    return _reads_any(env, [base.id, *base.all_implied_ids.ids], {model})


def works_model(env, model):
    """True when the caller holds a role that works `model` (see the header).

    Round-3 journeys D3: one read row anywhere in an AREA made a role work
    every register of that area - field service users ran the M19 Partner
    Ledger, DOFA tier-1 holders and branch managers listed the access
    requests, SoD tests, the risk register, the duplicate pairs and the
    employee list. A role works a register when one of its groups reads THAT
    model (or is a role of the addon that defines it). A register the
    baseline itself reads (a reference list) is still worked by the roles of
    its area: its rows are no secret, and the area's screens lean on it."""
    if is_admin(env):
        return True
    groups = working_group_ids(env)
    if not groups:
        return False
    own = frozenset({model})
    if _reads_any(env, groups, own) or _owns_any(env, groups, own):
        return True
    if _baseline_reads(env, model):
        models_ = _siblings(model)
        return _reads_any(env, groups, models_) or _owns_any(env, groups, models_)
    return False


def _module_own_models(module):
    """The models workspace module `module` itself serves (not its area's)."""
    from ..models.fix_jml_event_permissions import module_catalogue

    for code, _name, _area, models_ in module_catalogue():
        if code == module:
            return models_
    return frozenset()


def works_module(env, module):
    """True when the caller holds a role that works workspace module `module`:
    one of its groups reads (or owns) a register of THIS module (round-3 D3:
    not merely one of its area). A module whose screens are all reports is
    worked by the roles of its area."""
    if is_admin(env):
        return True
    groups = working_group_ids(env)
    if not groups:
        return False
    models_ = _module_own_models(module)
    if not models_:
        # a module whose screens are all reports: the roles of its area
        area = _module_models(module)
        if not area:
            return True
        return _reads_any(env, groups, area) or _owns_any(env, groups, area)
    return _reads_any(env, groups, models_) or _owns_any(env, groups, models_)


def holds_any(env, xmlids):
    return env.su or any(env.user.has_group(x) for x in xmlids or ())


def own_domain(env, model, conf):
    """The rows that are the caller's own (self-service)."""
    conf = conf or {}
    declared = conf.get("self_domain")
    if callable(declared):
        return list(declared(env))
    if declared is not None:
        return list(declared)
    fields_ = env[model]._fields
    uid = env.uid
    if model == "res.users":
        return [("id", "=", uid)]
    if model == "res.partner":
        return ["|", ("id", "=", env.user.partner_id.id), ("create_uid", "=", uid)]
    leaves = []
    for name, field in sorted(fields_.items()):
        if (
            field.type == "many2one"
            and field.comodel_name == "res.users"
            and field.store
            and name not in _NOT_OWNER_FIELDS
            and not field.groups
        ):
            leaves.append((name, "=", uid))
    employee_ids = None
    # Round-3 regression (D2 / D3): every employee field names a person asked
    # to act on the row (the employee, a handover's successor, a reviewer),
    # and the line manager of the row's employee acts on it too (leave
    # rejection, appraisal recall) - the record rules of the people data
    # always allowed both; the read scope now does as well.
    for name, field in sorted(fields_.items()):
        if not (
            field.type == "many2one"
            and field.comodel_name == "hr.employee"
            and field.store
            and not field.groups
        ):
            continue
        if employee_ids is None:
            # the caller's own employee rows, resolved as a service: a
            # basic employee holds no read on the employee master
            employee_ids = (
                env["hr.employee"]
                .sudo()
                .with_context(active_test=False)
                .search([("user_id", "=", uid)])
                .ids
            )
        leaves.append((name, "in", employee_ids))
        if name in _OWNER_EMPLOYEE_FIELDS:
            leaves.append((name + ".parent_id.user_id", "=", uid))
    if model == "hr.employee":
        leaves.append(("user_id", "=", uid))
    if not leaves:
        return list(_NOTHING)
    return ["|"] * (len(leaves) - 1) + leaves


def is_reader(env, conf):
    """False when the surface names `readers` and the caller holds none of them."""
    readers = (conf or {}).get("readers")
    return not readers or is_admin(env) or holds_any(env, readers)


def scope(env, model, conf):
    """(domain to AND in, refusal). Domain [] = everything the caller's record
    rules allow. A register with named readers shows everyone else their own
    rows only, whatever their role (the user list: your own login), and a
    caller without a role that works the register gets their own rows too.
    The refusal slot is kept for callers that need one (None today)."""
    if not is_reader(env, conf):
        return own_domain(env, model, conf), None
    if works_model(env, model):
        return [], None
    return own_domain(env, model, conf), None


def assert_works_module(env, module):
    """A report pack aggregates a module's records company-wide: only the roles
    that work the module may run it."""
    if env.su or works_module(env, module):
        return
    raise AccessError(
        "The %s reports are for the roles that work %s. Ask an Access Approver for "
        "the role if you need them." % (module, module)
    )


# ---------------------------------------------------------------------------
# ERP readiness round 2 (1 Dec 2026), N5: the same role map gates the routes
# that read an area outside the generic engine - the KPI tiles (a plain user
# saw headcount, SoD failures, DOFA countersigns awaited, active customers),
# the party picker of the commercial documents, the dispatch map, the AR
# customer list.
# ---------------------------------------------------------------------------

_MODULE_SURFACES = None
_MODULE_CODE = re.compile(r"^M\d{2,3}[a-z]?$")


def _module_surface_confs(module):
    """The surface confs (SURFACES values) of workspace module `module`."""
    global _MODULE_SURFACES
    if _MODULE_SURFACES is None:
        import importlib

        from ..models.fix_jml_event_permissions import AREAS

        out = {}
        for area in AREAS:
            pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
            for code, mod in getattr(pkg, "MODULES", {}).items():
                out.setdefault(code, []).extend(getattr(mod, "SURFACES", {}).values())
        _MODULE_SURFACES = out
    return _MODULE_SURFACES.get(module, [])


def kpis_visible(env, module):
    """A module's KPI tiles aggregate its registers company-wide: only the roles
    that work the module see them, and where its registers name their readers
    (the M29 user, role and audit lists) only one of those readers. A basic
    employee sees none."""
    if is_admin(env):
        return True
    if not works_module(env, module):
        return False
    restricted = [c for c in _module_surface_confs(module) if (c or {}).get("readers")]
    return not restricted or any(is_reader(env, c) for c in restricted)


def kpi_payload(env, payload):
    """`payload` keyed by module code, without the modules the caller may not
    see (other keys pass through)."""
    if not isinstance(payload, dict):
        return payload
    return {
        key: value
        for key, value in payload.items()
        if not _MODULE_CODE.match(str(key)) or kpis_visible(env, key)
    }


def area_kpis(env, module, codes, compute):
    """An area KPI route: nothing (and nothing computed) for a caller who sees
    none of the requested modules' tiles, else compute() without the modules
    the caller may not see."""
    wanted = [module] if module else list(codes)
    if not any(kpis_visible(env, code) for code in wanted):
        return {}
    return kpi_payload(env, compute())


def module_kpis(env, module, compute):
    """{module: compute(env)} for a caller who may see the module's tiles,
    else {} - computed only when shown."""
    if not kpis_visible(env, module):
        return {}
    return {module: compute(env)}


def works_any_model(env, models_):
    """True when the caller works one of `models_`."""
    return any(works_model(env, m) for m in models_ if m in env)


def assert_works_model(env, model, what):
    """Refuse a route that reads or runs `model`'s register company-wide for a
    caller without a role that works it."""
    if env.su or works_model(env, model):
        return
    raise AccessError(
        "%s is for the roles that work %s. Ask an Access Approver for the role if "
        "you need it." % (what, env[model]._description or model)
    )


def search_readable(env, model, domain=None, **kw):
    """ERP readiness round 5 (owner decision 2): the caller's rows of `model`
    for a KPI tile or report, or None when the caller's role may not read
    that register at all - the tile is withheld ("—"), never an AccessError
    that takes the page down and never a sudo count."""
    if model not in env or not env[model].has_access("read"):
        return None
    return env[model].search(domain or [], **kw)


def count_readable(env, model, domain=None):
    """search_count twin of search_readable (None when unreadable)."""
    if model not in env or not env[model].has_access("read"):
        return None
    return env[model].search_count(domain or [])


# ---------------------------------------------------------------------------
# ERP readiness round 6 (PLAT4-3): a module's whole KPI tile set crashed when
# ONE register in it was unreadable for the caller (M63 for DoA admins on
# fix.field.order, M42/M44 for the buyer, M23 for the QMS auditor, M61 for
# knowledge authors, M15/M16/M24/M26/M65/M09). Two layers:
#   * `tile(fn)`: a single tile whose register the caller may not read is
#     None ("—"), the rest of the set is served (the round-3 M33 pattern);
#   * `install_resilient_kpis()`: every module's kpis(env) - all areas - is
#     wrapped once, so an AccessError the module did not catch withholds that
#     module's tiles with the reason instead of failing the KPI route.
# ---------------------------------------------------------------------------
_KPI_WRAPPED = "_fix_r6_resilient"


def tile(fn, *args, **kwargs):
    """fn(*args, **kwargs), or None when the caller may not read a register it
    counts (an honest "—", never an AccessError and never a sudo figure)."""
    try:
        return fn(*args, **kwargs)
    except AccessError:
        _logger.debug("KPI tile %s withheld", getattr(fn, "__name__", fn), exc_info=True)
        return None


def resilient_kpis(code, compute):
    """`compute(env)` for module `code`, which never raises AccessError: a
    register the module did not guard withholds the module's tiles (with the
    reason) instead of failing the whole KPI payload."""
    if getattr(compute, _KPI_WRAPPED, False):
        return compute

    def wrapped(env, *args, **kwargs):
        try:
            return compute(env, *args, **kwargs)
        except AccessError as exc:
            _logger.info("KPI tiles of %s withheld for uid %s: %s", code, env.uid, exc)
            return {"_withheld": str(exc).split("\n")[0]}

    setattr(wrapped, _KPI_WRAPPED, True)
    wrapped.__name__ = getattr(compute, "__name__", "kpis")
    wrapped.__doc__ = compute.__doc__
    return wrapped


def install_resilient_kpis():
    """Wrap every workspace module's kpis(env) (each area's MODULES), once."""
    import importlib

    from ..models.fix_jml_event_permissions import AREAS

    for area in AREAS:
        pkg = importlib.import_module("odoo.addons.cd_p03_portal.controllers.%s" % area)
        for code, mod in getattr(pkg, "MODULES", {}).items():
            compute = getattr(mod, "kpis", None)
            if callable(compute):
                mod.kpis = resilient_kpis(code, compute)
