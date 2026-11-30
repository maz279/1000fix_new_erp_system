P = env["ir.config_parameter"].sudo()
Users = env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)])
print("internal active users", len(Users))
for x in ["cd_service_order.group_so_cashier", "cd_service_order.group_so_commercial_approver",
          "cd_service_order.group_so_qc_inspector", "cd_service_order.group_so_supervisor",
          "cd_workshop.group_fix_workshop_manager", "cd_workshop.group_fix_workshop_qc_inspector",
          "cd_workshop.group_fix_workshop_user", "cd_entity_config.group_dofa_tier_2",
          "account.group_account_manager", "cd_front_desk.group_fd_cashier",
          "cd_warranty_claims.group_warranty_claims_officer", "cd_service_order.group_so_user" ]:
    g = env.ref(x, raise_if_not_found=False)
    if not g:
        print("NOGROUP", x); continue
    holders = Users.filtered(lambda u: g in u.all_group_ids) if "all_group_ids" in Users._fields else Users.filtered(lambda u: u.has_group(x))
    print("GROUP", x, len(holders), [u.login for u in holders][:6])
for k in ["cd_service_order.estimate_threshold_customer", "cd_service_order.estimate_threshold_dual",
          "cd_service_order.repair_warranty_days", "cd_service_order.abandon_after_days",
          "cd_service_order.uncollected_reminder_days", "cd_service_order.delivery_evidence_required",
          "cd_service_order.warranty_requires_verified", "cd_service_order.amc_requires_contract",
          "cd_service_order.warranty_excludes_customer_damage", "cd_service_order.loyalty_priority",
          "cd_workshop.burn_in_min_minutes", "cd_workshop.qc_requires_instrument",
          "cd_billing_engine.account_code.ar", "cd_billing_engine.account_code.revenue",
          "cd_billing_engine.account_code.vat_output", "cd_cash_position.account_code.branch_cash"]:
    print("PARAM", k, repr(P.get_param(k)))
print("--- params cd_workshop / estimate / sla ---")
for p in P.search([("key", "=like", "cd_workshop.%")]) | P.search([("key", "ilike", "sla")]) | P.search([("key", "ilike", "estimate")]) | P.search([("key", "ilike", "labour")]) | P.search([("key", "ilike", "stock_gl")]) | P.search([("key", "ilike", "110999")]):
    print("  ", p.key, "=", p.value)
W = env["fix.workshop"].sudo().search([])
print("workshops", len(W))
for w in W:
    vals = {f: (w[f].display_name if hasattr(w[f], "display_name") and w._fields[f].type == "many2one" else w[f])
            for f in ("name", "code", "branch_id", "labour_rate_per_hour", "m15_location_id", "is_esd_certified", "company_id", "operating_unit_id") if f in w._fields}
    print("  WS", vals)
B = env["fix.workshop.bench"].sudo().search([])
print("benches", len(B), "by ws", {w.name: len(B.filtered(lambda b: b.workshop_id == w)) for w in W})
SO = env["fix.service.order"].sudo().with_context(active_test=False)
print("service orders", SO.search_count([]), {s: SO.search_count([("state", "=", s)]) for s in ["draft","intake","diagnostic","approved","in_repair","ready","delivered","closed","cancelled"]})
J = env["fix.workshop.job"].sudo()
print("workshop jobs", J.search_count([]))
print("estimates", env["fix.estimate"].sudo().search_count([]))
Pol = env["fix.sla.policy"].sudo().with_context(active_test=False).search([])
print("sla policies", len(Pol))
for p in Pol[:10]:
    print("  POL", p.id, p.display_name, {f: (p[f].display_name if p._fields[f].type == "many2one" else p[f]) for f in p._fields if any(s in f for s in ("calendar", "hour", "business", "response", "resolution", "active", "channel", "priority")) and p._fields[f].type in ("many2one","float","integer","boolean","char","selection")})
Card = env["fix.rate.card"].sudo()
print("rate cards", Card.search_count([]), "released", Card.search_count([("state", "=", "released")]))
print("parts schemes", env["fix.parts.price.scheme"].sudo().search_count([]) if "fix.parts.price.scheme" in env else "n/a")
print("price floors", env["fix.price.floor"].sudo().search_count([]) if "fix.price.floor" in env else "n/a")
cal = env["resource.calendar"].sudo().search([])
print("calendars", [(c.id, c.name, c.tz, len(c.attendance_ids), len(c.global_leave_ids) if "global_leave_ids" in c._fields else None) for c in cal])
for m in ["fix.public.holiday", "fix.holiday", "hr.public.holiday", "fix.business.calendar", "fix.calendar.holiday"]:
    if m in env:
        print("MODEL", m, env[m].sudo().search_count([]))
print("branches", env["fix.branch"].sudo().search_count([]), "with OU", env["fix.branch"].sudo().search_count([("operating_unit_id", "!=", False)]))
Q = env["fix.qc.checklist"].sudo()
print("qc checklists", Q.search_count([]))
print("ar invoices", env["fix.ar.invoice"].sudo().search_count([]), "receipts", env["fix.ar.receipt"].sudo().search_count([]))
seq = env["ir.sequence"].sudo().search([("code", "in", ["fix.service.order", "fix.workshop.job", "fix.ar.invoice"])])
print("seqs", [(s.code, s.prefix, s.number_next_actual, s.use_date_range, s.implementation) for s in seq])
env.cr.rollback()
