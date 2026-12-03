# ERP readiness int5, leftover E - owner decision "Hide personal fields"
# (2 Dec 2026).
#
# Every employee keeps reading a partner's name, company, commercial partner
# and the other non-personal fields, so invoices, orders and lookups keep
# working. The PERSONAL fields - phone, e-mail, street / street2 / city / zip
# and what is derived from them - are read and written only by the
# customer-facing and finance roles (front desk / service-order workspace,
# contact centre, CX, CRM, loyalty, billing and finance, the party desk, HR
# for the employees' work contacts only, logistics and field technicians who visit the customer,
# procurement for supplier contacts) and administrators.
#
# Done as a FIELD guard, the way the acl wave guarded the trade-in seller NID -
# not a global record rule - through res.partner._has_field_access, which the
# ORM asks on every read, write, search leaf and fields_get (Odoo 19). Two
# exceptions keep core flows working for everyone:
#   * a user's own partner and their companies' partners (letterheads, the
#     preferences form) are always readable;
#   * users who are not internal (portal, public) are scoped by their own
#     record rules, as before (a portal customer reads their own profile).
# System steps run sudo (the ORM skips field access for the superuser).
# name_search (the partner pickers) and the chatter's mention search drop the
# e-mail leaf for a user who may not read it, and the chatter's partner cards
# (mail Store) leave e-mail / phone out for them, instead of failing.
from odoo import api, models
from odoo.addons.mail.tools.discuss import Store
from odoo.fields import Domain
from odoo.tools import SQL

PERSONAL_FIELDS = frozenset(
    {
        "phone",
        "mobile",
        "email",
        "email_normalized",
        "email_formatted",
        "phone_sanitized",
        "phone_mobile_search",
        "street",
        "street2",
        "city",
        "zip",
        "contact_address",
        "contact_address_inline",
    }
)

PERSONAL_READERS = ",".join(
    (
        "base.group_system",
        "base.group_erp_manager",
        # front desk / service-order workspace
        "cd_rbac_ext.group_ws_front_desk",
        "cd_rbac_ext.group_ws_service_orders",
        "cd_front_desk.group_fd_cashier",
        "cd_front_desk.group_fd_branch_manager",
        "cd_front_desk.group_fd_queue_agent",
        "cd_service_order.group_so_cashier",
        "cd_service_order.group_so_supervisor",
        # contact centre, CX, CRM, loyalty
        "cd_contact_centre.group_cc_agent",
        "cd_contact_centre.group_cc_supervisor",
        "cd_cx_feedback.group_cx_officer",
        "cd_cx_feedback.group_cx_manager",
        "sales_team.group_sale_salesman",
        "cd_loyalty.group_loyalty_officer",
        "cd_loyalty.group_loyalty_manager",
        # billing and finance
        "account.group_account_invoice",
        "account.group_account_readonly",
        # the party desk
        "cd_rbac_ext.group_ws_party_master",
        "cd_party_master.group_party_data_steward",
        "cd_party_master.group_party_dpo",
        "cd_party_master.group_party_registration_admin",
        # HR: the employees' work contacts only (_fix_hr_reads_these, CX3-6)
        # the people who visit or ship to the customer / supplier
        "cd_consignment.group_fix_logistics_rider",
        "cd_consignment.group_fix_logistics_hub",
        "cd_consignment.group_fix_logistics_manager",
        "cd_field_service.group_fix_field_service_user",
        "cd_requisition.group_fix_procurement_buyer",
        "cd_requisition.group_fix_procurement_manager",
        "cd_vendor_portal.group_fix_supplier_steward",
        # the other customer-facing desks: online shop, rental, trade-in and
        # e-waste collection, data recovery, channel partners, contracts and
        # quotations, managed services, warranty claims
        "cd_storefront.group_fix_storefront_assisted_sales",
        "cd_storefront.group_fix_storefront_operator",
        "cd_storefront.group_fix_storefront_manager",
        "cd_storefront.group_fix_storefront_payment_officer",
        "cd_rental_asset.group_rental_officer",
        "cd_workshop.group_fix_workshop_user",
        "cd_tradein.group_tradein_valuation_manager",
        "cd_tradein.group_tradein_provenance_officer",
        "cd_ewaste.group_ewaste_compliance_officer",
        "cd_data_case.group_data_recovery_operator",
        "cd_partner.group_fix_channel_officer",
        "cd_partner.group_fix_channel_manager",
        "cd_contract_core.group_contract_officer",
        "cd_contract_core.group_contract_manager",
        "cd_quotation.group_quotation_user",
        "cd_quotation.group_quotation_manager",
        "cd_msp_contract.group_msp_engineer",
        "cd_warranty_claims.group_warranty_claims_clerk",
        "cd_subscription.group_subscription_officer",
        # marketing reaches the customers (DND scrub on the phone / e-mail)
        "cd_campaign.group_marketing_officer",
        "cd_campaign.group_marketing_manager",
    )
)

_NAME_SEARCH_FIELDS = ("complete_name", "ref", "vat", "company_registry")


