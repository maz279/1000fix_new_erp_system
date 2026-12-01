# A02 lead gaps (1 Dec 2026): M04-N9 leftovers - the blind count, closed at
# the API.
#
# S1 made the drawer SCREENS blind: while a shift is open or being counted,
# its cashiers see "*_shown" text instead of the expected closing and the
# takings / refunds / cash-out totals that add up to it (only a Branch Manager
# who did not handle the cash sees them). Two holes stayed:
#   (a) the Drawer Movements list showed every movement's amount, so the
#       cashier summed the takings and knew the expected closing;
#   (b) the raw fields themselves (expected_closing, variance, the four
#       running totals) were still readable through the ORM / JSON-RPC and
#       the workspace's generic record and form reads (which run sudo), and
#       the running totals' chatter tracking printed every change.
#
# Here the same rule (_fd_count_is_blind: live shift, the caller is not an
# independent Branch Manager) decides what the CALLER may read, whatever env
# the read runs in (the workspace reads sudo on the caller's behalf):
#   - read / search_read / web_read (all through _read_format) return the
#     blind figures as False; a movement's amount likewise, except a cash-out
#     the caller recorded himself (he typed it);
#   - grouping, filtering and exporting by those fields are refused to a
#     caller who could be counting blind (not a Branch Manager, not Finance);
#   - the workspace form read masks them (_p03_mask_form_values);
#   - the running totals are no longer tracked in the chatter (the movement
#     ledger is their audit trail, FR-FRD-015).
# Code keeps reading the real values by attribute (computations, postings,
# reports), and the superuser (crons, the system) is never masked.
from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain

from .fix_cash_movement import MANUAL_TYPES
from .fix_cash_shift import GROUP_MANAGER, LIVE_STATES

SHIFT_BLIND_RAW = frozenset(
    {
        "expected_closing",
        "variance",
        "cash_payments",
        "cash_refunds",
        "cash_advances",
        "field_cash_deposited",
    }
)
MOVEMENT_BLIND_RAW = frozenset({"amount"})
FINANCE_GROUPS = ("account.group_account_user", "account.group_account_manager")
REFUSAL = (
    "The drawer figures are hidden from the cashiers until the count is confirmed (blind "
    "count, M04-N9): they cannot be grouped, filtered or exported by %s. A Branch Manager "
    "who did not handle the cash, or Finance, reads them."
)


def _caller(records):
    """The user a read is made for (sudo keeps the caller's uid)."""
    return records.env.user


def _unmasked(records) -> bool:
    return records.env.uid == SUPERUSER_ID


def _may_query_figures(user) -> bool:
    """Who may group / filter / export by the blind figures: a Branch Manager
    or Finance (a cashier counting blind could bisect the expected closing)."""
    if user.id == SUPERUSER_ID or user._is_superuser():
        return True
    return user.has_group(GROUP_MANAGER) or any(user.has_group(g) for g in FINANCE_GROUPS)


def _fields_in(domain) -> set:
    try:
        return {
            str(cond.field_expr).split(".")[0] for cond in Domain(domain or []).iter_conditions()
        }
    except Exception:  # an unparsable domain is refused by the ORM itself
        return set()


def _spec_fields(specs) -> set:
    return {str(s).split(":")[0].split(".")[0] for s in (specs or ())}


class FixCashShiftBlindRead(models.Model):
    _inherit = "fix.cash.shift"

    # the running totals printed every change in the chatter while blind
    cash_payments = fields.Monetary(tracking=False)
    cash_refunds = fields.Monetary(tracking=False)
    cash_advances = fields.Monetary(tracking=False)
    field_cash_deposited = fields.Monetary(tracking=False)

    def _fd_blind_for(self, user) -> bool:
        """_fd_count_is_blind for `user`, whatever env the read runs in."""
        self.ensure_one()
        if user.id == SUPERUSER_ID:
            return False
        rec = self.sudo()
        if not rec.id or rec.state not in LIVE_STATES:
            return False
        independent = user.has_group(GROUP_MANAGER) and user not in rec._fd_cash_handlers()
        return not independent

    def _fd_count_is_blind(self) -> bool:
        """S1's rule for the CALLER even when the read runs sudo on his behalf
        (the workspace list and form reads): the "*_shown" figures of a P03
        list were computed under sudo, where S1's check answered "not blind"."""
        self.ensure_one()
        return self._fd_blind_for(self.env.user)

    def _fd_blind_ids(self, user) -> set:
        return {rec.id for rec in self if rec._fd_blind_for(user)}

    def _read_format(self, fnames, load="_classic_read"):
        result = super()._read_format(fnames, load=load)
        hidden = SHIFT_BLIND_RAW.intersection(fnames)
        if not hidden or _unmasked(self):
            return result
        blind = self._fd_blind_ids(_caller(self))
        for vals in result:
            if vals.get("id") in blind:
                for name in hidden:
                    vals[name] = False
        return result

    def _p03_mask_form_values(self, values):
        """The workspace form read (sudo, by attribute) masks like a read."""
        self.ensure_one()
        if not _unmasked(self) and self._fd_blind_for(_caller(self)):
            for name in SHIFT_BLIND_RAW.intersection(values):
                values[name] = None
        return values

    def _p03_check_domain(self, domain):
        """A client-supplied workspace filter (the generic list reads sudo)."""
        used = SHIFT_BLIND_RAW.intersection(_fields_in(domain))
        if used and not _may_query_figures(_caller(self)):
            raise AccessError(REFUSAL % ", ".join(sorted(used)))

    @api.model
    def _read_group(
        self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None
    ):
        if not self.env.su:
            used = SHIFT_BLIND_RAW.intersection(
                _spec_fields(groupby) | _spec_fields(aggregates) | _fields_in(having)
            )
            if used and not _may_query_figures(self.env.user):
                raise AccessError(REFUSAL % ", ".join(sorted(used)))
        return super()._read_group(
            domain, groupby, aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, **kwargs):
        if not self.env.su:
            used = SHIFT_BLIND_RAW.intersection(_fields_in(domain))
            if used and not _may_query_figures(self.env.user):
                raise AccessError(REFUSAL % ", ".join(sorted(used)))
        return super()._search(domain, offset=offset, limit=limit, order=order, **kwargs)

    def export_data(self, fields_to_export):
        used = SHIFT_BLIND_RAW.intersection(str(f).split("/")[0] for f in (fields_to_export or []))
        if used and not _unmasked(self) and self._fd_blind_ids(_caller(self)):
            raise AccessError(REFUSAL % ", ".join(sorted(used)))
        return super().export_data(fields_to_export)


