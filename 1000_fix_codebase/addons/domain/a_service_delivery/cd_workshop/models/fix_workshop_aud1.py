# A02 independent audit, AUD1 (30 Nov 2026): M31 fixes.
#
# M01-N10  the workshop's cost build-up reaches the order's cost and margin.
# M31-N3   the burn-in evaluator (AUT-WSR-07), the outgoing-staging alert
#          (AUT-WSR-10) and the shift-close secure-storage prompt (AUT-WSR-12)
#          had no cron: nothing ran them.
# M31-N4   a job carried no operating unit: it takes its workshop's, else its
#          order's branch OU.
# M02-N8   field.workshop_transfer_requested had no M31 consumer: a field
#          visit that sends the device to the workshop now opens its job.
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .fix_workshop_capture2 import HELD_STATES, HIGH_VALUE_DEFAULT, HIGH_VALUE_PARAM, _param_float
from .fix_workshop_job import GROUP_QC_INSPECTOR

# OWNER-adjustable thresholds (safe defaults: they only raise prompts).
BURN_IN_ESCALATE_PARAM = "cd_workshop.burn_in_escalate_minutes"
BURN_IN_ESCALATE_DEFAULT = 60.0
STAGING_ALERT_PARAM = "cd_workshop.outgoing_staging_alert_hours"
STAGING_ALERT_DEFAULT = 24.0

TODO = "mail.mail_activity_data_todo"


class FixServiceOrderWorkshopCost(models.Model):
    _inherit = "fix.service.order"

    def _fix_cost_components(self) -> dict:
        """M01-N10: the order's cost includes its workshop jobs' build-up:
        parts at their issue cost, then labour, consumables and other bench
        cost (total_repair_cost less parts)."""
        costs = super()._fix_cost_components()
        for job in self.sudo().workshop_job_ids.filtered(lambda j: j.state != "cancelled"):
            parts = job.parts_total or 0.0
            costs["parts"] = costs.get("parts", 0.0) + parts
            costs["labour"] = costs.get("labour", 0.0) + max(
                (job.total_repair_cost or 0.0) - parts, 0.0
            )
        return costs


