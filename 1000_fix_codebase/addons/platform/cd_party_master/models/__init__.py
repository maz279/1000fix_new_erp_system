# ruff: noqa: I001
# cd_party_master models — the party kernel and its M33 surfaces.
# S8 duplicate-detection jobs (layer (c) of the three-layer model).
from . import (
    fix_bd_address_ext,
    fix_consent,
    fix_consent_service,
    fix_dedup_job,
    fix_dedup_rule,
    fix_identity_document,
    fix_otp_log,
    fix_party_duplicate,
    fix_party_hierarchy,
    fix_party_import,
    fix_party_import_line,
    fix_party_merge,
    fix_party_quality,
    fix_party_repoint_log,
    fix_party_role,
    fix_processing_record,
    fix_registration_approval,
    fix_rights_request,
    fix_segment,
    fix_transparency_notice,
    res_partner,
)

# M33 capture pass 2 extends res.partner, fix.otp.log and fix.consent: it must
# load after them, so it is imported on its own, last.
from . import fix_party_capture2
from . import fix_partner_personal  # int5 E: personal fields by role
from . import fix_partner_bank_guard  # round 6: bank numbers by role
from . import fix_partner_bank_own_rule  # round 7: the holder reads their own account
