# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - governance area.
#
# Read scope is role-based. A user holding ONLY base.group_user (a basic
# employee) used to read - and in places create, change and delete - this
# area's registers through JSON-RPC, because the model ACL granted
# base.group_user. The rows now grant the role groups that work each
# register; a plain employee keeps read only where the register is not
# sensitive (the next wave moves those), and keeps write only on the
# self-service rows listed in KEPT (each limited by an own-record rule).
# Round 4 (3 Dec 2026) moved the area-data registers among them (frameworks,
# risk treatments / events, policy exceptions, document distribution and
# evidence packs, knowledge capture, data runs, the QMS audit, review, RCA and
# COPQ registers) to the roles that work them.
#
# Every case runs the real ORM call as the user: a plain employee is refused
# create / write / unlink (and read on a sensitive register); a holder of one
# role group that works the register still reads it (and writes it where the
# role writes).
import itertools

import pytest
from odoo.exceptions import AccessError

CASES = [
    # round-3 D5: the SoD tests, the risk register and the GRC SoD rules are
    # no longer read by a plain employee
    # (SVC3-2: and neither the device, warranty, history and components)
    # (model, plain employee keeps read, the rights base.group_user had (rwcu), a role group that works it)
    ("fix.sod.test", False, "1110", "cd_rbac_ext.group_security_officer"),
    ("fix.jml.event", False, "1110", "hr.group_hr_user"),
    ("fix.jml.permission.line", False, "1100", "cd_rbac_ext.group_access_approver"),
    ("fix.risk.register", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.control", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.compliance.framework", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.compliance.obligation", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.audit.finding", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.grc.control.test", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.grc.sod.rule", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.grc.licence", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.grc.policy", True, "1110", "cd_grc.group_grc_officer"),
    ("fix.grc.pdpa", True, "1110", "cd_grc.group_grc_officer"),
    ("fix.risk.treatment", False, "1100", "cd_grc.group_grc_officer"),
    ("fix.risk.event", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.compliance.obligation.occurrence", False, "1100", "cd_grc.group_grc_officer"),
    ("fix.grc.policy.exception", False, "1110", "cd_grc.group_grc_officer"),
    ("fix.document.template", True, "1110", "cd_document_core.group_document_controller"),
    ("fix.document.distribution", False, "1110", "cd_document_core.group_document_controller"),
    ("fix.evidence.pack", False, "1110", "cd_document_core.group_document_controller"),
    ("fix.evidence.pack.requirement", False, "1111", "cd_document_core.group_document_controller"),
    ("fix.external.release", False, "1110", "cd_document_core.group_document_controller"),
    ("fix.knowledge.article", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.tree", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.media", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.bulletin", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.review", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.capture", False, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.tree.node", True, "1111", "cd_knowledge.group_knowledge_publisher"),
    ("fix.knowledge.link", True, "1110", "cd_knowledge.group_knowledge_publisher"),
    ("fix.esignature.envelope", True, "1110", "cd_document_core.group_document_controller"),
    ("fix.esignature.signer", True, "1111", "cd_document_core.group_document_controller"),
    ("fix.esignature.wet.signature", False, "1110", "cd_document_core.group_document_controller"),
    ("fix.data.pipeline", True, "1110", "cd_metric_registry.group_data_governance_officer"),
    ("fix.data.run", False, "1110", "cd_metric_registry.group_data_governance_officer"),
    ("fix.ml.inference.run", False, "1110", "cd_ml_services.group_ml_data_scientist"),
    ("fix.predictive.maintenance", False, "1110", "cd_stream_registry.group_iot_operator"),
    ("fix.iot.downsample", False, "1110", "cd_stream_registry.group_iot_operator"),
    ("fix.iot.action", False, "1110", "cd_stream_registry.group_iot_operator"),
    ("fix.iot.consent", False, "1110", "cd_stream_registry.group_iot_consent_officer"),
    ("fix.iot.retention.change", False, "1110", "cd_stream_registry.group_iot_admin"),
    ("fix.iot.action.part", False, "1111", "cd_stream_registry.group_iot_operator"),
    ("fix.site.pm", False, "1110", "cd_facility.group_facility_manager"),
    ("fix.site.safety", True, "1110", "cd_facility.group_facility_manager"),
    ("fix.equipment", False, "1100", "cd_equipment_register.group_equipment_custodian"),
    ("fix.calibration", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.calibration.reading", False, "1010", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.issue", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.transfer", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    (
        "fix.equipment.verification",
        False,
        "1110",
        "cd_equipment_register.group_equipment_custodian",
    ),
    ("fix.equipment.oos", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.pm", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.usage", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.loss", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.audit", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.audit.line", False, "1111", "cd_equipment_register.group_equipment_custodian"),
    ("fix.equipment.retirement", False, "1110", "cd_equipment_register.group_equipment_custodian"),
    ("fix.device", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.warranty", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.history", False, "1010", "cd_device_registry.group_device_registry_user"),
    ("fix.device.estate", True, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.pm", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.condition", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.identity", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.custody", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.component", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.bulk.load", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.label", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.accessory", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.configuration", True, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.estate.node", True, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.estate.placement", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.device.eol.decision", False, "1111", "cd_device_registry.group_device_registry_user"),
    ("fix.device.quality.issue", False, "1110", "cd_device_registry.group_device_registry_user"),
    ("fix.maintenance.demand", False, "1100", "cd_facility.group_facility_manager"),
    ("fix.internal.audit", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.policy", True, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.process", True, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.review", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.copq", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.objective", True, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.change.assessment", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.rca", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.audit.programme", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.audit.finding", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    ("fix.qms.evidence.release", False, "1110", "cd_qms_process.group_qms_quality_manager"),
    # lead 1 Dec (platform probe): the key register is the security admin roles' only
    ("fix.encryption.key", False, "1000", "cd_rbac_ext.group_key_custodian"),
]

KEPT = [
    # (model, rights a plain employee keeps: self-service, own-record rule)
    # an employee reports a site security incident / logs an outage or a
    # generator test, and edits only their own (own-record rule)
    ("fix.site.incident", ("read", "write", "create")),
    ("fix.site.outage", ("read", "write", "create")),
    ("fix.site.power.test", ("read", "write", "create")),
    # a driver logs a service falling due on their vehicle (own-record rule)
    ("fix.vehicle.pm", ("read", "write", "create")),
    # an employee asks for an SoD exception / an administrator for their own
    # privileged session (own-record rules; the approval stays a role's)
    ("fix.sod.mitigation", ("read", "write", "create")),
    ("fix.privileged.session", ("read", "write", "create")),
    (
        "fix.workflow.task",
        ("read", "write"),
    ),  # an approver decides the inbox task assigned to them (own-rec
    (
        "fix.approval.substitution",
        ("read", "write", "create"),
    ),  # an approver delegates their own approvals while absent (own-
    (
        "fix.access.request",
        ("read", "write", "create"),
    ),  # an employee requests access for themselves (own-record rule
    (
        "fix.security.incident",
        ("read", "create"),
    ),  # any employee reports a security incident (existing rule: own
    (
        "fix.vulnerability",
        ("read", "create"),
    ),  # any employee reports a vulnerability (existing rule: reporte
    (
        "fix.grc.policy.attestation",
        ("read", "create"),
    ),  # an employee attests a policy for themselves (own-record rule
    (
        "fix.document",
        ("read", "write", "create"),
    ),  # an employee files evidence on the records they work, a porta
    (
        "fix.document.acknowledgement",
        ("read", "write"),
    ),  # a recipient acknowledges a distributed document (own-record
    (
        "fix.knowledge.bulletin.recipient",
        ("read", "write", "create"),
    ),  # a recipient acknowledges a bulletin (own-record rule in secu
    (
        "fix.knowledge.feedback",
        ("read", "create"),
    ),  # an employee rates an article they used (own-record rule in s
    (
        "fix.itsm.ticket",
        ("read", "create"),
    ),  # an employee raises own IT tickets (existing rule: an employe
    (
        "fix.hse.incident",
        ("read", "write", "create"),
    ),  # any worker reports an incident (A09 rule: own reports unless
    (
        "fix.hse.loneworker",
        ("read", "write", "create"),
    ),  # a lone worker runs their own check-in session (A09 rule)
    (
        "fix.hse.roadcheck",
        ("read", "write", "create"),
    ),  # a driver records their own road check (A09 rule)
    (
        "fix.hse.work.refusal",
        ("read", "write", "create"),
    ),  # a worker records their own right-to-refuse (A09 rule)
    (
        "fix.facility.work.order",
        ("read", "write", "create"),
    ),  # any employee reports a fault; own-record rule
    ("fix.ncr", ("read", "write", "create")),  # any employee raises a nonconformity; own rule
    ("fix.capa", ("read", "write")),  # the CAPA owner works it; own rule
    ("fix.capa.action", ("read", "write")),  # the action owner completes it; own rule
    ("fix.qms.review.action", ("read", "write")),  # the action owner completes it; own rule
    (
        "fix.hse.permit",
        ("read", "write", "create"),
    ),  # a worker requests a permit for own work; A09 rule
    (
        "fix.hse.location.hazard",
        ("read", "write", "create"),
    ),  # a field worker reports a site hazard; A09 rule
    ("fix.data.incident", ("read", "write", "create")),  # anyone reports a data incident; own rule
    ("fix.vehicle.check", ("read", "write", "create")),  # driver / reporter self-service; own rule
    ("fix.vehicle.defect", ("read", "write", "create")),  # driver / reporter self-service; own rule
    (
        "fix.vehicle.accident",
        ("read", "write", "create"),
    ),  # driver / reporter self-service; own rule
    ("fix.vehicle.fuel", ("read", "write", "create")),  # driver / reporter self-service; own rule
    (
        "fix.vehicle.offroad",
        ("read", "write", "create"),
    ),  # driver / reporter self-service; own rule
]

_SEQ = itertools.count(1)
_MISSING_ID = 2_000_000_000


def _user(env, groups=()):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ACL governance %d" % n,
                "login": "acl.gov.%d@acl.test" % n,
                "group_ids": [(6, 0, ids)],
            }
        )
    )


