"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 in the service area.

The round-2 journey signed in as a user holding ONLY base.group_user: they read
every service order, estimate and QC checklist, CREATED a service order and an
estimate, and EDITED the fault on a customer's order. The M01 registers were
granted to base.group_user (read/write/create). They are now granted to the
roles that work them: the front-desk and service-order workspaces, the M01
cashier / QC inspector / supervisor / commercial approver, and finance (read);
cd_front_desk, cd_workshop, cd_field_service and cd_warranty_claims add their
own role groups. A plain employee is refused through the ORM and the P03
screens; each role holder still does its job. ``odoo_env`` rolls back.
"""

import itertools
import types

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)

WS_FRONT_DESK = "cd_rbac_ext.group_ws_front_desk"
WS_SERVICE = "cd_rbac_ext.group_ws_service_orders"
SO_QC = "cd_service_order.group_so_qc_inspector"
SO_CASHIER = "cd_service_order.group_so_cashier"
SO_SUPERVISOR = "cd_service_order.group_so_supervisor"
FINANCE = "account.group_account_invoice"

WORKED_REGISTERS = (
    "fix.service.order",
    "fix.work.order",
    "fix.work.order.part",
    "fix.estimate",
    "fix.estimate.line",
    "fix.qc.checklist",
    "fix.qc.item",
    "fix.service.order.fault",
    "fix.sla.kpi.instance",
    "fix.so.approval",
    "fix.so.part.exemption",
    "fix.escalation.event",
)
# master data every employee reads (the screens' pickers); only the service
# supervisor maintains it
MASTER_DATA = (
    "fix.sla.policy",
    "fix.sla.item",
    "fix.diagnostic.node",
    "fix.fault.code",
    "fix.fault.brand.map",
    "fix.fault.symptom",
    "fix.fault.root.cause",
)


def _user(env, tag, groups=()):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC2 %s %d" % (tag, n),
                "login": "svc2.so.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
                "company_ids": [(6, 0, env.company.ids)],
                "company_id": env.company.id,
            }
        )
    )


@pytest.fixture
def w(odoo_env):
    env = odoo_env
    n = next(_SEQ)
    ou = env["operating.unit"].search([("company_id", "=", env.company.id)], limit=1)
    entity = env["fix.entity"].search([("company_id", "=", env.company.id)], limit=1) or env[
        "fix.entity"
    ].create({"code": "SV2E%d" % n, "legal_name": "SVC2 entity", "company_id": env.company.id})
    branch = env["fix.branch"].create(
        {
            "name": "SVC2 branch %d" % n,
            "code": "SV2B%d" % n,
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )
    brand = env["fix.brand"].create({"name": "Svc2Brand%d" % n, "code": "SV2BR%d" % n})
    model = env["fix.device.model"].create({"name": "Svc2Phone%d" % n, "brand_id": brand.id})
    customer = env["res.partner"].create({"name": "SVC2 customer %d" % n})
    device = env["fix.device"].create(
        {"device_model_id": model.id, "owner_id": customer.id, "serial_number": "SV2-%d" % n}
    )

    def users(tag, *groups):
        user = _user(env, tag, groups)
        if ou:
            user.write(
                {
                    "assigned_operating_unit_ids": [(6, 0, ou.ids)],
                    "default_operating_unit_id": ou.id,
                }
            )
        return user

    def order_vals():
        return {
            "device_id": device.id,
            "customer_id": customer.id,
            "branch_id": branch.id,
            "fault_description": "screen dead",
            "service_type": "walk_in",
        }

    order = env["fix.service.order"].create(order_vals())
    estimate = env["fix.estimate"].create(
        {
            "order_id": order.id,
            "line_ids": [
                (
                    0,
                    0,
                    {
                        "description": "Screen",
                        "quantity": 1,
                        "unit_price": 900.0,
                        "line_type": "labour",
                    },
                )
            ],
        }
    )
    checklist = env["fix.qc.checklist"].create({"order_id": order.id})
    return types.SimpleNamespace(
        env=env,
        users=users,
        order=order,
        estimate=estimate,
        checklist=checklist,
        order_vals=order_vals,
        plain=users("plain"),
    )


# ---------------------------------------------------------------- the ORM
@pytest.mark.parametrize("model", WORKED_REGISTERS)
def test_a_plain_employee_is_refused_every_service_register(w, model):
    Model = w.env[model].with_user(w.plain)
    for operation in ("read", "write", "create"):
        with pytest.raises(AccessError):
            Model.check_access(operation)


def test_a_plain_employee_cannot_read_create_or_edit_an_order(w):
    env, plain = w.env, w.plain
    with pytest.raises(AccessError):
        w.order.with_user(plain).read(["name", "fault_description"])
    with pytest.raises(AccessError):
        env["fix.service.order"].with_user(plain).search([("id", "=", w.order.id)])
    with pytest.raises(AccessError):
        env["fix.service.order"].with_user(plain).create(w.order_vals())
    with pytest.raises(AccessError):
        w.order.with_user(plain).write({"fault_description": "edited by a plain employee"})
    with pytest.raises(AccessError):
        env["fix.estimate"].with_user(plain).create(
            {
                "order_id": w.order.id,
                "line_ids": [(0, 0, {"description": "x", "quantity": 1, "unit_price": 1.0})],
            }
        )
    with pytest.raises(AccessError):
        w.checklist.with_user(plain).read(["state"])
    w.order.invalidate_recordset()
    assert w.order.fault_description == "screen dead"


@pytest.mark.parametrize("model", MASTER_DATA)
def test_master_data_is_read_by_all_and_kept_by_the_service_supervisor(w, model):
    Model = w.env[model]
    Model.with_user(w.plain).check_access("read")
    for operation in ("write", "create"):
        with pytest.raises(AccessError):
            Model.with_user(w.plain).check_access(operation)
    supervisor = w.users("supervisor", SO_SUPERVISOR)
    Model.with_user(supervisor).check_access("write")
    Model.with_user(supervisor).check_access("create")


def test_the_front_desk_takes_in_an_order_and_writes_its_estimate(w):
    env = w.env
    agent = w.users("frontdesk", WS_FRONT_DESK)
    order = env["fix.service.order"].with_user(agent).create(w.order_vals())
    order.write({"fault_description": "screen dead, keyboard sticky"})
    estimate = (
        env["fix.estimate"]
        .with_user(agent)
        .create(
            {
                "order_id": order.id,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "description": "Keyboard clean",
                            "quantity": 1,
                            "unit_price": 700.0,
                            "line_type": "labour",
                        },
                    )
                ],
            }
        )
    )
    assert estimate.order_id == order
    assert (
        order.with_user(agent)
        .read(["fault_description"])[0]["fault_description"]
        .startswith("screen dead")
    )


def test_service_roles_read_the_registers_they_work(w):
    for groups in ((WS_SERVICE,), (SO_QC,), (SO_CASHIER,), (SO_SUPERVISOR,)):
        user = w.users("role", *groups)
        assert w.order.with_user(user).read(["name"])
        assert w.estimate.with_user(user).read(["state"])
        assert w.checklist.with_user(user).read(["state"])


def test_finance_reads_orders_but_does_not_edit_them(w):
    finance = w.users("finance", FINANCE)
    assert w.order.with_user(finance).read(["name"])
    assert w.estimate.with_user(finance).read(["state"])
    with pytest.raises(AccessError):
        w.order.with_user(finance).write({"fault_description": "x"})
    with pytest.raises(AccessError):
        w.env["fix.service.order"].with_user(finance).check_access("create")


# ---------------------------------------------------------------- the P03 screens
@pytest.fixture
def p03(w):
    import odoo.addons.cd_p03_portal.controllers.p03_generic_api as g
    import odoo.addons.cd_p03_portal.controllers.p03_service_order_api as s
    import odoo.addons.cd_p03_portal.controllers.p03_tellme as t
    from odoo.addons.cd_p03_portal.controllers.a02 import m01, m04, m31

    generic, orders = g.P03GenericApiController(), s.P03ServiceOrderApiController()
    tellme = t.TellMeSearchController()
    tiles = {
        "M01": (m01, m01.P03M01Controller(), "service_kpis"),
        "M04": (m04, m04.P03M04Controller(), "branch_kpis"),
        "M31": (m31, m31.P03M31Controller(), "workshop_kpis"),
    }

    def ep(cls, name):
        f = getattr(cls, name)
        return getattr(f, "original_endpoint", f)

    patched = (g, s, t, m01, m04, m31)
    old = [getattr(m, "request", None) for m in patched]

    def call(user, ctl, name, **kw):
        req = types.SimpleNamespace(env=w.env(user=user.id))
        for module in patched:
            module.request = req
        try:
            return ep(type(ctl), name)(ctl, **kw)
        except AccessError as exc:
            return {"success": False, "error": str(exc), "raised": True}

    try:
        yield types.SimpleNamespace(
            records=lambda u, **kw: call(u, generic, "model_records", **kw),
            action=lambda u, **kw: call(u, generic, "model_action", **kw),
            orders=lambda u, **kw: call(u, orders, "list_orders", **kw),
            order=lambda u, **kw: call(u, orders, "get_order", **kw),
            create=lambda u, **kw: call(u, orders, "create_order", **kw),
            stats=lambda u: call(u, orders, "stats"),
            consoles=lambda u: call(u, orders, "consoles_data"),
            dispatch_map=lambda u: call(u, orders, "dispatch_map_data"),
            tellme=lambda u, q: call(u, tellme, "search", query=q),
            tile=lambda u, code: call(u, tiles[code][1], tiles[code][2]).get(code, {}),
        )
    finally:
        for module, request in zip(patched, old, strict=True):
            module.request = request


def _no_rows(res):
    return not (res or {}).get("rows") and not (res or {}).get("orders")


def test_the_p03_screens_refuse_a_plain_employee(w, p03):
    plain = w.plain
    for model, cols in (
        ("fix.service.order", ["name", "customer_id", "fault_description"]),
        ("fix.estimate", ["name", "state"]),
        ("fix.qc.checklist", ["order_id", "state"]),
    ):
        res = p03.records(plain, model=model, cols=cols)
        assert res.get("error") and _no_rows(res), (model, res)
    res = p03.orders(plain)
    assert res.get("success") is False or res.get("error"), res
    assert _no_rows(res)
    res = p03.order(plain, order_id=w.order.id)
    assert res.get("success") is False, res
    assert w.order.customer_id.name not in str(res)
    before = w.env["fix.service.order"].search_count([])
    res = p03.create(
        plain,
        customer_name="SVC2 plain walk-in",
        customer_phone="01700000000",
        fault_description="plain employee order",
    )
    assert res.get("success") is False, res
    assert w.env["fix.service.order"].search_count([]) == before
    res = p03.action(
        plain, model="fix.service.order", ids=[w.order.id], method="action_cancel", kwargs={}
    )
    assert res.get("success") is False
    # the consoles and the dispatch map read orders as superuser: refused
    assert p03.consoles(plain).get("success") is False
    assert p03.dispatch_map(plain).get("success") is False
    # Tell Me finds no order (nor its customer) by the customer's name
    found = p03.tellme(plain, w.order.customer_id.name)
    assert not [r for r in found["results"] if r.get("res_model") == "fix.service.order"]
    # the module tiles aggregate as superuser: none for a plain employee
    for code in ("M01", "M04", "M31"):
        assert p03.tile(plain, code) == {}, code
    # the Role Center still opens, with no service figure
    stats = p03.stats(plain)
    assert stats["service_orders_visible"] is False and stats["open_orders"] is None
    assert "by_state" in stats and not stats["by_state"]


def test_the_p03_screens_serve_the_service_roles(w, p03):
    agent = w.users("frontdesk", WS_FRONT_DESK)
    res = p03.records(agent, model="fix.service.order", cols=["name", "state"])
    assert not res.get("error"), res
    assert w.order.id in [row["id"] for row in res["rows"]]
    res = p03.order(agent, order_id=w.order.id)
    assert res.get("success") is not False, res
    stats = p03.stats(agent)
    assert stats.get("service_orders_visible", True) is True
    assert stats["open_orders"] is not None and stats["open_orders"] >= 1
    assert p03.consoles(agent).get("success") is True
    assert p03.tile(agent, "M01")
    found = p03.tellme(agent, w.order.customer_id.name)
    assert w.order.id in [
        r["res_id"] for r in found["results"] if r.get("res_model") == "fix.service.order"
    ]
