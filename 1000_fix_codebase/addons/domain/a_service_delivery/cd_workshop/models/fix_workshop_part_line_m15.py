# fix.workshop.part.line — A06 M15-10: a fitted spare part leaves the M15 ledger.
#
# A06 workflow audit (2026-11-03) M15-10: the workshop's part lines never
# called M15, so a part fitted on the bench left no trace in the spare-parts
# ledger while M15 issues carried a free-text job reference. The A02 build
# (CD-M31-02) validates an Odoo stock.move where a workshop names an Odoo
# stock location; the company's spare parts, though, live in M15's own ledger
# (fix.stock.onhand). So when the line's product is an M15 spare part
# (fix.spare.part.product_id), consuming the line issues it from the
# workshop's M15 store through M15's own issue
# (fix.stock.consumption.action_scan_and_consume): average cost, location
# bucket, serial control and the job link all apply, and the line keeps the
# issue it caused. A product that is not an M15 part is unchanged unless
# cd_workshop.m15_issue_required is on.
#
# A06 ERP audit (20 Nov 2026), owner decision D3:
#   A06/A08 the store is the workshop's own M15 store when it is of the job's
#           warranty status, else the branch hub's one store of that status
#           (M15 decides, refusing ambiguity), and the job's reservation is
#           drawn first;
#   X23     Reserve holds the part in M15 (a fix.stock.reservation for the job),
#           Release gives it back;
#   X24     an M15 part never leaves through an Odoo stock.move: M15 is its
#           ledger, so the workshop's Odoo location is not used for it.
from odoo import fields, models
from odoo.exceptions import UserError

M15_REQUIRED_PARAM = "cd_workshop.m15_issue_required"


class FixWorkshopM15Store(models.Model):
    _inherit = "fix.workshop"

    m15_location_id = fields.Many2one(
        "fix.stock.location",
        string="M15 Parts Store",
        domain="[('location_type', 'in', ('branch', 'central'))]",
        help="The M15 spare-parts location this workshop's bench issues from. Empty: "
        "the branch hub's one store of the job's warranty status (D3).",
    )
    m15_warranty_location_id = fields.Many2one(
        "fix.stock.location",
        string="M15 Warranty Parts Store",
        domain="[('location_type', 'in', ('branch', 'central')), ('stock_type', '=', 'warranty')]",
        help="D3: the warranty store this workshop's warranty jobs draw from. Empty: the "
        "branch hub's one warranty store.",
    )

    def _a06_m15_fixed_store(self, warranty):
        """The workshop's own store for a job of this warranty status, if set."""
        self.ensure_one()
        if warranty:
            return self.m15_warranty_location_id or (
                self.m15_location_id
                if (self.m15_location_id.stock_type or False) == "warranty"
                else self.env["fix.stock.location"]
            )
        return (
            self.m15_location_id
            if (self.m15_location_id.stock_type or False) != "warranty"
            else self.env["fix.stock.location"]
        )

    def _a06_m15_store(self):
        """The non-warranty store (kept for callers: same name, no argument)."""
        self.ensure_one()
        if self.m15_location_id:
            return self.m15_location_id
        if not self.branch_id:
            return self.env["fix.stock.location"]
        return self.env["fix.stock.location"]._fix_job_store(
            self.company_id, self.branch_id, False, self.env["fix.spare.part"], 0.0
        )[0]


