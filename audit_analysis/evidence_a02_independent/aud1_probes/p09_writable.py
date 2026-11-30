import importlib
W = importlib.import_module("odoo.addons.cd_p03_portal.controllers.a02.writable")
names = [n for n in dir(W) if not n.startswith("__")]
out = []
maps = {n: getattr(W, n) for n in names if isinstance(getattr(W, n), dict)}
out.append("dicts: %s" % list(maps))
for mname, mp in maps.items():
    for model, flds in mp.items():
        if model not in ("fix.service.order", "fix.estimate", "fix.estimate.line", "fix.workshop.job", "fix.workshop.part.line", "fix.workshop.time.log", "fix.qc.checklist", "fix.workshop.bench", "fix.workshop", "fix.sla.policy", "fix.workshop.test.result"):
            continue
        if model not in env:
            continue
        rec = env[model]
        try:
            guarded = rec._fix_guarded_fields() if hasattr(rec, "_fix_guarded_fields") else set()
        except Exception as e:
            guarded = set()
        g = sorted(set(flds) & set(guarded))
        missing = sorted(f for f in flds if f not in rec._fields)
        comp = sorted(f for f in flds if f in rec._fields and rec._fields[f].compute and not rec._fields[f].inverse and rec._fields[f].readonly)
        out.append("%s %s: %d writable; guarded&writable=%s; missing=%s; readonly-computed=%s" % (mname, model, len(flds), g, missing, comp))
        if model in ("fix.service.order", "fix.workshop.job", "fix.estimate.line", "fix.workshop.part.line"):
            out.append("    fields: %s" % sorted(flds))
print("\n".join(out)); env.cr.rollback()
