# ERP readiness 30 Nov 2026 - owner decision 2 (P2 security) and CX audit D2
# (P1 privacy), driven through the real P03 generic endpoints on the live ORM.
#
# Decision 2: read scope is role-based. A user holding only base.group_user used
# to read company-wide data through the generic list, form, report and export
# endpoints (the audit: the security audit trail, every user with their roles,
# 332 access requests, the encryption-key register, 23,644 parties, stock on
# hand). Now a list shows its records only to the roles that work it; a basic
# employee sees their own records; the audit trail and the user / role lists are
# for administrators and auditors only.
#
# D2: /p03/model/list/export on res.partner handed any internal user every
# party's name and phone. Now an export needs the role, a personal-data register
# needs the Personal Data Export permission, personal columns are masked for a
# caller not entitled to them, a marketing export carries only consented
# parties, and every export and every refused attempt is logged.
import itertools
import json
from unittest import mock

import pytest
from odoo.addons.cd_p03_portal.controllers import p03_generic_api as api
from odoo.addons.cd_p03_portal.controllers import p03_read_scope as read_scope
from odoo.addons.cd_p03_portal.controllers import report_delivery

_SEQ = itertools.count(1)
# a role whose group reads the party register (sales staff)
PARTY_ROLE = "sales_team.group_sale_salesman"


class FakeRequest:
    def __init__(self, env):
        self.env = env

    def make_response(self, data, headers=None, status=200):
        return {"status": status, "data": data, "headers": dict(headers or [])}