class FixCashMovementBlindRead(models.Model):
    _inherit = "fix.cash.movement"

    amount_shown = fields.Char(
        string="Amount",
        compute="_compute_amount_shown",
        help="M04-N9: the amount, hidden from the drawer's cashiers while the drawer is "
        "counted blind (except a cash-out they recorded themselves).",
    )

    def _fd_hidden_ids(self, user) -> set:
        """The movements whose amount `user` may not read: those of a drawer
        he counts blind, except a cash-out he recorded himself."""
        if user.id == SUPERUSER_ID:
            return set()
        recs = self.sudo().filtered("id")
        blind_shifts = recs.mapped("shift_id")._fd_blind_ids(user)
        return {
            rec.id
            for rec in recs
            if rec.shift_id.id in blind_shifts
            and not (rec.movement_type in MANUAL_TYPES and rec.recorded_by_id == user)
        }

    def _fd_amount_hidden_for(self, user) -> bool:
        self.ensure_one()
        return self.id in self._fd_hidden_ids(user)

    @api.depends_context("uid")
    @api.depends("amount", "shift_id.state", "movement_type", "recorded_by_id")
    def _compute_amount_shown(self):
        Shift = self.env["fix.cash.shift"]
        hidden = set() if _unmasked(self) else self._fd_hidden_ids(self.env.user)
        for rec in self:
            masked = rec.id in hidden if rec.id else False
            rec.amount_shown = Shift.BLIND_TEXT if masked else f"{rec.amount or 0.0:,.2f}"

    def _read_format(self, fnames, load="_classic_read"):
        result = super()._read_format(fnames, load=load)
        if "amount" not in fnames or _unmasked(self):
            return result
        hidden = self._fd_hidden_ids(_caller(self))
        for vals in result:
            if vals.get("id") in hidden:
                vals["amount"] = False
        return result

    def _p03_mask_form_values(self, values):
        self.ensure_one()
        if "amount" in values and not _unmasked(self) and self._fd_amount_hidden_for(_caller(self)):
            values["amount"] = None
        return values

    def _p03_check_domain(self, domain):
        if "amount" in _fields_in(domain) and not _may_query_figures(_caller(self)):
            raise AccessError(REFUSAL % "amount")

    @api.model
    def _read_group(
        self, domain, groupby=(), aggregates=(), having=(), offset=0, limit=None, order=None
    ):
        if not self.env.su:
            used = MOVEMENT_BLIND_RAW.intersection(
                _spec_fields(groupby) | _spec_fields(aggregates) | _fields_in(having)
            )
            if used and not _may_query_figures(self.env.user):
                raise AccessError(REFUSAL % "amount")
        return super()._read_group(
            domain, groupby, aggregates, having=having, offset=offset, limit=limit, order=order
        )

    @api.model
    def _search(self, domain, offset=0, limit=None, order=None, **kwargs):
        if (
            not self.env.su
            and "amount" in _fields_in(domain)
            and not _may_query_figures(self.env.user)
        ):
            raise AccessError(REFUSAL % "amount")
        return super()._search(domain, offset=offset, limit=limit, order=order, **kwargs)

    def export_data(self, fields_to_export):
        if (
            any(str(f).split("/")[0] == "amount" for f in (fields_to_export or []))
            and not _unmasked(self)
            and self._fd_hidden_ids(_caller(self))
        ):
            raise AccessError(REFUSAL % "amount")
        return super().export_data(fields_to_export)
