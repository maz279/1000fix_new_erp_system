# AUD4 probe 4: run every A02 report pack + KPI as admin (internal user) and as a plain internal user,
# all-time vs an empty past period vs a recent period. Rollback.
import time
from odoo.addons.cd_p03_portal.controllers import report_delivery as rd
from odoo.addons.cd_p03_portal.controllers import a02

def P(*a):
    print("P4|", *a, flush=True)

admin = env.ref("base.user_admin")
plain = env["res.users"].search([("login", "=", "golam.mohiuddin@1000fix.com")])
P("plain groups count", len(plain.group_ids), "M29 refusal M05 view:",
  env["fix.module.permission"]._fix_refusal(plain, "M05", "view") if "fix.module.permission" in env else "n/a",
  "M06:", env["fix.module.permission"]._fix_refusal(plain, "M06", "view") if "fix.module.permission" in env else "n/a")

periods = {"all": {}, "y2000": {"date_from": "2000-01-01", "date_to": "2000-01-31"}, "nov": {"date_from": "2026-11-01", "date_to": "2026-11-30"}}
for code, mod in a02.MODULES.items():
    for name in mod.REPORTS:
        res = {}
        for pk, params in periods.items():
            uenv = env(user=admin.id, su=False)
            t = time.time()
            try:
                with env.cr.savepoint():
                    out = rd.run_pack(uenv, code, name, dict(params))
                    rows = out.get("rows") or []
                    # a "note" row means empty
                    n = 0 if (len(rows) == 1 and set(rows[0]) <= {"note", "advice", "status", "contract"} and "note" in rows[0]) else len(rows)
                    res[pk] = n
                    # unknown cols
                    cols = out.get("cols") or []
                    missing = [c for c in cols if rows and all(c not in r for r in rows)]
                    if missing and pk == "all":
                        res["missing_cols"] = missing
            except Exception as e:
                res[pk] = "ERR %s: %s" % (type(e).__name__, str(e)[:100])
            res[pk + "_s"] = round(time.time() - t, 2)
        # plain user
        try:
            with env.cr.savepoint():
                out = rd.run_pack(env(user=plain.id, su=False), code, name, {})
                res["plain"] = len(out.get("rows") or [])
        except Exception as e:
            res["plain"] = "ERR %s" % type(e).__name__
        flag = ""
        if isinstance(res.get("all"), int) and res.get("all") and res.get("all") == res.get("y2000"):
            flag = "PERIOD-IGNORED?"
        P(code, name, res, flag)

# KPIs
for code, mod in a02.MODULES.items():
    if hasattr(mod, "kpis"):
        try:
            with env.cr.savepoint():
                P("kpi", code, mod.kpis(env(user=admin.id, su=False)))
        except Exception as e:
            P("kpi", code, "ERR", type(e).__name__, str(e)[:200])
env.cr.rollback()
P("rolled back")
