# ERP readiness ACL wave (1 Dec 2026), owner decision 2 - supply area.
#
# Read scope is role-based. A user holding ONLY base.group_user (a basic
# employee) used to read - and in places create, change and delete - this
# area's registers through JSON-RPC, because the model ACL granted
# base.group_user. The rows now grant the role groups that work each
# register; a plain employee keeps read only where the register is not
# sensitive (the next wave moves those), and keeps write only on the
# self-service rows listed in KEPT (each limited by an own-record rule).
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
    # int5 (owner decision, decided): a requester reads the orders of their OWN
    # requisitions - a read row limited by a global rule, never the register
    ("fix.purchase.order", True, "1000", "cd_requisition.group_fix_procurement_buyer"),
    ("fix.purchase.order.line", True, "1000", "cd_requisition.group_fix_procurement_buyer"),
    ("fix.purchase.receipt", False, "1000", "cd_requisition.group_fix_procurement_buyer"),
    ("fix.purchase.receipt.line", False, "1000", "cd_requisition.group_fix_procurement_buyer"),
    ("fix.discount.approval", False, "1110", "cd_quotation.group_quotation_user"),
    ("fix.quotation", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quote.review", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender.requirement", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender.bond", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender.variation", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.billing.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.handoff", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.contract.scope.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.template", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.template.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.template.billing", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.delivery", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.counter", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.counter.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.sales.proforma", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.sales.proforma.line", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.discount.reason", True, "1111", "cd_quotation.group_quotation_manager"),
    ("fix.quotation.standard.term", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.term", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.credit.override", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.legal.hold", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.estimate.review", False, "1110", "cd_quotation.group_quotation_user"),
    ("fix.tender.document", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.tender.outcome", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.quotation.entitlement", False, "1000", "cd_quotation.group_quotation_user"),
    ("fix.rate.card", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.book", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.version", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.floor", False, "1100", "cd_rate_card.group_pricing_officer"),
    ("fix.promotion", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.simulation", False, "1110", "cd_rate_card.group_pricing_officer"),
    ("fix.discount.policy", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.change", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.brand.reimbursement.rate", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.parts.price.scheme", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.parts.price.band", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.adjustment", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.mass.change", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.mass.change.line", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.override", False, "1110", "cd_rate_card.group_pricing_officer"),
    ("fix.price.break", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.channel.differential", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.override.log", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.price.review", False, "1000", "cd_rate_card.group_pricing_officer"),
    ("fix.contract", False, "1000", "cd_contract_core.group_contract_officer"),
    ("fix.contract.billing.period", False, "1000", "cd_contract_core.group_contract_officer"),
    ("fix.contract.renewal", False, "1000", "cd_contract_core.group_contract_officer"),
    ("fix.contract.coverage.rule", False, "1000", "cd_contract_core.group_contract_officer"),
    ("fix.subscription", False, "1000", "cd_subscription.group_subscription_officer"),
    ("fix.subscription.charge", False, "1000", "cd_subscription.group_subscription_officer"),
    ("fix.stock.transfer.line", False, "1000", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.count", False, "1000", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.count.line", False, "1000", "cd_wms_structure.group_storekeeper"),
    ("fix.stock.quarantine", False, "1000", "cd_wms_structure.group_storekeeper"),
    ("fix.consignment", False, "1010", "cd_consignment.group_fix_logistics_hub"),
    ("fix.damage.claim", False, "1110", "cd_consignment.group_fix_logistics_hub"),
    ("fix.brand", True, "1110", "cd_catalogue.group_catalogue_officer"),
    ("fix.device.model", True, "1110", "cd_catalogue.group_catalogue_officer"),
    ("fix.tradein.request", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurbishment", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.valuation", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.provenance", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.grade", True, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurb.qa", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.harvest", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.warranty", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.price.grid", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.bulk.buyback", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.bulk.buyback.asset", False, "1111", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.tradein.intake.check", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurb.qa.test", False, "1111", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurb.return", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurb.writeoff", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.refurb.markdown", False, "1110", "cd_tradein.group_tradein_valuation_manager"),
    ("fix.ewaste.collection", False, "1110", "cd_ewaste.group_ewaste_dispatcher"),
    # round 4 (3 Dec 2026): the e-waste event, corporate disposal and donation
    # registers moved to the e-waste roles
    ("fix.ewaste.event", False, "1110", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.collection.point", True, "1110", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.collection.point.limit", True, "1111", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.corporate.disposal", False, "1110", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.corporate.disposal.line", False, "1111", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.ewaste.donation", False, "1110", "cd_ewaste.group_ewaste_dispatcher"),
    ("fix.data.wipe.request", False, "1110", "cd_data_case.group_data_recovery_operator"),
    ("fix.rental.reservation", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.damage", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.asset", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.kit", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.deposit", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.condition", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.turnaround", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.charge.approval", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.exposure.override", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.extension", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.condition.photo", False, "1111", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.loss", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.swap", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.pm.plan", False, "1111", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.redeployment", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.deposit.reduction", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
    ("fix.rental.retirement", False, "1110", "cd_rental_asset.group_rental_fleet_manager"),
]

KEPT = [
    # (model, rights a plain employee keeps: self-service, own-record rule)
    (
        "fix.requisition",
        ("read", "write", "create"),
    ),  # self-service purchase requisition: any employee raises one;
    # int5: the requester confirms the service received on their own
    # requisition's order (BRU-PRO-19), row-limited by a global rule
    ("fix.purchase.service.entry", ("read", "write", "create")),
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
                "name": "ACL supply %d" % n,
                "login": "acl.scm.%d@acl.test" % n,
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