class ResPartnerPersonalFields(models.Model):
    _inherit = "res.partner"

    @api.model
    def _fix_reads_personal(self):
        """True when the current user may read partners' personal fields."""
        env = self.env
        if env.su:
            return True
        user = env.user
        if not user._is_internal():
            return True  # portal / public: their own record rules decide
        return user.has_groups(PERSONAL_READERS)

    def _fix_own_partner_ids(self):
        user = self.env.user
        return {user.partner_id.id, *user.company_ids.partner_id.ids}

    def _has_field_access(self, field, operation):
        if (
            field.name in PERSONAL_FIELDS
            and field.model_name == "res.partner"
            and not self.env.su
            and not self._fix_reads_personal()
        ):
            # own profile and the user's companies stay readable / writable
            if bool(self._ids) and set(self._ids) <= self._fix_own_partner_ids():
                return True
            return self._fix_hr_reads_these()
        return super()._has_field_access(field, operation)

    def _fix_hr_reads_these(self):
        """Round-3 journeys CX3-6: HR held every customer's phone, e-mail and
        address (hr.group_hr_user was a personal-field reader). HR keeps the
        employees' work contacts - the partners that are an employee's work
        contact or an employee's own user partner - and nothing else."""
        ids = set(self._ids)
        if not ids or not self.env.user.has_group("hr.group_hr_user"):
            return False
        Employee = self.env.get("hr.employee")
        if Employee is None:
            return False
        employees = (
            Employee.sudo()
            .with_context(active_test=False)
            .search(
                ["|", ("work_contact_id", "in", list(ids)), ("user_id.partner_id", "in", list(ids))]
            )
        )
        allowed = set(employees.work_contact_id.ids) | set(employees.user_id.partner_id.ids)
        return ids <= allowed

    @api.model
    def _search_display_name(self, operator, value):
        if self._fix_reads_personal() or (
            operator.endswith("like") and not value and "=" not in operator
        ):
            return super()._search_display_name(operator, value)
        # the partner picker without the e-mail leaf (a personal field)
        aggregator = Domain.AND if operator in Domain.NEGATIVE_OPERATORS else Domain.OR
        return aggregator([Domain(fname, operator, value) for fname in _NAME_SEARCH_FIELDS])

    # ---- mail's e-mail -> partner resolution --------------------------------
    # Posting a message with an explicit sender (a DOFA ruling mail, a gateway
    # reply, a notification "from" the company) makes mail resolve that e-mail
    # to a partner by searching email_normalized. That lookup is a system step
    # of the mail engine, not the user reading someone's e-mail: it runs sudo
    # for a user who may not read personal fields (round-3 PPL3-1: the Tier 5
    # holder could not countersign a ladder). The partners come back in the
    # caller's environment, so their personal fields stay guarded.
    @api.model
    def _find_or_create_from_emails(self, emails, *args, **kwargs):
        if self._fix_reads_personal():
            return super()._find_or_create_from_emails(emails, *args, **kwargs)
        found = super(ResPartnerPersonalFields, self.sudo())._find_or_create_from_emails(
            emails, *args, **kwargs
        )
        # one partner (or an empty recordset) per input e-mail
        return [partner.with_env(self.env) for partner in found]

    @api.model
    def find_or_create(self, email, assert_valid_email=False):
        if self._fix_reads_personal():
            return super().find_or_create(email, assert_valid_email=assert_valid_email)
        partner = super(ResPartnerPersonalFields, self.sudo()).find_or_create(
            email, assert_valid_email=assert_valid_email
        )
        return partner.with_env(self.env)

    # ---- the chatter (mail Store) and its mention search -------------------
    def _to_store_defaults(self, target):
        res = super()._to_store_defaults(target)
        if self._fix_reads_personal():
            return res
        return [f for f in res if not (isinstance(f, str) and f in PERSONAL_FIELDS)]

    def _get_store_avatar_card_fields(self, target):
        res = super()._get_store_avatar_card_fields(target)
        if self._fix_reads_personal():
            return res
        return [f for f in res if not (isinstance(f, str) and f in PERSONAL_FIELDS)]

    @api.model
    def _get_mention_suggestions_domain(self, search):
        if self._fix_reads_personal():
            return super()._get_mention_suggestions_domain(search)
        return Domain("name", "ilike", search) & Domain("active", "=", True)

    # ---- discuss: the channel-invite search ---------------------------------
    # Round 4: mail's invite search matched partners by name OR e-mail for
    # every user, so typing part of an address listed the users whose e-mail
    # holds it, to someone who may not read e-mails. A non-reader searches by
    # name only, as the picker and the mention search above already do. The
    # rest of mail's invite rules are kept as written there.
    @api.readonly
    @api.model
    def _search_for_channel_invite(self, store: Store, search_term, channel_id=None, limit=30):
        if self._fix_reads_personal():
            return super()._search_for_channel_invite(store, search_term, channel_id, limit)
        domain = Domain.AND(
            [
                Domain("name", "ilike", search_term),
                Domain("id", "!=", self.env.user.partner_id.id),
                Domain("active", "=", True),
                Domain("user_ids", "!=", False),
                Domain("user_ids.active", "=", True),
                Domain("user_ids.share", "=", False),
            ]
        )
        channel = self.env["discuss.channel"]
        if channel_id:
            channel = self.env["discuss.channel"].search([("id", "=", int(channel_id))])
            domain &= Domain("channel_ids", "not in", channel.id)
            if channel.group_public_id:
                domain &= Domain("user_ids.all_group_ids", "in", channel.group_public_id.id)
        query = self._search(domain, limit=limit)
        query.order = SQL('LOWER(%s), "res_partner"."id"', self._field_to_sql(self._table, "name"))
        selectable_partners = self.env["res.partner"].browse(query)
        selectable_partners._search_for_channel_invite_to_store(store, channel)
        return {
            "count": self.env["res.partner"].search_count(domain),
            "partner_ids": selectable_partners.ids,
        }


class MailNotificationPersonalFields(models.Model):
    _inherit = "mail.notification"

    def _to_store_defaults(self, target):
        res = super()._to_store_defaults(target)
        if self.env["res.partner"]._fix_reads_personal():
            return res
        # the recipient card of a sent notification without their e-mail
        return [
            Store.One(
                "res_partner_id",
                ["name", Store.Attr("display_name", predicate=lambda p: not p.name)],
            )
            if isinstance(f, Store.One) and getattr(f, "field_name", None) == "res_partner_id"
            else f
            for f in res
        ]
