# ERP readiness wave (30 Nov 2026), service audit D7 / A02 independent audit
# M01-N8: parts and goods revenue on an invoice posts to the parts revenue
# role (cd_billing_engine.account_code.parts_revenue, which falls back to the
# counter's cd_front_desk_finance.account_code.parts_revenue). Where neither
# parameter is set and the company chart has the estate's Parts Sales Income
# account (400102), the role takes it. Nothing is invented: no account, no
# parameter.
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

PARAM = "cd_billing_engine.account_code.parts_revenue"
FALLBACK = "cd_front_desk_finance.account_code.parts_revenue"
CODE = "400102"


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    icp = env["ir.config_parameter"].sudo()
    if icp.get_param(PARAM) or icp.get_param(FALLBACK):
        return
    found = env["account.account"].sudo().search([("code", "=", CODE)], limit=1)
    if found and found.account_type == "income":
        icp.set_param(PARAM, CODE)
        _logger.info("parts_revenue role set to %s (%s)", CODE, found.name)
