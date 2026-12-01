# fix.service.order bridge (M31): the order book → workshop pipeline seam.
# 921 service orders existed with ZERO workshop jobs — nothing created one
# (measured 2026-10-26: all five cd_workshop tables empty). Workshop-type
# orders (walk-in bench jobs and mail-in devices) now hand over with one
# action; the job inherits workshop (branch-matched), device, customer,
# priority and the L1 default repair level for bench routing.
from odoo import fields, models
from odoo.addons.cd_service_order.models.fix_service_order import HANDOFF_GROUPS
from odoo.exceptions import UserError


class FixServiceOrderWorkshopBridge(models.Model):
    _inherit = "fix.service.order"

    workshop_job_ids = fields.One2many("fix.workshop.job", "order_id", string="Workshop Jobs")
    workshop_job_count = fields.Integer(
        string="Workshop Jobs", compute="_compute_workshop_job_count"
    )

    def _compute_workshop_job_count(self):
        for order in self:
            order.workshop_job_count = len(order.workshop_job_ids)

    # ERP readiness D5: a workshop job past intake means the repair has started
    _STARTED_JOB_STATES = ("diagnostic", "waiting_parts", "in_repair")

    def _fix_repair_started(self) -> bool:
        self.ensure_one()
        return super()._fix_repair_started() or bool(
            self.sudo().workshop_job_ids.filtered(lambda j: j.state in self._STARTED_JOB_STATES)
        )

    # A02-AUD1 M01-N2: the workshop job states from which the order may be
    # Ready: the bench is done with the device (QC passed and released), or
    # the job is finished one way or another.
    _M31_JOB_DONE_STATES = ("ready", "released", "delivered", "cancelled", "unrepairable")

    def _check_qc_gate(self) -> None:
        """A depot repair is Ready only once its workshop job is: an order
        whose job was still in_repair could be passed at the counter and
        delivered, skipping the workshop QC, burn-in and release, and the
        job then held its bench for ever (A02-AUD1 M01-N2)."""
        super()._check_qc_gate()
        live = self.sudo().workshop_job_ids.filtered(
            lambda j: j.state not in self._M31_JOB_DONE_STATES
        )
        if live:
            job = live[:1]
            states = dict(job._fields["state"]._description_selection(self.env))
            raise UserError(
                "Order %s cannot be Ready: its workshop job %s is %s. The workshop passes "
                "QC and releases the device first (or cancels the job)."
                % (self.name, job.name, states.get(job.state, job.state))
            )

    def _default_workshop(self):
        """Pick this order's workshop: the one attached to the order's
        branch if linked, else the central workshop, else any active."""
        Workshop = self.env["fix.workshop"].sudo()
        candidates = Workshop.search([("active", "=", True)])
        if not candidates:
            return Workshop
        # branch-linked first
        linked = candidates.filtered(lambda w: w.branch_id == self.branch_id)
        if linked:
            return linked[:1]
        central = candidates.filtered(lambda w: w.workshop_type == "central")
        return (central or candidates)[:1]

    def action_create_workshop_job(self, repair_level="l1", workshop_id=None):
        """Hand a service order to the workshop pipeline (M31). Creates a
        DRAFT workshop job routed at the given repair level (L1 modular
        default; L2/L3 remain a supervisor decision — the certification and
        burn-in gates apply from there)."""
        Job, handoff = self._m31_handoff_model()
        if handoff:
            # ERP readiness D6: the front desk hands over at the L1 default to
            # the order's own workshop; the level and the facility are the
            # workshop supervisor's routing decisions on the draft job.
            repair_level, workshop_id = "l1", None
        created = Job
        for order in self:
            if order.state in ("closed", "cancelled"):
                raise UserError(
                    "Order %s is %s — it can no longer enter the workshop."
                    % (order.name, order.state)
                )
            # A02 audit M31 step 1: a draft order has not been booked in at
            # the counter (no device receipt), so it does not reach the bench.
            if order.state == "draft":
                raise UserError(
                    "Order %s is still a draft: book the device in at M01 intake before "
                    "it is received into the workshop." % order.name
                )
            if workshop_id:
                workshop = self.env["fix.workshop"].sudo().browse(workshop_id).exists()
            else:
                workshop = order._default_workshop()
            if not workshop:
                raise UserError(
                    "No active workshop facility exists — create one first "
                    "(Workshop Facilities master)."
                )
            # A02 audit M01-13 (M01-owned lines): the job uses the order's own
            # priority values; the old '0'-'3' keys sent urgent as 'normal'.
            priority_map = {
                "normal": "normal",
                "high": "high",
                "urgent": "urgent",
                "emergency": "emergency",
            }
            # ...and no second live workshop job for the same order.
            order._fix_assert_no_live_handoff(
                order.sudo().workshop_job_ids.filtered(
                    lambda j: j.state not in ("delivered", "cancelled")
                ),
                "workshop job",
            )
            job = Job.create(
                {
                    "order_id": order.id,
                    "workshop_id": workshop.id,
                    "device_id": order.device_id.id,
                    "customer_id": order.customer_id.id,
                    "repair_level": repair_level,
                    "priority": priority_map.get(order.priority or "normal", "normal"),
                    # fault_description is required on the job — the order's
                    # reported fault carries over (never fabricated)
                    "fault_description": order.fault_description
                    or "Handed over from service order %s" % order.name,
                    **order._m31_bookin_from_order(),
                }
            )
            job._m31_link_comeback()
            if handoff:
                order.message_post(
                    body="Handed to the workshop by %s: draft job %s awaits the workshop "
                    "supervisor's intake and routing." % (self.env.user.name, job.name)
                )
            created |= job
        return created.with_env(self.env)

    def _m31_handoff_model(self):
        """ERP readiness D6: the order screen offered Create Workshop Job to the
        front desk (R-08), whose role holds no workshop create right, and the
        press failed with an AccessError. A workshop role creates the job with
        its own rights; the front desk (or a Service Supervisor) hands the order
        over: the DRAFT job is created by the system on their behalf (the
        creator stays them) and the workshop supervisor routes it. No workshop
        right is granted. Returns (model, is_handoff)."""
        Job = self.env["fix.workshop.job"]
        if self.env.su or Job.has_access("create"):
            return Job, False
        if any(self.env.user.has_group(g) for g in HANDOFF_GROUPS):
            return Job.sudo(), True
        raise UserError(
            "Handing an order to the workshop needs a front desk, service supervisor or "
            "workshop role. You hold none of them."
        )

    def _m31_bookin_from_order(self) -> dict:
        """A02 audit M31 step 2: the job's book-in starts from what the M01
        counter recorded at intake (condition, accessory bag, LCI, photo); the
        bench completes it and the job's intake checks it."""
        self.ensure_one()
        order = self.sudo()
        vals = {}
        if "cosmetic_condition_notes" in order._fields and order.cosmetic_condition_notes:
            vals["bookin_condition"] = order.cosmetic_condition_notes
        if "accessory_bag_barcode" in order._fields and order.accessory_bag_barcode:
            vals["bookin_accessory_bag"] = order.accessory_bag_barcode
            vals["bookin_accessories"] = "Sealed accessory bag %s (M01 intake)" % (
                order.accessory_bag_barcode
            )
        if "lci_tripped" in order._fields:
            vals["bookin_lci_tripped"] = bool(order.lci_tripped)
        if "intake_photo_attachment_id" in order._fields and order.intake_photo_attachment_id:
            vals["bookin_photo_attachment_id"] = order.intake_photo_attachment_id.id
        return vals
