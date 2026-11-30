import re
base = r"C:\software_project\software_project_14\1000 fix\a02aud-wt\1000_fix_codebase\addons\platform\cd_p03_portal\static\src\a02"
out = []
for fn in ("m01.js", "m31.js"):
    src = open(base + "\\" + fn, encoding="utf-8").read()
    parts = re.split(r"\n\s*'(M\d+[-A-Za-z0-9_:]*)':\s*\{", src)
    total = 0
    for i in range(1, len(parts), 2):
        key, body = parts[i], parts[i + 1]
        m = re.search(r"model:\s*'([\w.]+)'", body)
        if not m:
            continue
        model = m.group(1)
        if model not in env:
            out.append("%s %s MODEL MISSING %s" % (fn, key, model)); continue
        M = env[model]
        names = set()
        for c in re.findall(r"cols:\s*\[([^\]]*)\]", body):
            names |= set(re.findall(r"'([\w.]+)'", c))
        names |= set(re.findall(r"name:\s*'([\w.]+)'", body))
        for fm in re.findall(r"field:\s*'([\w.]+)'", body):
            names.add(fm)
        subs = [M._fields[f].comodel_name for f in M._fields if M._fields[f].type == "one2many"]
        for n in sorted(names):
            total += 1
            head = n.split(".")[0]
            if head in M._fields:
                continue
            if any(head in env[s]._fields for s in subs if s in env):
                continue
            out.append("%s %s %s: field '%s' NOT on model" % (fn, key, model, n))
        # domain fields
        for d in re.findall(r"domain:\s*\[\[\s*'([\w.]+)'", body):
            if d.split(".")[0] not in M._fields:
                out.append("%s %s domain field %s missing" % (fn, key, d))
    out.append("%s checked %d refs" % (fn, total))
print("\n".join(out))
env.cr.rollback()
