# AUD2 probe 2: every model/cols/field/domain name in m02.js + m03.js + controllers m02.py/m03.py SURFACES exists on the ORM. Read-only.
import re
base = r"C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase\addons\platform\cd_p03_portal"
out = []
for fn in ("static/src/a02/m02.js", "static/src/a02/m03.js"):
    txt = open(base + "/" + fn, encoding="utf-8").read()
    # split into chunks at each model: declaration
    idx = [m.start() for m in re.finditer(r"model:\s*'([a-z0-9_.]+)'", txt)]
    idx.append(len(txt))
    checked = 0
    for a, b in zip(idx, idx[1:]):
        chunk = txt[a:b]
        model = re.match(r"model:\s*'([a-z0-9_.]+)'", chunk).group(1)
        line = txt[:a].count("\n") + 1
        if model not in env:
            out.append("%s:%d MODEL MISSING %s" % (fn, line, model)); continue
        M = env[model]
        names = set()
        for cm in re.finditer(r"cols:\s*\[([^\]]*)\]", chunk):
            names |= set(re.findall(r"'([a-z0-9_]+)'", cm.group(1)))
        names |= set(re.findall(r"\bname:\s*'([a-z0-9_]+)'", chunk))
        names |= set(re.findall(r"stateField:\s*'([a-z0-9_]+)'", chunk))
        for dm in re.finditer(r"domain:\s*(\[\[.*?\]\])", chunk):
            names |= set(re.findall(r"\[\s*'([a-z0-9_.]+)'\s*,\s*'", dm.group(1)))
        for n in sorted(names):
            checked += 1
            root = n.split(".")[0]
            if root not in M._fields:
                out.append("%s:%d %s has no field '%s'" % (fn, line, model, n))
    out.append("%s: %d names checked" % (fn, checked))
# selection values used in domains for onsite_payment_method / states
FO = env["fix.field.order"]
out.append("field order onsite methods: %s" % [k for k, _ in FO._fields["onsite_payment_method"].selection])
out.append("consignment states: %s" % [k for k, _ in env["fix.consignment"]._fields["state"].selection])
print("\n".join(out))
env.cr.rollback()
