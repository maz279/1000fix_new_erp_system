u = env["res.users"].search([("login", "=", "jahidul.alam@1000fix.com")])
print("cashier", u.login, "OUs", len(u.operating_unit_ids) if "operating_unit_ids" in u._fields else "-")
for m in ("fix.ar.invoice", "fix.ar.receipt", "fix.cash.shift", "fix.counter.sale", "fix.service.order", "fix.cash.id.check"):
    try:
        ok = env[m].with_user(u).has_access("read")
    except Exception as e:
        ok = "err %s" % e
    print(m, "read", ok, "| create", env[m].with_user(u).has_access("create"))
inv = env["fix.ar.invoice"].search([], limit=1)
print("invoices on fix_real", env["fix.ar.invoice"].search_count([]))
bm = env["res.users"].search([("share", "=", False), ("active", "=", True)]).filtered(lambda x: x.has_group("cd_front_desk.group_fd_branch_manager"))
ous = set()
for x in bm:
    ous |= set(x.operating_unit_ids.ids)
br = env["fix.branch"].search([("active", "=", True)])
print("branches", len(br), "branch OUs without an FD branch manager:", len(set(br.mapped("operating_unit_id").ids) - ous))
print("branch OUs without an FD cashier:", len(set(br.mapped("operating_unit_id").ids) - set(u.operating_unit_ids.ids)))
env.cr.rollback()