def _user(env, label, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "RDY %s %d" % (label, n),
                "login": "rdy.%s.%d@scope.test" % (label.lower().replace(" ", "."), n),
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.fixture
def call():
    patchers = []

    def _call(env, route, **kw):
        p = mock.patch.object(api, "request", FakeRequest(env))
        p.start()
        patchers.append(p)
        fn = getattr(api.P03GenericApiController, route)
        fn = getattr(fn, "original_endpoint", None) or fn
        return fn(api.P03GenericApiController(), **kw)

    yield _call
    for p in patchers:
        p.stop()


@pytest.fixture
def u(odoo_env):
    env = odoo_env

    class U:
        pass

    x = U()
    x.env = env
    # the audit's user: base.group_user and nothing else
    x.plain = _user(env, "Plain")
    # a working M29 role: the Access Approver group carries read ACLs on M29 registers
    x.approver = _user(env, "Approver", "cd_rbac_ext.group_access_approver")
    x.auditor = _user(env, "Auditor", "cd_rbac_ext.group_security_auditor")
    x.custodian = _user(env, "Custodian", "cd_rbac_ext.group_key_custodian")
    x.admin = env.ref("base.user_admin")
    return x


def _as(x, user):
    return x.env(user=user.id)


def _rows(res):
    assert "error" not in res, res
    return res["rows"]


# ---------------------------------------------------------------- the plain user
def test_plain_user_is_not_a_working_role(u):
    assert read_scope.working_group_ids(_as(u, u.plain)) == []
    assert not read_scope.works_model(_as(u, u.plain), "fix.sod.control")
    assert read_scope.works_model(_as(u, u.approver), "fix.sod.control")


def test_security_audit_trail_is_admin_and_auditor_only(u, call):
    u.env["fix.security.audit"].log_event("rdy.test", "res.users,%d" % u.plain.id, "probe")
    cols = ["sequence", "event", "detail"]
    plain = call(_as(u, u.plain), "model_records", model="fix.security.audit", cols=cols)
    assert "error" in plain and not plain.get("rows")
    # an approver works M29 but is not an auditor: the trail stays closed
    approver = call(_as(u, u.approver), "model_records", model="fix.security.audit", cols=cols)
    assert "error" in approver
    assert _rows(call(_as(u, u.auditor), "model_records", model="fix.security.audit", cols=cols))
    assert _rows(call(_as(u, u.admin), "model_records", model="fix.security.audit", cols=cols))


@pytest.mark.parametrize("model", ["res.users", "fix.role", "res.groups", "fix.role.assignment"])
def test_user_and_role_lists_are_admin_and_auditor_only(u, call, model):
    cols = ["display_name"]
    # anyone else - a plain employee, or an Access Approver who works M29 - sees
    # their own rows at most: their own login on the user list, nothing else
    for user in (u.plain, u.approver):
        res = call(_as(u, user), "model_records", model=model, cols=cols)
        rows = res.get("rows") or []
        own = (
            {user.id}
            if model == "res.users"
            else set(u.env[model].sudo().search([("user_id", "=", user.id)]).ids)
            if model == "fix.role.assignment"
            else set()
        )
        assert {r["id"] for r in rows} <= own, (user.login, rows)
    res = call(_as(u, u.auditor), "model_records", model=model, cols=cols)
    assert "error" not in res, res
    if model != "fix.role.assignment":  # a clean test DB may hold no assignment yet
        assert len(res["rows"]) > 1


def test_user_list_form_by_id_is_closed_to_a_plain_user(u, call):
    spec = [{"name": "name"}, {"name": "login"}]
    res = call(
        _as(u, u.plain), "model_form", model="res.users", fields=spec, record_id=u.approver.id
    )
    assert "error" in res and not res.get("record")
    # their own user record is self-service and opens
    own = call(_as(u, u.plain), "model_form", model="res.users", fields=spec, record_id=u.plain.id)
    assert own.get("record"), own


def test_encryption_keys_are_for_custodians_officers_and_auditors(u, call):
    cols = ["code", "name"]
    key = (
        u.env["fix.encryption.key"]
        .sudo()
        .create(
            {
                "code": "RDY-K",
                "name": "RDY key",
                "vault_ref": "vault://kv/fix/rdy",
                "custodian_id": u.custodian.id,
            }
        )
    )
    plain = call(_as(u, u.plain), "model_records", model="fix.encryption.key", cols=cols)
    assert key.id not in {r["id"] for r in plain.get("rows") or []}
    rows = _rows(call(_as(u, u.custodian), "model_records", model="fix.encryption.key", cols=cols))
    assert key.id in {r["id"] for r in rows}


def test_access_requests_plain_user_sees_only_their_own(u, call):
    role = u.env["fix.role"].search([("code", "=", "R-13")], limit=1)
    other_role = u.env["fix.role"].search([("code", "=", "R-11")], limit=1)
    Req = u.env["fix.access.request"]
    mine = Req.with_user(u.plain).create(
        {"user_id": u.plain.id, "role_id": role.id, "reason": "need the queue"}
    )
    colleague = _user(u.env, "Colleague")
    theirs = Req.with_user(colleague).create(
        {"user_id": colleague.id, "role_id": other_role.id, "reason": "theirs"}
    )
    cols = ["name", "user_id", "state"]
    plain_ids = {
        r["id"]
        for r in _rows(
            call(_as(u, u.plain), "model_records", model="fix.access.request", cols=cols)
        )
    }
    assert mine.id in plain_ids and theirs.id not in plain_ids
    approver_ids = {
        r["id"]
        for r in _rows(
            call(_as(u, u.approver), "model_records", model="fix.access.request", cols=cols)
        )
    }
    assert {mine.id, theirs.id} <= approver_ids
    # and the colleague's request does not open by id for the plain user
    res = call(
        _as(u, u.plain),
        "model_form",
        model="fix.access.request",
        fields=[{"name": "reason"}],
        record_id=theirs.id,
    )
    assert "error" in res and not res.get("record")


def test_company_registers_show_nothing_to_a_plain_user_and_all_to_the_role(u, call):
    cols = ["code", "name"]
    total = u.env["fix.sod.control"].search_count([])
    assert total
    assert _rows(call(_as(u, u.plain), "model_records", model="fix.sod.control", cols=cols)) == []
    worked = _rows(call(_as(u, u.approver), "model_records", model="fix.sod.control", cols=cols))
    assert len(worked) == min(total, api.SURFACES["fix.sod.control"]["limit"])
    control = u.env["fix.sod.control"].search([], limit=1)
    form = call(
        _as(u, u.plain),
        "model_form",
        model="fix.sod.control",
        fields=[{"name": "name"}],
        record_id=control.id,
    )
    assert "error" in form and not form.get("record")
    form = call(
        _as(u, u.approver),
        "model_form",
        model="fix.sod.control",
        fields=[{"name": "name"}],
        record_id=control.id,
    )
    assert form.get("record"), form


def test_party_master_plain_user_sees_only_their_own_contact(u, call):
    u.env["res.partner"].create({"name": "RDY Somebody Else"})
    rows = _rows(call(_as(u, u.plain), "model_records", model="res.partner", cols=["name"]))
    assert {r["id"] for r in rows} <= {u.plain.partner_id.id}


def test_report_packs_need_the_module_role(u, call):
    res = call(_as(u, u.plain), "model_report", module="M29", report="sod_results")
    assert "error" in res and not res.get("rows")
    assert call(_as(u, u.approver), "model_report", module="M29", report="sod_results")["rows"]
    # the access review scopes itself: a plain user gets their own line only
    own = call(_as(u, u.plain), "model_report", module="M29", report="access_review")
    assert [r["login"] for r in own["rows"]] == [u.plain.login]
    # the same refusal on the download and in a subscription build
    with pytest.raises(Exception):  # noqa: B017 - AccessError, raised as a 403 by the route
        report_delivery.build(_as(u, u.plain), "M29", "sod_results", "csv", {})


def test_report_export_refuses_a_plain_user(u, call):
    res = call(_as(u, u.plain), "model_report_export", module="M29", report="sod_results")
    assert res["status"] == 403


# ---------------------------------------------------------------- D2 export
def _export(call, env, model, cols, **kw):
    return call(env, "model_list_export", model=model, format="csv", cols=cols, **kw)


def _logs(env, user):
    return env["fix.bi.export.log"].sudo().search([("user_id", "=", user.id)])


def test_plain_user_cannot_export_the_party_master_and_the_attempt_is_logged(u, call):
    res = _export(call, _as(u, u.plain), "res.partner", "name,phone")
    assert res["status"] == 403
    log = _logs(u.env, u.plain)
    assert log and log[0].row_count == 0 and "refused" in log[0].params_json


def test_party_export_needs_the_personal_data_export_permission(u, call):
    # a party-master role (holds read on the party register) without the permission
    steward = _user(u.env, "Steward", PARTY_ROLE)
    assert read_scope.works_model(_as(u, steward), "res.partner")
    assert _export(call, _as(u, steward), "res.partner", "name,phone")["status"] == 403
    exporter = _user(
        u.env,
        "Exporter",
        PARTY_ROLE,
        "cd_rbac_ext.group_personal_data_export",
    )
    tag = "RDYX%d" % next(_SEQ)
    u.env["res.partner"].create({"name": tag, "phone": "01711000123"})
    res = _export(call, _as(u, exporter), "res.partner", "name,phone", search=tag)
    assert res["status"] == 200, res
    assert b"01711000123" in res["data"]  # entitled: unmasked
    log = _logs(u.env, exporter)
    assert log and log[0].row_count == 1 and "'masked': []" in log[0].params_json


def test_personal_columns_are_masked_for_an_exporter_not_entitled_to_them(u, call):
    exporter = _user(u.env, "Narrow", PARTY_ROLE)
    tag = "RDYM%d" % next(_SEQ)
    u.env["res.partner"].create({"name": tag, "phone": "01711000456", "email": "rahim@example.com"})
    # a surface that names its own export permission, which this role holds
    conf = dict(api.SURFACES["res.partner"], export_groups=(PARTY_ROLE,))
    with mock.patch.dict(api.SURFACES, {"res.partner": conf}):
        res = _export(call, _as(u, exporter), "res.partner", "name,phone,email", search=tag)
    assert res["status"] == 200, res
    body = res["data"].decode("utf-8-sig")
    assert tag in body
    assert "01711000456" not in body and "*******0456" in body
    assert "rahim@example.com" not in body and "r***@example.com" in body


def test_a_marketing_export_carries_only_consented_parties(u, call):
    env = u.env
    exporter = _user(
        env,
        "Marketer",
        PARTY_ROLE,
        "cd_rbac_ext.group_personal_data_export",
    )
    tag = "RDYC%d" % next(_SEQ)
    yes = env["res.partner"].create({"name": "%s consented" % tag, "phone": "01711000001"})
    env["res.partner"].create({"name": "%s silent" % tag, "phone": "01711000002"})
    notice = env["fix.transparency.notice"].create(
        {"version": tag, "text_en": "Notice", "text_bn": "বিজ্ঞপ্তি", "purpose_set": "marketing"}
    )
    env["fix.consent"].create(
        {
            "partner_id": yes.id,
            "purpose": "marketing",
            "channel": "sms",
            "proof": "FORM-RDY",
            "notice_version_id": notice.id,
        }
    )
    res = _export(
        call,
        _as(u, exporter),
        "res.partner",
        "name,phone",
        search=tag,
        purpose="marketing",
        channel="sms",
    )
    assert res["status"] == 200, res
    body = res["data"].decode("utf-8-sig")
    assert "%s consented" % tag in body and "%s silent" % tag not in body
    operational = _export(call, _as(u, exporter), "res.partner", "name,phone", search=tag)
    assert "%s silent" % tag in operational["data"].decode("utf-8-sig")
    purposes = [json_purpose(r.params_json) for r in _logs(env, exporter)]
    assert "marketing" in purposes and "operational" in purposes


def json_purpose(params_json):
    for p in ("marketing", "operational"):
        if "'purpose': '%s'" % p in (params_json or ""):
            return p
    return None


def test_the_email_path_applies_the_same_policy(u, call):
    res = call(
        _as(u, u.plain),
        "model_list_email",
        model="res.partner",
        cols="name,phone",
        to="ops@example.com",
        format="xlsx",
    )
    assert "error" in res
    assert _logs(u.env, u.plain)


def test_an_archived_row_lists_when_the_screen_asks_for_it_and_only_in_scope(u, call):
    """Regression 1 Dec 2026: the caller's rows were found as the caller, then
    re-read by a second sudo search that applied active_test again, so a
    screen asking for archived rows (a released vehicle booking, a retired
    van) got none. The caller's search decides activeness; the scope still
    keeps an archived row from a caller who does not work the register."""
    tag = "RDYA%d" % next(_SEQ)
    gone = u.env["res.partner"].create({"name": "%s archived" % tag, "customer_rank": 1})
    gone.active = False
    seller = _user(u.env, "Seller", PARTY_ROLE)
    both = [["id", "=", gone.id], ["active", "in", [True, False]]]

    def listed(user, domain):
        res = call(_as(u, user), "model_records", model="res.partner", cols=["name"], domain=domain)
        return {r["id"] for r in res.get("rows") or []}

    assert listed(seller, both) == {gone.id}
    # not asked for: an archived row stays out, as anywhere in Odoo
    assert listed(seller, [["id", "=", gone.id]]) == set()
    # decision 2: a plain user asking for archived rows still gets none
    assert listed(u.plain, both) == set()


def test_list_scope_domain_json_still_applies_for_a_working_role(u, call):
    tag = "RDYS%d" % next(_SEQ)
    exporter = _user(
        u.env,
        "Scoped",
        PARTY_ROLE,
        "cd_rbac_ext.group_personal_data_export",
    )
    for n in ("alpha", "beta"):
        u.env["res.partner"].create({"name": "%s %s" % (tag, n)})
    res = _export(
        call,
        _as(u, exporter),
        "res.partner",
        "name",
        domain=json.dumps([["name", "ilike", "%s beta" % tag]]),
        search=tag,
    )
    body = res["data"].decode("utf-8-sig")
    assert "%s beta" % tag in body and "%s alpha" % tag not in body


# ---------------------------------------------------------------- KPI refusals
@pytest.mark.parametrize("module", ["M20", "M50", "M53", "M54"])
def test_a_kpi_refusal_is_a_clean_answer_not_a_server_error(u, module, caplog):
    """The finance KPI tiles of a module the caller holds no access to were
    logged at ERROR with a traceback for every plain user who opened the page."""
    import logging

    from odoo.addons.cd_p03_portal.controllers import p03_finance_api as fin

    fn = fin.P03FinanceApiController.finance_kpis
    fn = getattr(fn, "original_endpoint", None) or fn
    caplog.set_level(logging.INFO, logger=fin._logger.name)
    with mock.patch.object(fin, "request", FakeRequest(_as(u, u.plain))):
        out = fn(fin.P03FinanceApiController(), module=module)
    # ERP readiness N5 (1 Dec 2026, decision 2): a basic employee is shown no
    # tile of a module they do not work (it used to be an empty one)
    assert isinstance(out, dict) and not out.get(module)
    mine = [r for r in caplog.records if r.name == fin._logger.name]
    assert not [r for r in mine if r.levelno >= logging.ERROR], [r.getMessage() for r in mine]
