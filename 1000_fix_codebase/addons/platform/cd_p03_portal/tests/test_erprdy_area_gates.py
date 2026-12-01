# ERP readiness round 2 (1 Dec 2026): the platform journey signed in as a user
# holding ONLY base.group_user on a fix_real copy.
#
# N5 (P2): P03 routes outside the generic engine read area data for that user -
# the KPI tiles (headcount 504, SoD failures 22, DOFA awaiting countersign 47,
# active customers 9,564), the commercial-document party picker (names, phones,
# BINs), the dispatch map (33 technicians with phone and live position), the AR
# customer list, and "process all billable events". They are now gated with the
# decision-2 role map (p03_read_scope): the roles that work the area.
#
# N7 (P3): unhandled 500s - int(None) on AR/GL routes with a missing id, an
# export with no model, blank creates on two models.
#
# Every test drives the real controller method with `request` replaced by a
# stand-in carrying the caller's environment.
import re
import sys
from contextlib import ExitStack
from unittest import mock

import pytest
from odoo import http
from odoo.addons.cd_p03_portal.controllers import (
    p03_ar_api,
    p03_commercial_docs,
    p03_export_policy,
    p03_gl_api,
    p03_service_order_api,
)
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.exceptions import AccessError, UserError, ValidationError

_PREFIX = "odoo.addons.cd_p03_portal.controllers"
_MODULE_KEY = re.compile(r"^M\d{2,3}[a-z]?$")


class FakeRequest:
    def __init__(self, env):
        self.env = env
        self.session = {}

    def make_response(self, data, headers=None, status=200):
        return {"status": status, "data": data, "headers": dict(headers or [])}


def _as(env):
    """Patch `request` in every P03 controller module for the caller `env`."""
    stack = ExitStack()
    fake = FakeRequest(env)
    for name, module in list(sys.modules.items()):
        if name.startswith(_PREFIX) and module is not None and hasattr(module, "request"):
            stack.enter_context(mock.patch.object(module, "request", fake))
    return stack


def _call(cls, route, env, **kw):
    fn = getattr(cls, route)
    fn = getattr(fn, "original_endpoint", None) or fn
    with _as(env):
        return fn(cls(), **kw)


def _kpi_routes():
    """Every /p03/<area>/kpis route: (controller class, method name, path)."""
    out = []
    seen = set()
    for cls in http.Controller.__subclasses__():
        if not cls.__module__.startswith(_PREFIX):
            continue
        for name, member in vars(cls).items():
            routing = getattr(member, "original_routing", None) or {}
            for path in routing.get("routes") or ():
                if re.fullmatch(r"/p03/[a-z_]+/kpis", path) and path not in seen:
                    seen.add(path)
                    out.append((cls, name, path))
    return sorted(out, key=lambda r: r[2])


def _user(env, login, *xmlids):
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": login,
                "login": login + "@n5.test",
                "group_ids": [(6, 0, groups)],
                "company_ids": [(6, 0, env.companies.ids)],
            }
        )
    )


@pytest.fixture
def who(odoo_env):
    env = odoo_env

    class W:
        pass

    w = W()
    w.env = env
    w.plain = _user(env, "n5plain")
    w.auditor = _user(env, "n5auditor", "cd_rbac_ext.group_security_auditor")
    w.approver = _user(env, "n5approver", "cd_rbac_ext.group_access_approver")
    # an AR clerk (Odoo invoicing) and a counter cashier: roles, not admins
    w.billing = _user(env, "n5billing", "account.group_account_invoice")
    w.cashier = _user(env, "n5cashier", "cd_front_desk.group_fd_cashier")
    w.admin = env.ref("base.user_admin")
    w.as_plain = env(user=w.plain.id)
    w.as_admin = env(user=w.admin.id)
    return w


# --- N5: KPI tiles ---------------------------------------------------------------


def test_every_area_kpi_route_is_found():
    paths = {path for _cls, _name, path in _kpi_routes()}
    # the routes the round-2 probe read, and the per-module ones
    for path in (
        "/p03/people/kpis",
        "/p03/platform/kpis",
        "/p03/security/kpis",
        "/p03/finance/kpis",
        "/p03/catalogue/kpis",
        "/p03/asset/kpis",
        "/p03/supply/kpis",
        "/p03/service/kpis",
    ):
        assert path in paths
    assert len(paths) >= 30


def test_a_plain_employee_sees_no_area_kpi_tile(who):
    leaked = {}
    for cls, name, path in _kpi_routes():
        res = _call(cls, name, who.as_plain)
        shown = {k: v for k, v in (res or {}).items() if _MODULE_KEY.match(str(k)) and v}
        if shown:
            leaked[path] = sorted(shown)
    assert leaked == {}


def test_the_admin_still_sees_the_tiles(who):
    people = _call(_cls_of("/p03/people/kpis"), "people_kpis", who.as_admin)
    platform = _call(_cls_of("/p03/platform/kpis"), "platform_kpis", who.as_admin)
    finance = _call(_cls_of("/p03/finance/kpis"), "finance_kpis", who.as_admin)
    assert "M21" in people
    assert {"M29", "M30", "M64"} <= set(platform)
    assert "M33" in finance


