# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - customer area.
#
# Read scope is role-based. A user holding ONLY base.group_user (a basic
# employee) used to read - and in places create, change and delete - this
# area's registers through JSON-RPC, because the model ACL granted
# base.group_user. The rows now grant the role groups that work each
# register; a plain employee keeps read only where the register is not
# sensitive (the next wave moves those), and keeps write only on the
# self-service rows listed in KEPT (each limited by an own-record rule).
# Round 4 (3 Dec 2026) moved the area-data registers among them (scorecard,
# survey throttle, sales sequences / scoring / team, campaign offers,
# creatives, experiments, spend, programmes, capacity checks) to their roles.
#
# Every case runs the real ORM call as the user: a plain employee is refused
# create / write / unlink (and read on a sensitive register); a holder of one
# role group that works the register still reads it (and writes it where the
# role writes).
import itertools

import pytest
from odoo.exceptions import AccessError

CASES = [
    # (model, plain employee keeps read, the rights base.group_user had (rwcu), a role group that works it)
    ("fix.conversation", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.conversation.turn", False, "1111", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.queue", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.disposition", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.routing.rule", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.ivr.flow", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.outbound.list", False, "1111", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.notif.template", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.qa.evaluation", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.wfm.shift", False, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.assistant.dialogue", False, "1000", "cd_contact_centre.group_cc_agent"),
    ("fix.assistant.dataset", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.notif.provider", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.notif.delivery", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.presence.status", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.capacity.profile", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.capacity.assignment", False, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.agent.state", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.agent.state.log", False, "1010", "cd_contact_centre.group_cc_agent"),
    ("fix.routing.workstream", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.routing.ruleset", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.routing.bullseye.ring", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.routing.workitem", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.wfm.adherence", False, "1010", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.script", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.script.step", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.macro", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.knowledge.binding", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.script.completion", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.qa.rubric", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.qa.criterion", True, "1111", "cd_contact_centre.group_cc_supervisor"),
    ("fix.assistant.intent.candidate", False, "1000", "cd_contact_centre.group_cc_agent"),
    ("fix.assistant.ask", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.callback", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.voicemail", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.contact.forecast", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.qa.calibration", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.qa.calibration.line", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.qa.coaching", False, "1110", "cd_contact_centre.group_cc_supervisor"),
    ("fix.cc.channel.preference", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.cc.urgency.challenge", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.assistant.unresolved", False, "1000", "cd_contact_centre.group_cc_agent"),
    ("fix.survey", False, "1110", "cd_cx_feedback.group_cx_officer"),
    ("fix.complaint", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.supplier.scorecard", False, "1110", "cd_cx_feedback.group_cx_officer"),
    ("fix.cx.followup", False, "1111", "cd_contact_centre.group_cc_agent"),
    ("fix.cx.throttle", False, "1111", "cd_cx_feedback.group_cx_manager"),
    ("fix.cx.review", False, "1111", "cd_cx_feedback.group_cx_officer"),
    ("fix.survey.template", True, "1111", "cd_cx_feedback.group_cx_manager"),
    ("fix.survey.question", True, "1111", "cd_cx_feedback.group_cx_manager"),
    ("fix.survey.answer", False, "1110", "cd_cx_feedback.group_cx_officer"),
    ("fix.cx.response.anomaly", False, "1000", "cd_cx_feedback.group_cx_officer"),
    ("fix.cx.rating", False, "1110", "cd_cx_feedback.group_cx_officer"),
    ("fix.complaint.update", False, "1110", "cd_contact_centre.group_cc_agent"),
    ("fix.loyalty.program", True, "1110", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.tier", True, "1110", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.account", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.ledger", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.voucher", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.campaign.hook", False, "1110", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.redemption.stub", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.referral.code", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.point.type", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.affiliation", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.affiliation.member", False, "1111", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.scheme", False, "1110", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.earn.rule", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.burn.rule", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.card", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.event.receipt", False, "1000", "cd_contact_centre.group_cc_agent"),
    ("fix.loyalty.membership", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.benefit", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.wallet", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.wallet.txn", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.voucher.batch", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.stacking.rule", True, "1111", "cd_loyalty.group_loyalty_manager"),
    ("fix.loyalty.referral.event", False, "1110", "cd_loyalty.group_loyalty_officer"),
    ("fix.loyalty.liability.run", False, "1110", "account.group_account_user"),
    ("crm.lead", False, "1111", "sales_team.group_sale_salesman"),
    ("fix.pipeline", True, "1111", "sales_team.group_sale_manager"),
    ("fix.account.assignment", False, "1111", "sales_team.group_sale_salesman"),
    ("fix.account.plan", False, "1111", "sales_team.group_sale_salesman"),
    ("fix.qbr", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.qbr.action", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.renewal", False, "1111", "sales_team.group_sale_salesman"),
    ("fix.forecast.snapshot", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.account", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.account.stakeholder", False, "1111", "sales_team.group_sale_salesman"),
    ("fix.crm.sequence", False, "1111", "sales_team.group_sale_manager"),
    ("fix.crm.sequence.step", True, "1111", "sales_team.group_sale_manager"),
    ("fix.crm.sequence.enrolment", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.crm.score.model", False, "1111", "sales_team.group_sale_manager"),
    ("fix.crm.score.factor", False, "1111", "sales_team.group_sale_manager"),
    ("fix.sales.activity", False, "1110", "sales_team.group_sale_salesman"),
    ("fix.lead.qualification", False, "1010", "sales_team.group_sale_salesman"),
    ("fix.opportunity.team", False, "1111", "sales_team.group_sale_manager"),
    ("fix.sales.quota", False, "1000", "sales_team.group_sale_salesman"),
    ("fix.account.eligibility", False, "1000", "sales_team.group_sale_salesman"),
    ("fix.party.role", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.hierarchy", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.identity.document", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.consent", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.dedup.rule", True, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.transparency.notice", True, "1110", "cd_party_master.group_party_dpo"),
    ("fix.otp.log", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.registration.approval", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.duplicate", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.merge", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.quality", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.rights.request", False, "1110", "cd_party_master.group_party_data_steward"),
    # round 6 (CX4 residue): a marketing / party register now
    ("fix.segment", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.segment.membership", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.bd.address", True, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.dedup.job", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.repoint.log", False, "1000", "cd_party_master.group_party_data_steward"),
    ("fix.party.import.batch", False, "1000", "cd_party_master.group_party_data_steward"),
    ("fix.party.import.line", False, "1000", "cd_party_master.group_party_data_steward"),
    ("fix.processing.record", False, "1000", "cd_party_master.group_party_data_steward"),
    ("fix.contact.point", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.relationship", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.party.contact.role", False, "1110", "cd_party_master.group_party_data_steward"),
    ("fix.campaign", False, "1110", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.response", False, "1110", "cd_campaign.group_marketing_manager"),
    # round 6 (CX4 residue): a marketing / party register now
    ("fix.campaign.journey", False, "1111", "cd_campaign.group_marketing_manager"),
    # round 6 (CX4 residue): a marketing / party register now
    ("fix.campaign.trigger", False, "1111", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.offer", False, "1111", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.creative", False, "1111", "cd_campaign.group_marketing_manager"),
    # round 6 (CX4 residue): a marketing / party register now
    ("fix.campaign.ad", False, "1111", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.experiment", False, "1111", "cd_campaign.group_marketing_manager"),
    ("fix.dnd.registry", False, "1000", "cd_campaign.group_marketing_manager"),
    # round 6 (CX4 residue): a marketing / party register now
    ("fix.campaign.journey.step", False, "1111", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.journey.member", False, "1110", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.touch", False, "1000", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.spend", False, "1110", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.programme", False, "1110", "cd_campaign.group_marketing_manager"),
    ("fix.campaign.capacity.check", False, "1110", "cd_campaign.group_marketing_manager"),
    ("fix.attribution.result", False, "1000", "cd_campaign.group_marketing_manager"),
    ("fix.storefront.order.change", False, "1010", "cd_storefront.group_fix_storefront_operator"),
    (
        "fix.storefront.recovery.attempt",
        False,
        "1110",
        "cd_storefront.group_fix_storefront_operator",
    ),
    (
        "fix.storefront.service.booking",
        False,
        "1010",
        "cd_storefront.group_fix_storefront_operator",
    ),
    ("fix.partner.conflict", False, "1110", "cd_partner.group_fix_channel_officer"),
]

KEPT = [
    # (model, rights a plain employee keeps: self-service, own-record rule)
    # the M64 maker step: any employee proposes a master-data change; reads
    # and edits only their own proposals (fix_acl_self_service_rules.xml +
    # the A12 E5 rules), a domain steward applies it
    ("fix.mdm.change.request", ("read", "write", "create")),
    ("fix.mdm.parameter.change", ("read", "write", "create")),
    ("fix.mdm.change.batch", ("read", "write", "create")),
    ("fix.mdm.change.batch.line", ("read", "write", "create", "unlink")),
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
                "name": "ACL customer %d" % n,
                "login": "acl.cx.%d@acl.test" % n,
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


def test_a_proposer_reads_only_their_own_master_data_proposals(odoo_env, plain):
    """A proposal carries the proposed values (a customer's phone): a basic
    employee reads their own, a domain steward reads every one."""
    partner = odoo_env["res.partner"].create({"name": "ERPRDY MDM proposal target"})
    steward = _user(odoo_env, ["cd_entity_config.group_mdm_domain_steward"])
    vals = {
        "title": "Correct the phone",
        "model_name": "res.partner",
        "record_id": partner.id,
        "proposed_changes": '{"phone": "01711000999"}',
    }
    CR = odoo_env["fix.mdm.change.request"]
    theirs = CR.with_user(steward).create(dict(vals))
    mine = CR.with_user(plain).create(dict(vals))
    seen = CR.with_user(plain).search([("id", "in", (theirs | mine).ids)])
    assert seen == mine
    assert CR.with_user(steward).search([("id", "in", (theirs | mine).ids)]) == theirs | mine