def _target(env, model):
    """An existing row when there is one, else an id no row has: the ACL is
    checked before the row is looked up, so either proves the refusal."""
    rec = env[model].sudo().with_context(active_test=False).search([], limit=1)
    return env[model].browse(rec.id or _MISSING_ID)


@pytest.fixture
def plain(odoo_env):
    user = _user(odoo_env)
    baseline = set(odoo_env.ref("base.group_user").all_implied_ids.ids)
    assert set(user.all_group_ids.ids) <= baseline, "the plain employee must hold nothing else"
    return user


def _acl_refuses(model, right):
    if model is None:
        return False
    try:
        model.check_access(right)
    except AccessError:
        return True
    return False


def _refused(call, model=None, right=None):
    """True when the ORM refuses the call on access rights. A model whose
    override raises a business error, or returns early, before the ORM's
    access check (a create that validates first, an empty write) is then
    asked the same question by the ORM's own check_access(right). The
    savepoint keeps the transaction usable either way."""
    try:
        with _CR[0].savepoint():
            call()
    except AccessError:
        return True
    except Exception:  # a business refusal raised before the ACL check
        return _acl_refuses(model, right)
    return _acl_refuses(model, right)


_CR = [None]


@pytest.fixture(autouse=True)
def _cursor(odoo_env):
    _CR[0] = odoo_env.cr
    yield
    _CR[0] = None


