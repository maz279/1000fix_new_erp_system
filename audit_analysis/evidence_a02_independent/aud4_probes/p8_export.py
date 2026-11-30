from odoo.addons.cd_p03_portal.controllers import report_delivery as rd
uenv = env(user=env.ref("base.user_admin").id, su=False)
for code, rep in (("M05", "sla_credit_register"), ("M06", "destruction_purge_audit"), ("M01", "channel_intake")):
    for fmt in ("csv", "xlsx", "pdf"):
        try:
            with env.cr.savepoint():
                art = rd.build(uenv, code, rep, fmt, {"date_from": "2026-11-01", "date_to": "2026-11-30"}, code)
                print("P8|", code, rep, fmt, art["filename"], len(art["data"]), art["data"][:4])
        except Exception as e:
            print("P8|", code, rep, fmt, "ERR", type(e).__name__, str(e)[:150])
env.cr.rollback()