class FixWorkshopJobAud1(models.Model):
    _inherit = "fix.workshop.job"

    # ------------------------------------------------------------ M31-N4
    @api.model
    def _m31_ou_for(self, workshop_id):
        """The job is scoped to its workshop: the workshop's OU, else its
        branch's. NOT the order's branch: the central depot repairs devices of
        all 73 branches, and its staff hold one or two OUs, so a job scoped to
        the order's branch would vanish from the bench. The order's branch
        reads the job through rule_fix_workshop_job_order_branch. A workshop
        with neither (all three on fix_real, 30 Nov) leaves the job unscoped
        until the owner gives it its OU."""
        workshop = self.env["fix.workshop"].sudo().browse(workshop_id or 0).exists()
        return workshop.operating_unit_id or workshop.branch_id.operating_unit_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("operating_unit_id"):
                ou = self._m31_ou_for(vals.get("workshop_id"))
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)

    # ------------------------------------------------------------ M02-N8
    @api.model
    def consume_field_workshop_transfer(self, event: dict) -> dict:
        """M02 sent the device of a failed field visit to the workshop
        (field.workshop_transfer_requested): the order's workshop job is
        opened as a draft for the bench to book in when the device arrives.
        Relay only, idempotent (one live job per order)."""
        if not self.env.su:
            raise UserError("Workshop event consumers run only from the event relay.")
        payload = event.get("payload") or {}
        order_id = int(payload.get("service_order_id") or 0)
        order = self.env["fix.service.order"].sudo().browse(order_id).exists()
        if not order:
            return {"skipped": "no order"}
        if order.state in ("draft", "closed", "cancelled", "delivered"):
            order.message_post(
                body="A field visit asked for a workshop transfer, but the order is %s: no "
                "workshop job was opened." % order.state
            )
            return {"skipped": order.state}
        live = order.workshop_job_ids.filtered(
            lambda j: j.state not in ("delivered", "cancelled", "unrepairable")
        )
        if live:
            return {"existing": live.ids}
        job = order.action_create_workshop_job()
        reason = (payload.get("reason") or "").strip()
        note = "Opened from the field visit's workshop transfer request%s." % (
            (": %s" % reason) if reason else ""
        )
        job.message_post(body=note)
        order.message_post(body="Workshop job %s opened: %s" % (job.name, note))
        user = job.workshop_id.sudo().manager_id.user_id
        if user:
            job.activity_schedule(
                TODO,
                user_id=user.id,
                summary="Workshop transfer from the field: book in %s on arrival" % job.name,
            )
        return {"created": job.ids}

    # ------------------------------------------------------------ M31-N3
    def _m31_prompt_once(self, user, summary, note=""):
        """One open to-do per job, user and summary (a cron re-run does not
        stack prompts)."""
        self.ensure_one()
        if not user:
            return False
        exists = (
            self.env["mail.activity"]
            .sudo()
            .search_count(
                [
                    ("res_model", "=", self._name),
                    ("res_id", "=", self.id),
                    ("user_id", "=", user.id),
                    ("summary", "=", summary),
                ]
            )
        )
        if exists:
            return False
        self.sudo().activity_schedule(TODO, user_id=user.id, summary=summary, note=note)
        return True

    def _m31_burn_in_due_at(self):
        self.ensure_one()
        session = (
            self.env["fix.workshop.burnin.session"]
            .sudo()
            .search(
                [("job_id", "=", self.id), ("outcome", "=", "running")], order="id desc", limit=1
            )
        )
        if session and session.due_at:
            return session.due_at
        if not self.burn_in_started_at:
            return False
        return self.burn_in_started_at + timedelta(
            minutes=self._m31_required_burn_in_minutes() or 0.0
        )

    @api.model
    def _cron_burn_in_evaluator(self):
        """AUT-WSR-07 (T-03): a burn-in run whose duration has elapsed
        prompts its technician for the post-burn verification; one left
        unactioned past the escalation threshold goes to the supervisor."""
        now = fields.Datetime.now()
        escalate = _param_float(self.env, BURN_IN_ESCALATE_PARAM, BURN_IN_ESCALATE_DEFAULT)
        prompted = escalated = 0
        for job in self.sudo().search([("state", "=", "burn_in")]):
            due = job._m31_burn_in_due_at()
            if not due or due > now:
                continue
            tech = job.technician_id.user_id
            if job._m31_prompt_once(
                tech,
                "Burn-in elapsed: verify %s" % job.name,
                "The burn-in run ended at %s: record the post-burn verification and pass or "
                "fail the burn-in (AUT-WSR-07)." % due,
            ):
                prompted += 1
            if (
                escalate
                and now >= due + timedelta(minutes=escalate)
                and job._m31_prompt_once(
                    job.workshop_id.manager_id.user_id,
                    "Burn-in overdue: %s" % job.name,
                    "The burn-in of %s ended at %s and has not been verified." % (job.name, due),
                )
            ):
                escalated += 1
        return {"prompted": prompted, "escalated": escalated}

    @api.model
    def _cron_outgoing_staging_alert(self):
        """AUT-WSR-10: a device released to outgoing staging and not
        collected past the threshold alerts the originating branch (the
        order's chatter) and the workshop supervisor."""
        hours = _param_float(self.env, STAGING_ALERT_PARAM, STAGING_ALERT_DEFAULT)
        if hours <= 0:
            return {"alerted": 0}
        cutoff = fields.Datetime.now() - timedelta(hours=hours)
        alerted = 0
        for job in self.sudo().search(
            [
                ("state", "=", "released"),
                ("released_at", "!=", False),
                ("released_at", "<=", cutoff),
            ]
        ):
            summary = "Uncollected from outgoing staging: %s" % job.name
            if job._m31_prompt_once(
                job.workshop_id.manager_id.user_id,
                summary,
                "Released %s and still in outgoing staging (AUT-WSR-10)." % job.released_at,
            ):
                alerted += 1
                if job.order_id:
                    job.order_id.message_post(
                        body="The repaired device (workshop job %s) has waited in outgoing "
                        "staging since %s: arrange its collection by the branch or logistics."
                        % (job.name, job.released_at)
                    )
        return {"alerted": alerted}

    @api.model
    def _cron_shift_close_storage_prompt(self):
        """AUT-WSR-12: before a shift closes, the supervisor is prompted to
        secure each high-value device held outside the secure store (the
        shift close itself refuses while one is, BRU-WSR-13)."""
        threshold = _param_float(self.env, HIGH_VALUE_PARAM, HIGH_VALUE_DEFAULT)
        today = fields.Date.context_today(self.with_context(tz="Asia/Dhaka"))
        prompted = 0
        for job in self.sudo().search([("state", "in", HELD_STATES)]):
            if not (job.high_value_device or (job.estimate_ceiling or 0.0) >= threshold):
                continue
            if job.current_location_id.kind == "secure_store":
                continue
            if job._m31_prompt_once(
                job.workshop_id.manager_id.user_id,
                "Secure high-value device %s (%s)" % (job.name, today),
                "Move %s to the secure store before the shift closes (BRU-WSR-13)." % job.name,
            ):
                prompted += 1
        return {"prompted": prompted}


class FixWorkshopAud1(models.Model):
    """M31-N4: a workshop attached to a branch takes the branch's OU unless
    one is named (the owner assigns the branch; the OU follows it)."""

    _inherit = "fix.workshop"

    @api.model_create_multi
    def create(self, vals_list):
        Branch = self.env["fix.branch"].sudo()
        for vals in vals_list:
            if vals.get("branch_id") and not vals.get("operating_unit_id"):
                ou = Branch.browse(vals["branch_id"]).operating_unit_id
                if ou:
                    vals["operating_unit_id"] = ou.id
        return super().create(vals_list)

    def write(self, vals):
        result = super().write(vals)
        if vals.get("branch_id") and "operating_unit_id" not in vals:
            for rec in self.filtered(lambda w: not w.operating_unit_id):
                ou = rec.sudo().branch_id.operating_unit_id
                if ou:
                    rec.sudo().write({"operating_unit_id": ou.id})
        return result


class FixQcItemWorkshopInspector(models.Model):
    """Merge of the ERP readiness wave (D2: an item result is an appointed
    inspector's to record) and A02-AUD1 M31-N1 (the bench QC inspector ticks
    the gate's template items on the order's checklist): the workshop's QC
    inspector is an appointed inspector of the depot repair."""

    _inherit = "fix.qc.item"

    @api.model
    def _fix_result_groups(self) -> tuple:
        return (*super()._fix_result_groups(), GROUP_QC_INSPECTOR)
