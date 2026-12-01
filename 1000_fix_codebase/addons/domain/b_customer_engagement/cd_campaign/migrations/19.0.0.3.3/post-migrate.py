# ERP readiness ACL wave (1 Dec 2026, owner decision 2): campaign work moved
# from base.group_user to the new Marketing Officer role. The group file is
# noupdate, so an existing database learns here that a Marketing Manager is
# also a Marketing Officer (fresh installs get it from the XML).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    officer = env.ref("cd_campaign.group_marketing_officer", raise_if_not_found=False)
    manager = env.ref("cd_campaign.group_marketing_manager", raise_if_not_found=False)
    if officer and manager and officer not in manager.implied_ids:
        manager.write({"implied_ids": [(4, officer.id)]})
