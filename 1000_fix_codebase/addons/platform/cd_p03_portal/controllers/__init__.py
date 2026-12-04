# P03 controllers — navigation registry, Tell-ME search, Service Order API,
# the finance KPI aggregates, the M19 GL and M20 AR screen endpoints, and
# the person-aware Role Center API.
from . import (
    p03_ar_api,
    p03_attachments,
    p03_commercial_docs,
    p03_finance_api,
    p03_generic_api,
    p03_gl_api,
    p03_registry,
    p03_role_center_api,
    p03_service_order_api,
    p03_tellme,
)

# ERP readiness round 6 (PLAT4-3): every workspace module's KPI tiles are
# served even when one register in them is unreadable for the caller.
p03_generic_api.read_scope.install_resilient_kpis()