class FixWorkshopPartLineM15(models.Model):
    _inherit = "fix.workshop.part.line"

    m15_consumption_id = fields.Many2one(
        "fix.stock.consumption",
        string="M15 Issue",
        readonly=True,
        copy=False,
        ondelete="restrict",
        help="The M15 spare-parts issue this fitted part caused.",
    )
    m15_reservation_id = fields.Many2one(
        "fix.stock.reservation",
        string="M15 Reservation",
        readonly=True,
        copy=False,
        ondelete="restrict",
        help="X23: the M15 reservation holding this part for the job.",
    )
    # lot_serial_number records the REPLACED component (parts genealogy); a
    # serialized M15 part is issued by the serial of the unit fitted.
    fitted_serial_number = fields.Char(
        string="Fitted Part Serial",
        copy=False,
        help="Serial of the spare part taken from stock and fitted. Required for a "
        "serialized M15 part: M15 issues one received serial, once.",
    )

    def _fix_guarded_fields(self) -> set:
        return super()._fix_guarded_fields() | {"m15_consumption_id", "m15_reservation_id"}

    def _a06_m15_part(self):
        self.ensure_one()
        if not self.product_id:
            return self.env["fix.spare.part"]
        job = self.job_id.sudo()
        return (
            self.env["fix.spare.part"]
            .sudo()
            .search(
                [
                    ("product_id", "=", self.product_id.id),
                    ("company_id", "in", [job.company_id.id, False]),
                ],
                limit=1,
            )
        )

    def _a06_m15_required(self) -> bool:
        raw = self.env["ir.config_parameter"].sudo().get_param(M15_REQUIRED_PARAM, "0")
        return str(raw).strip() in ("1", "true", "True")

    def _a06_job_warranty(self) -> bool:
        job = self.job_id.sudo()
        order = job.order_id if "order_id" in job._fields else False
        return bool(order) and order.order_category == "warranty"

    def _a06_m15_store_for(self, part):
        """(store, reservation) for this line (D3, M15 decides)."""
        self.ensure_one()
        job = self.job_id.sudo()
        workshop = job.workshop_id
        warranty = self._a06_job_warranty()
        held = self.m15_reservation_id.sudo()
        if held and held.state == "active":
            return held.location_id, held
        fixed = workshop._a06_m15_fixed_store(warranty) if workshop else False
        order = job.order_id if "order_id" in job._fields else False
        return self.env["fix.stock.location"]._fix_job_store(
            job.company_id,
            workshop.branch_id if workshop else False,
            warranty,
            part,
            self.quantity or 0.0,
            job_ref=(job.name, order.name if order else False),
            fixed=fixed or None,
        )

    def _a06_adopt_hold(self, held):
        """Round 6 (SVC4 NEW-2): the part the approved estimate held under the
        ORDER's name is this bench line's: the hold moves to the job (and the
        line), so the last unit is reserved and issued once, never held twice."""
        self.ensure_one()
        job = self.job_id.sudo()
        if not held or (held.service_order_ref or "") == job.name:
            return held
        previous = held.service_order_ref
        held.sudo()._guarded().write(
            {
                "service_order_ref": job.name,
                "notes": " | ".join(
                    filter(
                        None,
                        [
                            held.notes,
                            "adopted by job %s from order %s (part line %s)"
                            % (job.name, previous, self.display_name or self.id),
                        ],
                    )
                ),
            }
        )
        held.sudo().message_post(
            body="Hold moved from order %s to workshop job %s." % (previous, job.name)
        )
        return held

    def _a06_issue_from_m15(self):
        """Issue this line from the workshop's M15 store, as the system (the
        technician holds no stock rights), with every M15 issue rule."""
        self.ensure_one()
        job = self.job_id.sudo()
        part = self._a06_m15_part()
        if not part:
            if self._a06_m15_required():
                raise UserError(
                    "%s is not an M15 spare part, and %s is on: map the product to a spare "
                    "part before it is fitted." % (self.product_id.display_name, M15_REQUIRED_PARAM)
                )
            return self.env["fix.stock.consumption"]
        store, reservation = self._a06_m15_store_for(part)
        reservation = self._a06_adopt_hold(reservation)
        if not store:
            raise UserError(
                "Workshop %s has no M15 parts store: set one on the workshop (or give its "
                "branch hub an active branch store) before %s is fitted."
                % (job.workshop_id.name or "-", part.part_number)
            )
        if part.is_serialized and abs((self.quantity or 0.0) - 1.0) > 1e-9:
            raise UserError(
                "%s is serialized: fit it one unit per part line, each with the serial of "
                "the unit fitted (M15 issues one received serial once)." % part.part_number
            )
        technician = job.technician_id or self.env.user.employee_id
        if not technician:
            raise UserError(
                "Job %s has no technician to record the issue of %s against."
                % (job.name, part.part_number)
            )
        vals = {
            "company_id": job.company_id.id,
            "service_order_ref": job.name,
            "product_id": part.id,
            "location_id": store.id,
            "technician_id": technician.id,
            "quantity": self.quantity,
            "serial_number": self.fitted_serial_number or False,
            "scanned_code": self.fitted_serial_number or part.part_number,
        }
        if reservation:
            vals["reservation_id"] = reservation.id
            if reservation.booked_class not in ("owned", "van"):
                vals["issue_class"] = reservation.booked_class
        issue = self.env["fix.stock.consumption"].sudo().create(vals)
        issue.action_scan_and_consume()
        return issue

    # ---- X23: Reserve holds the part in M15 --------------------------------
    def _a06_reserve_in_m15(self):
        self.ensure_one()
        part = self._a06_m15_part()
        if not part or (self.m15_reservation_id and self.m15_reservation_id.state == "active"):
            return self.env["fix.stock.reservation"]
        job = self.job_id.sudo()
        store, held = self._a06_m15_store_for(part)
        held = self._a06_adopt_hold(held)
        if held:
            self.sudo()._guarded().write({"m15_reservation_id": held.id})
            return held
        if not store:
            raise UserError(
                "Workshop %s has no M15 parts store to reserve %s at."
                % (job.workshop_id.name or "-", part.part_number)
            )
        reservation = (
            self.env["fix.stock.reservation"]
            .sudo()
            .create(
                {
                    "company_id": job.company_id.id,
                    "part_id": part.id,
                    "location_id": store.id,
                    "qty": self.quantity,
                    "service_order_ref": job.name,
                    "notes": "Workshop part line %s" % (self.display_name or self.id),
                }
            )
        )
        reservation.action_reserve()
        self.sudo()._guarded().write({"m15_reservation_id": reservation.id})
        return reservation

    def _m31_reserve_move(self):
        """X24: an M15 part is held and issued in M15, never by an Odoo move."""
        self.ensure_one()
        if self._a06_m15_part():
            return self.env["stock.move"]
        return super()._m31_reserve_move()

    def action_reserve(self):
        for rec in self:
            if rec.reservation_state == "draft":
                rec._a06_reserve_in_m15()
        return super().action_reserve()

    def action_release_reservation(self):
        """Release the line; its M15 reservation goes back to available stock
        (the name and signature A02's workshop cancel calls)."""
        result = super().action_release_reservation()
        for rec in self.sudo():
            held = rec.m15_reservation_id
            if held and held.state == "active":
                held._release_open(
                    "released", "Workshop part line released (%s)" % (rec.job_id.name or "-")
                )
        return result

    def action_return_to_m15(self, reason=None, notes=""):
        """An unused or DOA part comes off the bench: M15 takes it back at the
        cost it was issued at (a DOA part goes to quarantine), and the line
        stops counting towards the job's parts cost. Only while the job is in
        repair, and only for a part this line issued from M15."""
        for rec in self:
            issue = rec.m15_consumption_id.sudo()
            if not issue or issue.state != "consumed":
                raise UserError("Part line %s carries no M15 issue to return." % rec.display_name)
            job = rec.job_id.sudo()
            if job.state != "in_repair":
                raise UserError(
                    "A part comes off the bench only while job %s is in repair (it is %s)."
                    % (job.name, job.state)
                )
            issue.action_return_part(reason=reason, notes=notes or "")
            rec._guarded().write({"reservation_state": "released"})
        return True

    def _a06_m15_issue_cost(self):
        """The cost M15 will issue this line at (its store bucket's average
        cost), or None when M15 will not issue it. A02 ERP audit M31-F13."""
        self.ensure_one()
        if self.stock_move_id or self.m15_consumption_id:
            return None
        part = self._a06_m15_part()
        job = self.job_id.sudo()
        if not part or not job.workshop_id:
            return None
        try:
            store, _held = self._a06_m15_store_for(part)
        except UserError:
            return None
        if not store:
            return None
        from odoo.addons.cd_inventory.models.fix_inventory_approval import location_class

        bucket = self.env["fix.stock.onhand"]._bucket(part, store, location_class(store, "owned"))
        return bucket.unit_cost if bucket else None

    def action_consume_part(self):
        # A02 ERP audit M31-F13: the approved-amount checks read the line's
        # subtotal, and M15 issues at its average cost, not the standard cost
        # the line was added at. The line takes the issue cost FIRST, so the
        # ceiling is judged on what the part will cost the job.
        for rec in self:
            if rec.reservation_state not in ("draft", "reserved"):
                continue
            cost = rec._a06_m15_issue_cost()
            if cost is not None and abs(cost - (rec.unit_cost or 0.0)) > 1e-6:
                rec._guarded().write({"unit_cost": cost})
        result = super().action_consume_part()
        for rec in self.filtered(lambda r: not r.stock_move_id and not r.m15_consumption_id):
            issue = rec._a06_issue_from_m15()
            if issue:
                vals = {"m15_consumption_id": issue.id, "consumption_ref": issue.name}
                issued_at = issue.sudo().unit_cost
                if abs((issued_at or 0.0) - (rec.unit_cost or 0.0)) > 1e-6:
                    vals["unit_cost"] = issued_at
                rec._guarded().write(vals)
        return result
