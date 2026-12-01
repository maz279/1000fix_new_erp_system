# ERP readiness ACL wave (1 Dec 2026, owner decision 2): drafting knowledge
# content moved from base.group_user to the new Knowledge Author role. The
# group file is noupdate, so an existing database learns here that a
# Knowledge Publisher is also an author (fresh installs get it from the XML).
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    author = env.ref("cd_knowledge.group_knowledge_author", raise_if_not_found=False)
    publisher = env.ref("cd_knowledge.group_knowledge_publisher", raise_if_not_found=False)
    if author and publisher and author not in publisher.implied_ids:
        publisher.write({"implied_ids": [(4, author.id)]})
