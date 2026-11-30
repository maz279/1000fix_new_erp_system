# ERP readiness wave (30 Nov 2026), service audit D7: parts and goods revenue
# posts to its own account role (revenue_parts). Where the company chart has
# the estate's Parts Sales Income account (400102) and the role is unset, the
# role takes it. Nothing is invented: no account, no parameter.
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

PARAM = "cd_billing_engine.account_code.revenue_parts"
CODE = "400102"


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    icp = env["ir.config_parameter"].sudo()
    if icp.get_param(PARAM):
        return
    found = env["account.account"].sudo().search([("code", "=", CODE)], limit=1)
    if found and found.account_type == "income":
        icp.set_param(PARAM, CODE)
        _logger.info("revenue_parts role set to %s (%s)", CODE, found.name)