def test_plain_employee_cannot_change_any_register(odoo_env, plain):
    """create / write / unlink as a basic employee: refused on every register."""
    allowed = []
    for model, _plain_reads, _perms, _role in CASES:
        Model = odoo_env[model].with_user(plain)
        target = _target(odoo_env, model).with_user(plain)
        for op, call in (
            ("create", lambda M=Model: M.create({})),
            ("write", lambda t=target: t.write({})),
            ("unlink", lambda t=target: t.unlink()),
        ):
            if not _refused(call, Model, op):
                allowed.append("%s.%s" % (model, op))
    assert not allowed, "a plain employee may still change: %s" % ", ".join(allowed)


def test_plain_employee_read_scope(odoo_env, plain):
    """Read: refused on a sensitive register, kept (for the next wave) on the rest."""
    wrong = []
    for model, plain_reads, _perms, _role in CASES:
        Model = odoo_env[model].with_user(plain)
        refused = _refused(lambda M=Model: M.search([], limit=1))
        if refused == plain_reads:
            wrong.append("%s (%s)" % (model, "refused" if refused else "readable"))
    assert not wrong, "read scope wrong for a plain employee: %s" % ", ".join(wrong)


def test_role_holders_still_work_their_registers(odoo_env):
    """One holder of a role that works each register still reads it, and
    creates / writes it where the role writes."""
    holders, failed = {}, []
    for model, _plain_reads, perms, role in CASES:
        holder = holders.get(role) or holders.setdefault(role, _user(odoo_env, [role]))
        Model = odoo_env[model].with_user(holder)
        rights = ["read"] + [
            r for r, p in zip(("write", "create"), perms[1:3], strict=False) if p == "1"
        ]
        if _refused(lambda M=Model: M.search([], limit=1)):
            failed.append("%s read (%s)" % (model, role))
        for right in rights:
            if _refused(lambda M=Model, r=right: M.check_access(r)):
                failed.append("%s %s (%s)" % (model, right, role))
    assert not failed, "role holders lost access: %s" % ", ".join(failed)


def test_self_service_rows_kept(odoo_env, plain):
    """The self-service rows a basic employee keeps (each one row-limited by
    an own-record rule)."""
    lost = []
    for model, rights in KEPT:
        Model = odoo_env[model].with_user(plain)
        for right in rights:
            if _refused(lambda M=Model, r=right: M.check_access(r)):
                lost.append("%s %s" % (model, right))
    assert not lost, "self-service lost: %s" % ", ".join(lost)


# ---------------------------------------------------------------------------
# A kept self-service row is limited to the employee's own rows: an employee
# raises and edits their own access request, never a colleague's; the Access
# Approver works every request.
def test_access_request_is_own_record_self_service(odoo_env, plain):
    env = odoo_env
    role = env["fix.role"].search([], limit=1)
    assert role, "the test database has an M29 role"
    request_type = env["fix.access.request"]._fields["request_type"].selection
    request_type = (
        request_type(env["fix.access.request"]) if callable(request_type) else request_type
    )
    mine = (
        env["fix.access.request"]
        .with_user(plain)
        .create(
            {
                "request_type": request_type[0][0],
                "user_id": plain.id,
                "role_id": role.id,
                "reason": "need the M15 screens",
            }
        )
    )
    mine.with_user(plain).write({"reason": "need the M15 screens (edited)"})
    # the own-record rule: a colleague may not change it, the Access Approver may
    colleague = _user(env)
    with pytest.raises(AccessError):
        mine.with_user(colleague).check_access("write")
    with pytest.raises(AccessError):
        mine.with_user(colleague).unlink()
    approver = _user(env, ["cd_rbac_ext.group_access_approver"])
    mine.with_user(approver).check_access("write")
