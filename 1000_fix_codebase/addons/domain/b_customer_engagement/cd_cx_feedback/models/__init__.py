# cd_cx_feedback models.
# ruff: noqa: I001
# Import order is registration order, so it is NOT alphabetical: the survey
# designer extends fix.survey, and the complaint lifecycle, intake and
# concession files extend fix.complaint (and fix.cx.followup), so each comes
# after the file that defines the model it extends.
from . import fix_cx_feedback
from . import fix_cx_selfservice
from . import fix_survey_designer
from . import fix_complaint_lifecycle
from . import fix_complaint_intake
from . import fix_complaint_concession
from . import fix_complaint_party_merge

# M34 second pass: the maintained complaint taxonomy (extends fix.complaint).
from . import fix_complaint_taxonomy

# M34 third pass: triggers/sampling, response provenance + attribution,
# anomaly investigation, conversation rating, loop escalation, complaint
# updates and intake channel, tiered SLA, journeys and VoC themes.
from . import fix_cx_capture3

# ERP readiness D9: the customer 360 (complaints / surveys / conversations on
# the party, the service order and the AR invoice). Extends fix.complaint
# after the intake file that defines its conversation_id.
from . import fix_cx_360

# ERP readiness D11: the configurable fallback SLA policy and its readiness
# warning (extends fix.complaint's SLA resolution).
from . import fix_complaint_sla_fallback
