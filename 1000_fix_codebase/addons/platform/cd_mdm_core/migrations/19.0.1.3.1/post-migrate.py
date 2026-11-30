# ERP readiness (30 Nov 2026): a product's list price is an M11 rate card
# (cd_rate_card refuses any other price write), so the governed-attribute row
# for product.template.list_price let a change request be approved that could
# never apply. The row was noupdate data: archive it here (kept, not deleted,
# so the register's history still shows it).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    rows = (
        env["fix.mdm.governed.attribute"]
        .with_context(active_test=False)
        .search([("model_name", "=", "product.template"), ("field_name", "=", "list_price")])
    )
    rows.write({"active": False})
