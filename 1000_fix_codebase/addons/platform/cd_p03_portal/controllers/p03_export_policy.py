# Export policy for the generic P03 list export (CX audit D2, 30 Nov 2026).
#
# The audit's marketing executive - a user holding only base.group_user - pulled
# /p03/model/list/export on res.partner and downloaded every party's name and
# phone: 23,659 rows, 6,380 phone numbers, when ONE party holds marketing
# consent. No permission was asked for, nothing was masked, nothing filtered on
# consent, and the download left no trace the audit could find.
#
# Every list export (download or e-mail) now passes four checks:
#   1. the caller works the register (the role-based read scope) and their
#      module permission allows exporting (fix.module.permission);
#   2. a register of personal data (parties, users, employees, applicants, and
#      any model with a classified sensitive field) needs an explicit export
#      permission: one of the surface's `export_groups`, by default the
#      Personal Data Export permission (cd_rbac_ext.group_personal_data_export);
#   3. personal columns (phone, e-mail, address, national ID, bank account and
#      every classified field) are masked unless the caller is entitled to them
#      (Personal Data Export, Sensitive Data Clearance, or an administrator);
#   4. an export for a MARKETING purpose carries only the parties whose consent
#      decision for marketing (on the requested channel) is a grant, through the
#      one consent service (fix.consent.consent_check_bulk).
# Every export, and every refused attempt, is written to the append-only export
# log (fix.bi.export.log) with its purpose, the masked columns and the rows kept.
from . import p03_read_scope as read_scope

PERSONAL_MODELS = frozenset(
    {"res.partner", "res.users", "hr.employee", "hr.applicant", "fix.party.contact"}
)
DEFAULT_EXPORT_GROUPS = ("cd_rbac_ext.group_personal_data_export", "base.group_system")
UNMASKED_GROUPS = (
    "cd_rbac_ext.group_personal_data_export",
    "cd_rbac_ext.group_sensitive_data_clearance",
    "base.group_system",
)
PERSONAL_FIELDS = frozenset(
    {
        "phone",
        "mobile",
        "phone_sanitized",
        "email",
        "email_from",
        "email_normalized",
        "partner_phone",
        "partner_mobile",
        "partner_email",
        "customer_phone",
        "customer_mobile",
        "customer_email",
        "contact_phone",
        "contact_email",
        "street",
        "street2",
        "private_street",
        "private_street2",
        "private_phone",
        "private_email",
        "mobile_phone",
        "permanent_address",
        "nid_number",
        "national_id",
        "passport_id",
        "passport_no",
        "birthday",
        "bank_account_number",
        "bank_account",
        "acc_number",
        "mfs_account_number",
        "tin_number",
    }
)
PHONE_FIELDS = frozenset(
    {
        "phone",
        "mobile",
        "phone_sanitized",
        "partner_phone",
        "partner_mobile",
        "customer_phone",
        "customer_mobile",
        "contact_phone",
        "private_phone",
        "mobile_phone",
    }
)
EMAIL_FIELDS = frozenset(
    {
        "email",
        "email_from",
        "email_normalized",
        "partner_email",
        "customer_email",
        "contact_email",
        "private_email",
    }
)
PURPOSES = ("operational", "marketing")


def _classified(env, model):
    """Fields of `model` classified in the sensitive-field register."""
    if "fix.sensitive.field" not in env:
        return set()
    rows = (
        env["fix.sensitive.field"]
        .sudo()
        .search([("model_name", "=", model), ("active", "=", True)])
    )
    return set(rows.mapped("field_name"))


def is_personal_model(env, model):
    return model in PERSONAL_MODELS or bool(_classified(env, model))


def export_refusal(env, model, conf):
    """None when the caller may export this register, else why not."""
    conf = conf or {}
    if not model or not isinstance(model, str) or model not in env:
        # ERP readiness N7 (1 Dec 2026): no model was a KeyError (a 500)
        return "Name the register to export."
    if env.su:
        return None
    if not read_scope.works_model(env, model):
        return (
            "Exporting %s is for the roles that work it. Ask an Access Approver for the "
            "role if you need the list." % (env[model]._description or model)
        )
    if is_personal_model(env, model):
        groups = conf.get("export_groups") or DEFAULT_EXPORT_GROUPS
        if not read_scope.holds_any(env, groups):
            return (
                "%s holds personal data: exporting it needs the Personal Data Export "
                "permission (an Access Approver grants it with a role)."
                % (env[model]._description or model)
            )
    return None


def masked_columns(env, model, cols):
    """The exported columns to mask for this caller."""
    if env.su or read_scope.holds_any(env, UNMASKED_GROUPS):
        return []
    personal = PERSONAL_FIELDS | _classified(env, model)
    return [c for c in cols if c in personal]


def mask_value(name, value):
    if value in (None, "", False):
        return value
    text = str(value)
    if name in PHONE_FIELDS:
        digits = "".join(ch for ch in text if ch.isdigit())
        return "*" * max(len(digits) - 4, 3) + digits[-4:] if len(digits) > 4 else "***"
    if name in EMAIL_FIELDS and "@" in text:
        local, _at, domain = text.partition("@")
        return "%s***@%s" % (local[:1], domain)
    return "***"


def apply_mask(rows, columns):
    for row in rows:
        for name in columns:
            if name in row:
                row[name] = mask_value(name, row[name])
    return rows


def consent_filter(env, model, rows, channel=None):
    """(rows kept, refusal): the rows whose party holds a marketing consent
    grant on `channel` (the all-channel marketing opt-in when none is named)."""
    if "fix.consent" not in env:
        return [], "The consent register is not installed: nothing can be exported for marketing."
    party_field = None if model == "res.partner" else "partner_id"
    if party_field and party_field not in env[model]._fields:
        return [], "%s names no party: it cannot be exported for marketing." % model

    def _party(row):
        if party_field is None:
            return row.get("id")
        value = row.get(party_field)
        return value.get("id") if isinstance(value, dict) else None

    ids = {pid for pid in (_party(r) for r in rows) if pid}
    partners = env["res.partner"].sudo().browse(sorted(ids))
    allowed, _excluded = (
        env["fix.consent"].sudo().consent_check_bulk(partners, "marketing", channel or "marketing")
    )
    keep = set(allowed.ids)
    return [r for r in rows if _party(r) in keep], None


def log(env, model, fmt, channel, count, params):
    """Append to the export log (never blocks the delivery)."""
    from . import report_delivery

    report_delivery.log_export(env, "model_list:%s" % model, channel, fmt, count, params)