def test_the_security_tiles_are_for_their_named_readers(who):
    """M29's user, role and audit registers are admin and auditor only
    (decision 2), so are the tiles counting them; an access approver works M29
    but is not one of those readers."""
    cls = _cls_of("/p03/security/kpis")
    assert _call(cls, "security_kpis", who.as_plain) == {}
    assert _call(cls, "security_kpis", who.env(user=who.approver.id)) == {}
    auditor = _call(cls, "security_kpis", who.env(user=who.auditor.id))
    assert "users_active" in auditor["M29"]


def test_kpi_payload_withholds_unworked_modules_only(who):
    payload = {"M21": {"headcount": 504}, "me_employee_id": 7, "error": "x"}
    assert read_scope.kpi_payload(who.as_plain, payload) == {"me_employee_id": 7, "error": "x"}
    assert read_scope.kpi_payload(who.as_admin, payload) == payload


def _cls_of(path):
    return next(cls for cls, _name, p in _kpi_routes() if p == path)


# --- N5: party picker, dispatch map, AR customer list, process-all -----------------


def test_party_picker_is_for_document_roles(who):
    env = who.env
    env["res.partner"].create({"name": "N5 Picker Party", "phone": "01700000555"})
    with pytest.raises(AccessError):
        _call(p03_commercial_docs.P03CommercialDocs, "doc_customers", who.as_plain, q="N5 Picker")
    with pytest.raises(AccessError):
        _call(p03_commercial_docs.P03CommercialDocs, "doc_customer", who.as_plain, customer_id=1)
    for env in (who.as_admin, who.env(user=who.billing.id)):
        res = _call(p03_commercial_docs.P03CommercialDocs, "doc_customers", env, q="N5 Picker")
        assert any("01700000555" in row["label"] for row in res["choices"])


def test_dispatch_map_is_for_service_roles(who):
    with pytest.raises(AccessError):
        _call(
            p03_service_order_api.P03ServiceOrderApiController,
            "dispatch_map_data",
            who.as_plain,
        )
    for env in (who.as_admin, who.env(user=who.cashier.id)):
        res = _call(p03_service_order_api.P03ServiceOrderApiController, "dispatch_map_data", env)
        assert "technicians" in res or "branches" in res


def test_ar_customer_list_and_process_all_are_for_ar_roles(who):
    ctl = p03_ar_api.P03ArApiController
    with pytest.raises(AccessError):
        _call(ctl, "ar_customers", who.as_plain)
    with pytest.raises(AccessError):
        _call(ctl, "ar_event_process_all", who.as_plain)
    assert "rows" in _call(ctl, "ar_customers", who.as_admin)
    assert "rows" in _call(ctl, "ar_customers", who.env(user=who.billing.id))


# --- N7: clean errors --------------------------------------------------------------


def test_missing_ids_on_ar_gl_routes_are_clean_refusals(who):
    ar = p03_ar_api.P03ArApiController
    gl = p03_gl_api.P03GlApiController
    for route, kw in (
        ("ar_invoice", {}),
        ("ar_aging_snapshot", {}),
        ("ar_invoice", {"invoice_id": "abc"}),
    ):
        with pytest.raises(UserError, match="record reference"):
            _call(ar, route, who.as_admin, **kw)
    for route in (
        "ar_invoice_issue",
        "ar_invoice_cancel",
        "ar_invoice_writeoff",
        "ar_receipt_confirm",
        "ar_receipt_reverse",
        "ar_credit_note_issue",
        "ar_dunning_lift",
        "ar_payment_link_create",
        "ar_consolidated_send",
    ):
        res = _call(ar, route, who.as_admin)
        assert res["success"] is False, route
        assert "record reference" in str(res["error"]), route
    for route in ("gl_je", "gl_templates_generate", "gl_allocations_run"):
        with pytest.raises(UserError, match="record reference"):
            _call(gl, route, who.as_admin)
    for route in ("gl_je_approve", "gl_je_route", "gl_je_discard"):
        res = _call(gl, route, who.as_admin)
        assert "record reference" in str(res), route


def test_export_without_a_model_is_refused_not_a_crash(who):
    assert p03_export_policy.export_refusal(who.as_admin, None, None)
    assert p03_export_policy.export_refusal(who.as_admin, "no.such.model", None)
    assert p03_export_policy.export_refusal(who.env, None, None)


def test_blank_creates_are_validation_errors(who):
    env = who.env
    nobody = _user(env, "n7noemployee")
    env["hr.employee"].sudo().search([("user_id", "=", nobody.id)]).unlink()
    with pytest.raises(UserError, match="names its driver"), env.cr.savepoint():
        env["fix.hse.roadcheck"].with_user(nobody).sudo().create({})
    with pytest.raises(ValidationError, match="names the order"), env.cr.savepoint():
        env["fix.storefront.order.change"].create({})
