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


def works_model(env, model):
    """True when the caller holds a role that works `model` (see the header)."""
    if is_admin(env):
        return True
    groups, models_ = working_group_ids(env), _siblings(model)
    return _reads_any(env, groups, models_) or _owns_any(env, groups, models_)


def works_module(env, module):
    """True when the caller holds a role that works workspace module `module`."""
    if is_admin(env):
        return True
    groups = working_group_ids(env)
    models_ = _module_models(module)
    if not models_:
        # a module whose screens are all reports: any working role, never the baseline
        return bool(groups)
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
    for name in _OWNER_EMPLOYEE_FIELDS:
        field = fields_.get(name)
        if (
            field
            and field.type == "many2one"
            and field.comodel_name == "hr.employee"
            and field.store
            and not field.groups
        ):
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
