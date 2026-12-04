/** @odoo-module **/

/* =====================================================================
 * P03 Operations Workspace — Dynamics-365 Canonical Shell & 13 Archetypes
 * Port of Prototype UX (FIX-UXD-2026-001) for 1000 FiX Services Ltd.
 *
 * DATA POLICY (03-DATA-STRATEGY): every number rendered in this shell is
 * read from the live backend (rpc → /p03/* controllers over real Odoo
 * models). Where a surface has no backend phase yet, the workspace renders
 * an empty state — never an invented value.
 * ===================================================================== */

import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { rpc } from "@web/core/network/rpc";
import { user } from "@web/core/user";
import { Component, onWillStart, onWillUnmount, onMounted, useState, markup } from "@odoo/owl";
import { P03_AREAS, P03_MODULES, P03_ROLES, generateGridData, P03_LIVE_SCREENS, P03_MODULE_CREATE, P03_FORM_MODELS, P03_FORM_CHIPS, P03_DATA_SCREENS } from "./p03_modules_meta";
import { P03_BN, P03_STATES } from "./p03_i18n";
import { P03_REPORT_ROUTES } from "./p03_modules_meta";

// Register rpc & user services in Odoo services registry to guarantee useService resolves cleanly
export const rpcService = {
    start() {
        return rpc;
    },
};
if (!registry.category("services").contains("rpc")) {
    registry.category("services").add("rpc", rpcService);
}

export const userService = {
    start() {
        return user;
    },
};
if (!registry.category("services").contains("user")) {
    registry.category("services").add("user", userService);
}

function esc(s) {
    return String(s == null ? "" : s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function path(pts) {
    return pts
        .map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1))
        .join(" ");
}

/* Money display only — BN-007 South-Asian grouping; null-safe. */
function fmtBDT(v) {
    return v == null ? "—" : `৳ ${Number(v).toLocaleString("en-IN")}`;
}

function fmtNum(v) {
    return v == null ? "—" : Number(v).toLocaleString("en-IN");
}

/* Chart palette resolves through the conformance token aliases (CFM-01). */
const CHART_VARS = [
    "var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)",
    "var(--chart-5)", "var(--chart-6)", "var(--chart-7)", "var(--chart-8)",
];

function fxSparkSvg(data, colorVar) {
    if (!data || data.length < 2) return "";
    const w = 52, h = 18;
    const mn = Math.min(...data);
    let mx = Math.max(...data);
    if (mx === mn) mx = mn + 1;
    const pts = data.map((v, i) => [
        2 + (i * (w - 4)) / (data.length - 1),
        h - 2 - ((v - mn) / (mx - mn)) * (h - 4),
    ]);
    return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">` +
        `<path d="${path(pts)}" fill="none" stroke="${colorVar}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>` +
        `<circle cx="${pts[pts.length - 1][0].toFixed(1)}" cy="${pts[pts.length - 1][1].toFixed(1)}" r="2" fill="${colorVar}"/>` +
        `</svg>`;
}

function fxLineSvg(labels, values) {
    if (!values || values.every((v) => !v)) return "";
    const W = 480, H = 180, padL = 40, padB = 24, padT = 12;
    const mx = Math.max(...values, 1) * 1.08;
    const mn = 0;
    const X = (i) => padL + (i * (W - padL - 8)) / (labels.length - 1);
    const Y = (v) => H - padB - ((v - mn) / (mx - mn)) * (H - padB - padT);
    const col = CHART_VARS[0];

    let g = `<svg width="${W}" height="${H}" role="img" aria-label="Service orders — 12-month trend chart" class="chart">`;
    for (let k = 0; k <= 4; k++) {
        const yy = padT + (k * (H - padB - padT)) / 4;
        const val = mx - (k * (mx - mn)) / 4;
        g += `<line x1="${padL}" x2="${W - 6}" y1="${yy}" y2="${yy}" stroke="var(--stroke)" stroke-width="1"/>` +
            `<text x="${padL - 6}" y="${yy + 3}" text-anchor="end" font-size="9" fill="var(--ink-500)">${Math.round(val)}</text>`;
    }
    labels.forEach((l, i) => {
        g += `<text x="${X(i)}" y="${H - 6}" text-anchor="middle" font-size="9" fill="var(--ink-500)">${esc(l)}</text>`;
    });
    const pts = values.map((v, i) => [X(i), Y(v)]);
    g += `<path d="${path(pts)}" fill="none" stroke="${col}" stroke-width="2.2" stroke-linecap="round"/>`;
    pts.forEach(([x, y]) => {
        g += `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="${col}"/>`;
    });
    g += `<rect x="${padL + 180}" y="4" width="8" height="8" fill="${col}"/>` +
        `<text x="${padL + 192}" y="12" font-size="9" fill="var(--ink-900)">Service orders / month</text>`;
    return g + "</svg>";
}

function fxDonutSvg(data, centre, centreSub) {
    if (!data || !data.length) return "";
    const S = 180, R = S / 2 - 14, r = R - 24, cx = S / 2, cy = S / 2;
    const total = data.reduce((a, b) => a + b.v, 0);
    if (!total) return "";
    let a0 = -Math.PI / 2;
    let paths = "";
    data.forEach((d, i) => {
        const span = (d.v / total) * 2 * Math.PI;
        const a1 = a0 + span;
        const large = span > Math.PI ? 1 : 0;
        const dStr =
            `M ${cx + R * Math.cos(a0)} ${cy + R * Math.sin(a0)} ` +
            `A ${R} ${R} 0 ${large} 1 ${cx + R * Math.cos(a1)} ${cy + R * Math.sin(a1)} ` +
            `L ${cx + r * Math.cos(a1)} ${cy + r * Math.sin(a1)} ` +
            `A ${r} ${r} 0 ${large} 0 ${cx + r * Math.cos(a0)} ${cy + r * Math.sin(a0)} Z`;
        paths += `<path d="${dStr}" fill="${CHART_VARS[i % CHART_VARS.length]}" stroke="var(--surface)" stroke-width="1.5"/>`;
        a0 = a1;
    });
    return `<svg width="${S}" height="${S}" viewBox="0 0 ${S} ${S}" role="img" aria-label="Intake channel mix donut chart" class="chart">` +
        paths +
        `<circle cx="${cx}" cy="${cy}" r="${r - 1}" fill="var(--surface)"/>` +
        `<text x="${cx}" y="${cy - 2}" text-anchor="middle" font-size="13" font-weight="700" fill="var(--ink-900)">${esc(centre || "")}</text>` +
        `<text x="${cx}" y="${cy + 12}" text-anchor="middle" font-size="8" fill="var(--ink-500)">${esc(centreSub || "")}</text>` +
        `</svg>`;
}

/* Horizontal bar chart — role-center pipeline / headcount distributions.
 * Live rows only; empty input renders nothing (caller shows empty state). */
function fxBarSvg(rows, unit) {
    if (!rows || !rows.length) return "";
    const W = 480, rowH = 24, padL = 150, padT = 6;
    const H = Math.min(rows.length * rowH + padT + 6, 260);
    const mx = Math.max(...rows.map((r) => r.value), 1);
    let g = `<svg width="${W}" height="${H}" role="img" aria-label="Live bar chart" class="chart">`;
    rows.slice(0, Math.floor((H - padT - 6) / rowH)).forEach((r, i) => {
        const y = padT + i * rowH;
        const w = ((r.value / mx) * (W - padL - 56)) || 0;
        const col = CHART_VARS[i % CHART_VARS.length];
        g += `<text x="${padL - 8}" y="${y + 13}" text-anchor="end" font-size="10" fill="var(--ink-900)">${esc(String(r.label).slice(0, 24))}</text>` +
            `<rect x="${padL}" y="${y + 3}" width="${Math.max(w, 1).toFixed(1)}" height="${rowH - 10}" rx="3" fill="${col}"/>` +
            `<text x="${padL + Math.max(w, 1) + 6}" y="${y + 13}" font-size="10" fill="var(--ink-500)">${Number(r.value).toLocaleString("en-IN")} ${esc(unit)}</text>`;
    });
    return g + "</svg>";
}

/* BPF stage ids ↔ model states (AS-06 vocabulary). */
const STAGE_OF_STATE = {
    draft: 1, intake: 1, diagnostic: 2, estimate_pending: 3,
    estimate_sent: 3, awaiting_approval: 3, approved: 4, in_repair: 5,
    qc_pending: 6, qc_failed: 5, ready: 7, delivered: 8, closed: 8,
    cancelled: 8,
};
const STATE_OF_STAGE = {
    1: "intake", 2: "diagnostic", 3: "estimate_pending", 4: "approved",
    5: "in_repair", 6: "qc_pending", 7: "ready", 8: "delivered",
};

const SERVICE_TYPE_LABELS = {
    // mirrors fix.service.order.service_type (16 channels) — D10 fix, M01
    // audit 2026-11-06: legends/tables must never fall back to raw keys.
    walk_in: "Walk-in Counter", collection: "Collection/Delivery",
    onsite: "On-site", mail_in: "Mail-in", corporate: "Corporate/Bulk",
    web_portal: "Web Portal (P01)", mobile_app: "Customer Mobile App (P04)",
    whatsapp: "WhatsApp (M27)", ai_assistant: "AI Assistant (M32)",
    hotline: "Hotline 16743", email: "Email Intake",
    b2b_bulk: "B2B Portal Bulk Upload", marketplace: "Marketplace (M12)",
    partner_referral: "Partner Referral (M40)", msp_alert: "MSP Alert (M05)",
    pm_schedule: "Contract Preventive Schedule (M08)",
};

const STATE_LABELS = {
    draft: "Draft", intake: "Received", diagnostic: "Diagnosing",
    estimate_pending: "Estimate", estimate_sent: "Estimate Sent",
    awaiting_approval: "Awaiting Approval", approved: "Approved",
    in_repair: "In Progress", qc_pending: "QC Check", qc_failed: "QC Rework",
    ready: "Ready", delivered: "Delivered", closed: "Closed",
    cancelled: "Cancelled",
    pending: "Pending", assigned: "Assigned", in_progress: "In Progress",
    completed: "Completed", failed: "Failed",
};

/* P03 picker standard: a choice list longer than this opens the search popup */
const PICK_POPUP_MIN = 10;

const ATTACH_ICONS = { pdf: "📋", jpg: "📷", jpeg: "📷", png: "🔬", webp: "📷" };

export class P03Workspace extends Component {
    static template = "cd_p03_portal.P03Workspace";

    setup() {
        this.areas = P03_AREAS;
        this.modules = P03_MODULES;
        this.roles = P03_ROLES;
        this.rpc = rpc;
        try {
            this.rpcService = useService("rpc");
        } catch (_) {
            this.rpcService = rpc;
        }
        this.actionService = useService("action");
        this.userService = user;
        try {
            this.userService = useService("user") || user;
        } catch (_) {
            this.userService = user;
        }

        // ---- language (DE-17): exactly ONE language at a time. Priority:
        // portal embed hint → per-browser memory → the Odoo user's lang.
        // The toggle persists; embedded portals push p03:set-locale.
        this._onEmbedLocale = (ev) => {
            const data = ev.data || {};
            if (data.type === "p03:set-locale" && (data.locale === "bn" || data.locale === "en")) {
                this.setLang(data.locale, { persist: true });
            }
        };

        this.state = useState({
            // the P03 picker standard's one popup (pickerOpen)
            picker: null,
            viewMode: "home", // 'home' | 'workspace' | 'freg' | 'screen' | 'record' | 'console' | 'form' | 'dispatch_console' | 'branch_console' | 'workshop_console'
            activeTab: "home",
            openTabs: [
                { id: "home", title: "Role Center", icon: "⊞", mode: "home" }
            ],

            // 16 Role Workspaces State (RP-004 §4.2; executive oversight
            // center added for the C-suite). roleCenter carries the
            // person-aware payload from /p03/role_center — when present the
            // home page renders the signed-in person's own centers.
            activeRoleId: "service_intake",
            roleCenter: null,
            dispatchMapData: null,
            consoleData: null,
            selectedBranchId: null,
            mapSelectedPin: null,
            mapZoom: "dhaka", // 'national' | 'dhaka'
            quickDispatchModalOpen: false,
            quickDispatchOrder: null,

            activeModuleId: "M01",
            activeModule: P03_MODULES.M01,

            // Sub-Module Capability State (freg)
            activeFreg: null,

            // Operational Screen State (screen / grid)
            activeScreen: null,
            gridFilter: {
                branch: "All branches",
                status: "All",
                search: "",
                viewPill: "all"
            },
            filteredGridRows: [],

            // Master-Detail Record State — populated ONLY from the backend
            activeRecord: null,
            recordActiveTab: "overview",
            recordLines: [],
            recordAttachments: [],
            recordAuditTrail: [],

            // M19 GL in-workspace screens (the D365 pilot): one state object
            // carrying the active screen kind, its live data from /p03/gl/*,
            // the CoA FactBox selection, the JE editor and the close console.
            gl: null,

            // 5-Tab Enterprise Data-Entry Form Modal State — blank inputs
            formModalOpen: false,
            modalStep: 1,
            formData: this.blankForm(),

            // Navigation and Shell State
            navExpanded: true,
            moduleSearchQuery: "",
            megaMenuOpen: false,
            tellMeOpen: false,
            tellMeQuery: "",
            tellMeLiveRecords: [],
            dispatchModalOpen: false,
            inventoryModalOpen: false,
            theme: "light",
            density: "compact",
            lang: "en",
            personaId: "super_admin",
            toastMessage: "",
            toastVisible: false,

            // Modal forms — blank; validated server-side (AS-09)
            dispatchForm: { technician: "", vanRoute: "", etaWindow: "", notes: "" },
            inventoryForm: { partSku: "", partName: "", qty: 1, bin: "" },

            // Live backend caches
            stats: null,
            recentOrders: [],

            // Universal RECORD TAB pane (user directive 2026-10-29: a record
            // opens in its OWN tab, never inline below the grid). Holds
            // { tabId, kind, id, title, subtitle, loading, data, error, ... }.
            recView: null,
        });

        // Per-tab record payload cache: switching between record tabs is
        // instant and in-progress data is not refetched (ServiceNow/xmatix
        // session-tab guidance — state preservation on return).
        this._recCache = {};
        this._REC_TAB_CAP = 16;

        this.bpfStages = [
            { id: 1, name: "Received", state: "intake" },
            { id: 2, name: "Diagnosing", state: "diagnostic" },
            { id: 3, name: "Estimate", state: "estimate_pending" },
            { id: 4, name: "Approved", state: "approved" },
            { id: 5, name: "In Progress", state: "in_repair" },
            { id: 6, name: "QC Check", state: "qc_pending" },
            { id: 7, name: "Ready for Delivery", state: "ready" },
            { id: 8, name: "Delivered", state: "delivered" }
        ];

        // Branch filter list — real fix.branch values, loaded with stats.
        this.branchOptions = [];

        // Global Alt+Q / Ctrl+K Tell-ME shortcut
        if (typeof window !== "undefined") {
            window.addEventListener("keydown", (ev) => {
                if ((ev.altKey && (ev.key === "q" || ev.key === "Q")) || ((ev.ctrlKey || ev.metaKey) && ev.key === "k")) {
                    ev.preventDefault();
                    this.state.tellMeOpen = !this.state.tellMeOpen;
                } else if (ev.key === "Escape" && this.state.tellMeOpen) {
                    this.state.tellMeOpen = false;
                }
            });
        }

        // --- P01 portal embed channel --------------------------------------
        // The Next.js customer portal embeds this workspace in a cross-origin
        // iframe (:3000 framing :8069 — allowed by cd_portal_embed's frame
        // policy) and drives it to a module/screen via postMessage. The
        // parent retries `p03:open` until the ack below, so mounting order
        // is irrelevant.
        this._onPortalMessage = (ev) => {
            const data = ev && ev.data;
            if (!data || data.type !== "p03:open") {
                return;
            }
            const mid = P03_MODULES[data.m] ? data.m : null;
            if (!mid) {
                return;
            }
            // Set the module BEFORE the screen: openScreen alone leaves the
            // breadcrumb and the module rail on whatever was last open, so a
            // deep-linked screen showed another module's context entirely
            // (A04 audit, 2026-10-31 — the P01 portal embed uses this path).
            this.openModule(mid);
            if (data.s && typeof data.s === "string" && data.s.length <= 64) {
                this.openScreen(data.s);
            }
            if (ev.source && ev.source.postMessage) {
                ev.source.postMessage(
                    { type: "p03:opened", m: mid, s: data.s || null },
                    ev.origin
                );
            }
        };
        window.addEventListener("message", this._onPortalMessage);
        this._initLang();
        window.addEventListener("message", this._onEmbedLocale);
        onMounted(() => {
            // A11y: suppress keyboard trap on hidden Odoo stock navbar
            const nav = document.querySelector(".o_navbar");
            if (nav) {
                nav.setAttribute("aria-hidden", "true");
                nav.setAttribute("inert", "");
            }
        });

        onWillUnmount(() => {
            const nav = document.querySelector(".o_navbar");
            if (nav) {
                nav.removeAttribute("aria-hidden");
                nav.removeAttribute("inert");
            }
            window.removeEventListener("message", this._onPortalMessage);
            if (this._onEmbedLocale) window.removeEventListener("message", this._onEmbedLocale);
        });

        onWillStart(async () => {
            await Promise.all([
                this.loadStats(),
                this.loadRoleCenter(),
                this.loadRecentOrders(),
                this.loadDispatchMap(),
                this.loadConsoleData(),
            ]);
            // client-action params (mega menu / deep links): the action may
            // carry {module_id, screen_id} — land directly on that screen.
            const params =
                (this.props && (this.props.actionParams || (this.props.action && this.props.action.params))) || {};
            const mid = params.module_id || params.moduleId;
            const sid = params.screen_id || params.screenId;
            if (mid && P03_MODULES[mid]) {
                this.openModule(mid);
                if (sid && typeof sid === "string" && sid.length <= 64) {
                    this.openScreen(sid);
                }
            }
        });
    }

    blankForm() {
        return {
            customer_name: "",
            customer_phone: "",
            branch_name: "",
            service_type: "walk_in",
            entitlement: "standard",
            corporate_client: "",
            priority: "normal",
            brand: "",
            model: "",
            serial: "",
            fault_description: "",
            fault_description_bn: "",
            pre_existing_damage: false,
            power_adapter_received: false,
            lines: [{ desc: "", type: "Part", qty: 1, price: 0 }]
        };
    }

    async loadStats() {
        try {
            const res = await this.rpc("/p03/stats", {});
            if (res) {
                this.state.stats = res;
                this.branchOptions = res.branches || [];
                this.technicianOptions = res.technicians || [];
            }
        } catch (e) {
            console.warn("Could not fetch /p03/stats:", e);
        }
    }

    /* Person-aware Role Center (RP-004 §4.2 + role-center research): the
     * signed-in person's identity card, register-resolved roles, per-role
     * KPI cues / charts / actions / modules. Failure degrades silently to
     * the legacy static home — the workspace never blanks. */
    async loadRoleCenter() {
        try {
            const res = await this.rpc("/p03/role_center", {});
            if (res && res.person) {
                this.state.roleCenter = res;
                if (res.no_center) {
                    // no register role resolves to a center: no console is
                    // selected (the switcher shows none, never all sixteen)
                    this.state.activeRoleId = null;
                } else if (res.default && this.rolesList.some((r) => r.id === res.default)) {
                    this.state.activeRoleId = res.default;
                }
            }
        } catch (e) {
            console.warn("Could not fetch /p03/role_center:", e);
        }
    }

    /* Lazy cues when a center was not in the boot payload (admin preview of
     * a role the person does not hold). */
    async loadRoleCenterKpis(wsId) {
        if (!this.state.roleCenter) return;
        if (this.state.roleCenter.kpis[wsId]) return;
        try {
            const res = await this.rpc("/p03/role_center_kpis", { ws: wsId });
            if (res && res.ws) {
                this.state.roleCenter.kpis[wsId] = res.kpis;
                this.state.roleCenter.charts[wsId] = res.charts;
                this.state.roleCenter["headline_" + wsId] = res.headline;
            }
        } catch (e) {
            console.warn("Could not fetch /p03/role_center_kpis:", e);
        }
    }

    async loadDispatchMap() {
        try {
            const res = await this.rpc("/p03/dispatch/map_data", {});
            if (res && res.success) {
                this.state.dispatchMapData = res;
            }
        } catch (e) {
            console.warn("Could not fetch /p03/dispatch/map_data:", e);
        }
    }

    async loadConsoleData(branchId) {
        try {
            const params = branchId ? { branch_id: branchId } : {};
            const res = await this.rpc("/p03/consoles/data", params);
            if (res && res.success) {
                this.state.consoleData = res;
            }
        } catch (e) {
            console.warn("Could not fetch /p03/consoles/data:", e);
        }
    }

    // --- 15 Role Workspaces Getters & Actions ---
    get noRoleCenter() {
        return Boolean(this.state.roleCenter && this.state.roleCenter.no_center);
    }

    get activeRole() {
        if (this.noRoleCenter) {
            return {
                id: null, icon: "👤", code: "—",
                en: "My Workspace", bn: "আমার ওয়ার্কস্পেস",
                desc: "No role center is assigned to this account",
            };
        }
        if (Array.isArray(this.roles)) {
            return this.roles.find(r => r.id === this.state.activeRoleId) || this.roles[0] || {};
        }
        return (this.roles && this.roles[this.state.activeRoleId]) || {};
    }

    get rolesList() {
        const all = Array.isArray(this.roles) ? this.roles : Object.values(this.roles || {});
        const rc = this.state.roleCenter;
        let list = all;
        if (rc && Array.isArray(rc.roles)) {
            // The pills show the person's OWN resolved centers; administrators
            // preview the full register (D365 profile-preview pattern).
            if (!rc.is_admin) {
                const mine = rc.roles.map((r) => r.ws);
                // An empty result stays empty. Falling back to the full
                // list here showed all 16 centers to anyone the register
                // could not place (partner accounts, unmapped roles).
                list = all.filter((r) => mine.includes(r.id));
            }
            // Person-aware C-suite labeling: the executive pill carries the
            // holder's register title/code (e.g. "R-54 Chief Operating
            // Officer"), never the generic R-EX placeholder.
            const labels = rc.role_labels || {};
            const codes = rc.role_codes || {};
            list = list.map((r) => {
                const next = { ...r };
                // register code of the role the person actually holds
                if (codes[r.id]) next.code = codes[r.id];
                if (r.id === "executive" && labels.executive) next.en = labels.executive;
                return next;
            });
        }
        return list;
    }

    /* --- Person-aware Role Center getters (home page) --- */
    get personCard() {
        return this.state.roleCenter?.person || null;
    }

    get roleBadge() {
        const rc = this.state.roleCenter;
        if (!rc || !Array.isArray(rc.roles)) return null;
        const hit = rc.roles.find((r) => r.ws === this.state.activeRoleId);
        if (!hit) return null;
        const srcLabel = hit.source === "assignment" ? "access register"
            : hit.source === "groups" ? "held permission groups"
            : "suggested by job title";
        return hit.code ? `${hit.code} ${hit.name} · ${srcLabel}` : `${hit.name} · ${srcLabel}`;
    }

    get roleHeadline() {
        const rc = this.state.roleCenter;
        if (!rc) return "";
        return rc["headline_" + this.state.activeRoleId] ||
            (this.state.activeRoleId === rc.default ? rc.headline : "");
    }

    get roleKpis() {
        const rc = this.state.roleCenter;
        if (!rc) return [];
        return (rc.kpis && rc.kpis[this.state.activeRoleId]) || [];
    }

    get roleActions() {
        const rc = this.state.roleCenter;
        if (!rc) return [];
        const spec = rc.specs && rc.specs[this.state.activeRoleId];
        return spec ? spec.actions : [];
    }

    get roleModules() {
        const rc = this.state.roleCenter;
        if (!rc) return [];
        const spec = rc.specs && rc.specs[this.state.activeRoleId];
        return spec ? spec.modules : [];
    }

    get roleTeam() {
        return (this.state.roleCenter && this.state.roleCenter.team) || [];
    }

    fmtKpiValue(kpi) {
        if (kpi.value === null || kpi.value === undefined) return "—";
        if (kpi.fmt === "bdt") return fmtBDT(kpi.value);
        if (kpi.fmt === "pct") return `${kpi.value}%`;
        return fmtNum(kpi.value);
    }

    onRcAction(actionId) {
        switch (actionId) {
            case "new_order": return this.onModuleNew();
            case "dispatch": return this.openDispatchConsole();
            case "branch": return this.openBranchConsole();
            case "workshop": return this.openWorkshopConsole();
            case "reports": return this.openReportCenter();
            default: break;
        }
    }

    rcActionLabel(actionId) {
        const labels = {
            new_order: "+ New Service Order",
            dispatch: "🗺 Dispatch & Map",
            branch: "🏢 Branch Console",
            workshop: "🔧 Workshop Console",
            reports: "▤ Report Center",
        };
        return labels[actionId] || actionId;
    }

    /* Registry totals computed from the loaded meta so rendered copy (mega
     * menu header, rail annotations) can never drift from the data. */
    get areaCount() {
        return this.areas.length;
    }

    get moduleCount() {
        return Object.keys(this.modules).length;
    }

    switchRole(roleId) {
        const r = this.rolesList.find(role => role.id === roleId);
        if (r) {
            this.state.activeRoleId = roleId;
            this.showToast(`Switched workspace: ${r.en} (${r.code})`);
            this.loadRoleCenterKpis(roleId);
        }
    }

    // --- Dispatch Console & Interactive Live Map Methods ---
    setMapZoom(zoom) {
        this.state.mapZoom = zoom;
    }

    projectCoord(lat, lng, width = 640, height = 480) {
        if (!lat || !lng) return { x: Math.round(width / 2), y: Math.round(height / 2) };
        if (this.state.mapZoom === "dhaka") {
            const minLat = 23.68, maxLat = 23.92;
            const minLng = 90.32, maxLng = 90.48;
            const x = ((lng - minLng) / (maxLng - minLng)) * (width - 80) + 40;
            const y = height - (((lat - minLat) / (maxLat - minLat)) * (height - 80) + 40);
            return {
                x: Math.max(25, Math.min(width - 25, Math.round(x))),
                y: Math.max(25, Math.min(height - 25, Math.round(y)))
            };
        } else {
            const minLat = 20.6, maxLat = 26.6;
            const minLng = 88.0, maxLng = 92.8;
            const x = ((lng - minLng) / (maxLng - minLng)) * (width - 80) + 40;
            const y = height - (((lat - minLat) / (maxLat - minLat)) * (height - 80) + 40);
            return {
                x: Math.max(25, Math.min(width - 25, Math.round(x))),
                y: Math.max(25, Math.min(height - 25, Math.round(y)))
            };
        }
    }

    get branchPins() {
        const branches = this.state.dispatchMapData?.branches || [];
        return branches.map(b => {
            const pt = this.projectCoord(b.lat, b.lng);
            return { ...b, x: pt.x, y: pt.y };
        });
    }

    get techPins() {
        const techs = this.state.dispatchMapData?.technicians || [];
        return techs.map(t => {
            const pt = this.projectCoord(t.lat, t.lng);
            return { ...t, x: pt.x, y: pt.y };
        });
    }

    get orderPins() {
        const orders = this.state.dispatchMapData?.orders || [];
        return orders.map(o => {
            const pt = this.projectCoord(o.lat, o.lng);
            return { ...o, x: pt.x, y: pt.y };
        });
    }

    get dhakaGeofenceCircle() {
        const pt = this.projectCoord(23.8000, 90.4000);
        const r = this.state.mapZoom === "dhaka" ? 140 : 26;
        return { cx: pt.x, cy: pt.y, r };
    }

    selectMapPin(item, pinType) {
        this.state.mapSelectedPin = { ...item, pinType };
    }

    clearMapPin() {
        this.state.mapSelectedPin = null;
    }

    openQuickDispatch(order) {
        this.state.quickDispatchOrder = order;
        this.state.quickDispatchModalOpen = true;
    }

    closeQuickDispatch() {
        this.state.quickDispatchModalOpen = false;
        this.state.quickDispatchOrder = null;
    }

    async assignTechFromMap(techName) {
        const orderId = this.state.quickDispatchOrder?.id ||
                        (this.state.mapSelectedPin?.pinType === "order" ? this.state.mapSelectedPin.id : null);
        if (!orderId) {
            this.showToast(this.t('Please select an active order to assign.'));
            return;
        }
        try {
            const res = await this.rpc("/p03/dispatch/assign", {
                order_id: orderId,
                technician: techName,
            });
            if (res && res.success) {
                this.showToast(`Technician ${res.technician} assigned to order #${orderId} ✓`);
                this.closeQuickDispatch();
                this.clearMapPin();
                await Promise.all([
                    this.loadDispatchMap(),
                    this.loadRecentOrders(),
                ]);
            } else {
                this.showToast(res?.error || "Dispatch assignment refused.");
            }
        } catch (err) {
            this.showToast(this.t('Dispatch assignment failed — see server log.'));
        }
    }

    // --- Consoles Navigation & Instant Operations ---
    openDispatchConsole() {
        this.state.viewMode = "dispatch_console";
        this.ensureTab("console-dispatch", "🗺 Dispatch Console & Map", "🗺", "dispatch_console");
        this.loadDispatchMap();
    }

    openBranchConsole() {
        this.state.viewMode = "branch_console";
        this.ensureTab("console-branch", "🏢 Branch Operations Console", "🏢", "branch_console");
        this.loadConsoleData(this.state.selectedBranchId);
    }

    openWorkshopConsole() {
        this.state.viewMode = "workshop_console";
        this.ensureTab("console-workshop", "🔧 Workshop & Bench Console", "🔧", "workshop_console");
        this.loadConsoleData(this.state.selectedBranchId);
    }

    async filterBranchConsole(branchId) {
        this.state.selectedBranchId = branchId ? parseInt(branchId) : null;
        await this.loadConsoleData(this.state.selectedBranchId);
        this.showToast(branchId ? `Branch filter updated: #${branchId}` : "Showing all branches");
    }

    async quickNotifyCustomer(customerName, orderId) {
        // REAL action: logs a collection notification on the order's
        // chatter (mail.thread) — the SMS channel dispatch itself lands
        // with the M27 notification phase; no fabricated "queued" claims.
        try {
            const res = await this.rpc("/p03/notify/collection", {
                order_id: orderId,
            });
            if (res && res.success) {
                this.showToast(`Collection notification logged to ${res.order} chatter ✓`);
            } else {
                this.showToast(res?.error || "Notification failed — see server log.");
            }
        } catch (e) {
            this.showToast(this.t('Notification failed — see server log.'));
        }
    }

    async quickPassQC(orderId) {
        try {
            const res = await this.rpc("/p03/service_order/advance", {
                order_id: orderId,
                target_state: "ready",
            });
            if (res && res.success) {
                this.showToast(`Order #${orderId} passed QC inspection and marked Ready for Collection ✓`);
                await Promise.all([
                    this.loadConsoleData(this.state.selectedBranchId),
                    this.loadRecentOrders(),
                ]);
            } else {
                this.showToast(res?.error || "Failed to advance order.");
            }
        } catch (e) {
            this.showToast(this.t('QC advance failed — see server log.'));
        }
    }

    async quickReworkQC(orderId) {
        try {
            const res = await this.rpc("/p03/service_order/advance", {
                order_id: orderId,
                target_state: "in_repair",
            });
            if (res && res.success) {
                this.showToast(`Order #${orderId} failed QC — returned to bench for rework ⚠`);
                await Promise.all([
                    this.loadConsoleData(this.state.selectedBranchId),
                    this.loadRecentOrders(),
                ]);
            } else {
                this.showToast(res?.error || "Failed to flag order for rework.");
            }
        } catch (e) {
            this.showToast(this.t('QC rework update failed — see server log.'));
        }
    }


    /* Template-safe formatting helpers (null → em dash, never a crash). */
    fmtBDT(v) { return fmtBDT(v); }
    fmtNum(v) { return fmtNum(v); }
    stateLabel(s) { return this.tState(s) !== s ? this.tState(s) : (STATE_LABELS[s] || s || "—"); }
    serviceTypeLabel(s) { return SERVICE_TYPE_LABELS[s] || s || "—"; }

    /* Module KPI labels. */
    get kpiLabels() {
        return (this.state.activeModule.kpis || []).map(k => k.l);
    }

    /* KPI objects for the module view; `m` is the metric key served by
     * /p03/finance/kpis (real Odoo reads) when the module has live KPIs. */
    get moduleKpis() {
        return this.state.activeModule.kpis || [];
    }

    /* `src: false` on a fragment KPI declares that the estate records no
     * data source for the measure (telephony, ML ground truth, latency
     * logs…): the tile stays "—" and says so, instead of promising a value. */
    kpiNoSource(kpi) {
        return kpi.src === false;
    }

    kpiValue(kpi) {
        if (this.kpiLive(kpi)) {
            const v = this.state.financeKpis[kpi.m];
            // BN-007 South-Asian grouping, same as the grids (lakh/crore) —
            // a KPI and its report must not disagree on digit grouping
            const num = typeof v === "number"
                ? v.toLocaleString("en-IN", { maximumFractionDigits: 2 })
                : this.t(String(v));
            // `suffix` declares the unit on the fragment's KPI (%, ৳, h…) —
            // a bare number on a rate tile reads as a count (audit D2);
            // `prefix` does the same for money (৳ 65,700).
            return (kpi.prefix || "") + num + (kpi.suffix || "");
        }
        return "—";
    }

    /* One of four tile states:
     *   "live"       — the payload carries the key with a value;
     *   "noactivity" — the payload carries the key as null: the source
     *                  exists but a rate/average has no denominator yet;
     *   "unserved"   — the key is absent (load failure, no access, or the
     *                  route has not answered);
     *   "nosource"   — the fragment declares `src: false`. */
    kpiState(kpi) {
        if (this.kpiNoSource(kpi)) { return "nosource"; }
        const p = this.state.financeKpis;
        if (!kpi.m || !p || !Object.prototype.hasOwnProperty.call(p, kpi.m)) {
            return "unserved";
        }
        return p[kpi.m] != null ? "live" : "noactivity";
    }

    kpiLive(kpi) {
        return this.kpiState(kpi) === "live";
    }

    kpiCaption(kpi) {
        // A KPI may ship its OWN basis caption: M25 sends `c`, M62 sends `basis`.
        // Either way a figure then says what it counts (A11 audit A1-F03: tiles
        // whose basis differed from what their label said). Before this the
        // caption was ignored and every tile showed a generic state line.
        const own = kpi.c || kpi.basis;
        return this.t(
            own ||
                {
                    live: "Live from Odoo",
                    noactivity: "No activity yet",
                    nosource: "No data source",
                    unserved: "No value served",
                }[this.kpiState(kpi)]
        );
    }

    kpiTitle(kpi) {
        const tail = {
            live: " — live from the Odoo backend",
            noactivity: " — the source exists but has no activity yet",
            nosource: " — the estate records no data source for this measure",
            unserved: " — the backend served no value for this measure",
        }[this.kpiState(kpi)];
        return this.t(kpi.l) + this.t(tail);
    }

    /* Is this registry screen backed by a real Odoo model (A08 live map) or
     * an in-workspace data screen (M19 GL pilot)? */
    screenLive(screenId) {
        return !!(P03_LIVE_SCREENS[screenId] || P03_DATA_SCREENS[screenId]);
    }

    /* The module's "+ New" label — finance modules create their OWN record
     * type (P03_MODULE_CREATE), everything else stays the service order. */
    get newButtonLabel() {
        const mid = this.state.activeModuleId;
        const create = P03_MODULE_CREATE[mid];
        if (create) return `+ ${this.t(create.label)}`;
        // only M01's own record is the service order: a module that declares no
        // create surface used to offer "+ New Service Order" on its page too
        // (M03 Logistics, M04 Front-Desk, M31 Workshop - 2026-11-12)
        return mid === "M01" ? this.t("+ New Service Order") : "";
    }

    onModuleNew() {
        const mid = this.state.activeModuleId;
        const create = P03_MODULE_CREATE[mid];
        if (create) {
            // M19's manual entry is the in-workspace D365 editor (draft →
            // SoD review), not the stock Odoo form.
            if (mid === "M19") {
                this.openGlJeEditor();
                return;
            }
            // M20's manual-exception invoice is the in-workspace editor too
            if (mid === "M20") {
                this.openScreen("M20-invoice");
                return;
            }
            if (create.screen && P03_DATA_SCREENS[create.screen]) {
                const cfg = P03_DATA_SCREENS[create.screen];
                this.openFormScreen(
                    create.screen,
                    { sc: { en: cfg.title || create.label, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
                    cfg
                );
                return;
            }
            if (this.openModuleFormForModel(create.model)) {
                return;
            }
            this.openModelForm(create.model, create.label);
            return;
        }
        this.openNewForm();
    }

    /* Open a REAL Odoo form view for a model — LAST-RESORT fallback only.
     * D365 screen convention (user directive 2026-10-27): data-entry chips
     * open the module's in-workspace D365 form screen (P03_FORM_CHIPS →
     * P03_DATA_SCREENS model_form). A dialog is used only when the module
     * declares no form screen for the target model. */
    openModelForm(resModel, label) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            name: label || "New Record",
            res_model: resModel,
            views: [[false, "form"]],
            target: "new",
        });
    }

    /* Open the in-workspace D365 form for a model when the active module
     * declares one. Screen-specific overrides win (e.g. the Leads grid
     * creates a lead, the Opportunities grid an opportunity), then the
     * model map. Returns true when it opened. */
    openModuleFormForModel(model, recordId) {
        const mid = this.state.activeModuleId;
        const chips = P03_FORM_CHIPS || {};
        const byScreen = chips[`${mid}:__by_screen__`] || {};
        const byModel = chips[`${mid}:__by_model__`] || {};
        const gl = this.state.gl;
        const screenId = gl && gl.screenId;
        let formScreen = (screenId && byScreen[screenId]) || null;
        // A screen override is honoured only for ITS model: the record id
        // belongs to `model`, and a form bound to another model would load an
        // unrelated record with that id (a Function Register row of a
        // different model than its first screen; 2026-11-10 screens sweep).
        const override = formScreen && P03_DATA_SCREENS[formScreen];
        if (override && model && override.model && override.model !== model) formScreen = null;
        formScreen = formScreen || byModel[model];
        if (formScreen && P03_DATA_SCREENS[formScreen]) {
            const cfg = { ...P03_DATA_SCREENS[formScreen], recordId: recordId || null };
            // the module crumb comes from the active module even when the form
            // is opened from a plain list ("Home › › Proforma Invoice")
            const moduleTitle = (this.state.activeModule && this.state.activeModule.title) || "";
            const sc = this.state.activeScreen || { en: cfg.title || formScreen, t: "f" };
            this.openFormScreen(formScreen, moduleTitle || this.state.activeScreen ? { sc, m: { title: moduleTitle } } : null, cfg);
            return true;
        }
        return false;
    }

    /* Data-entry form chips: A08 modules open their real model form; other
     * modules keep the generic intake flow. Never the wrong-module form. */
    openFormChip(formLabel) {
        const mid = this.state.activeModuleId;
        if (mid === "M19" && /journal entry/i.test(formLabel)) {
            this.openGlJeEditor();
            return;
        }
        if (mid === "M20") {
            if (/invoice request/i.test(formLabel)) {
                this.openScreen("M20-invoice");
                return;
            }
            // Receipt / Credit Note / Refund / Payment Link / VDS now have
            // their own D365 form screens (P03_FORM_CHIPS) — the old
            // list-routing shortcuts are gone (D17: a form chip must never
            // land on a list).
        }
        // D365 form screen wins FIRST: a chip with an in-workspace form
        // routes even when the module declares no FORM_MODELS entry (M01's
        // Estimate/QC chips hit this — the check used to sit inside the
        // `mapped` branch and never ran; audit D-M01-3).
        const chipScreen = (P03_FORM_CHIPS && P03_FORM_CHIPS[`${mid}:${formLabel}`]) || null;
        if (chipScreen && P03_DATA_SCREENS[chipScreen]) {
            const cfg = P03_DATA_SCREENS[chipScreen];
            // a chip for work done on an existing row opens that row's list, not a form
            if (cfg.kind !== "model_form") {
                this.openScreen(chipScreen);
                return;
            }
            this.openFormScreen(
                chipScreen,
                { sc: { en: cfg.title || formLabel, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
                cfg
            );
            return;
        }
        const mapped = P03_FORM_MODELS[`${mid}:${formLabel}`];
        if (mapped) {
            this.openModelForm(mapped, formLabel);
            return;
        }
        if (mid === "M19" && /intercompany/i.test(formLabel)) {
            this.showToast(this.t('Intercompany charges land with the multi-entity phase (FR-FIN-026..031)'));
            return;
        }
        const create = P03_MODULE_CREATE[mid];
        if (create) {
            // Module has a live create surface — use it rather than nothing.
            if (create.screen && P03_DATA_SCREENS[create.screen]) {
                const cfg = P03_DATA_SCREENS[create.screen];
                this.openFormScreen(
                    create.screen,
                    { sc: { en: cfg.title || create.label, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
                    cfg
                );
                return;
            }
            if (this.openModuleFormForModel(create.model)) {
                return;
            }
            this.openModelForm(create.model, create.label);
            return;
        }
        this.openNewForm();
    }

    /* The estate report standard (13 Nov 2026): every built-in report, on
     * every module page, downloads as CSV, Excel or PDF and goes by email,
     * from ONE action bar (template cd_p03_portal.ReportActions). This getter
     * says which report pack is on screen and with which params - the
     * period, filters and pick the user made - so the screen, the download
     * and the email are one query and can never drift apart.
     * table_report screens are packs by construction; the bespoke M19/M20
     * report screens name the pack that reads through the same function. */
    get reportTarget() {
        const gl = this.state.gl;
        if (!gl) return null;
        // the screen's own name: the document carries the pack's full title
        const title = this.glTitle || gl.title || (gl.data && gl.data.title) || "";
        if (gl.kind === "table_report" && gl.reportCfg) {
            const cfg = gl.reportCfg;
            const params = Object.assign({}, cfg.params || {});
            if (cfg.period !== false) {
                params.date_from = gl.stmtFrom;
                params.date_to = gl.stmtTo;
            }
            // pack-declared filters (channel, group-by, ...) ride the same params
            Object.entries(gl.reportFilters || {}).forEach(([k, v]) => {
                if (v && v !== "All") params[k] = v;
            });
            return { module: cfg.module, report: cfg.report, params, title };
        }
        const statements = {
            trial_balance: "trial_balance", pnl: "pnl", balance_sheet: "balance_sheet",
            cash_flow: "cash_flow", consolidated: "consolidated_pnl",
        };
        switch (gl.kind) {
            case "statement":
                if (!statements[gl.report]) return null;
                return {
                    module: "M19", report: statements[gl.report], title,
                    // a balance sheet is "as at" its date: no opening date
                    params: gl.report === "balance_sheet"
                        ? { date_to: gl.stmtTo }
                        : { date_from: gl.stmtFrom, date_to: gl.stmtTo },
                };
            case "dimensions":
                return { module: "M19", report: "journal_dimensions", params: {}, title };
            case "close":
                return { module: "M19", report: "close_checklist", params: gl.selectedCloseId ? { close_id: gl.selectedCloseId } : {}, title };
            case "coa":
                return { module: "M19", report: "coa_register", params: {}, title: "Chart of Accounts Register" };
            case "ar_aging":
                return { module: "M20", report: "ar_aging", params: {}, title };
            case "ar_leakage":
                return { module: "M20", report: "revenue_leakage", params: {}, title };
            case "ar_statements":
                // a statement is one customer's: nothing to send until one is run
                if (!gl.stmtCustomer || !(gl.data && gl.data.statement)) return null;
                return {
                    module: "M20", report: "customer_statement", title,
                    params: { customer_id: gl.stmtCustomer, date_from: gl.arFrom, date_to: gl.arTo },
                };
            default:
                return null;
        }
    }

    /* Report exports: the download hits the SAME pack function the screen
     * renders. CSV is raw data; Excel and PDF are the company documents
     * (letterhead, period, filters, totals, notes). */
    exportReport(format, inline) {
        const target = this.reportTarget;
        if (!target) {
            this.showToast(this.t("Run the report first — there is nothing to export yet."));
            return;
        }
        const params = new URLSearchParams({ module: target.module, report: target.report, format });
        // the document names its module ("M01 · Service Requests & Orders")
        const mod = P03_MODULES[target.module];
        if (mod) params.set("module_label", `${target.module} · ${mod.en}`);
        if (inline) params.set("inline", "1");
        Object.entries(target.params || {}).forEach(([k, v]) => {
            if (v !== null && v !== undefined && v !== "") params.set(k, v);
        });
        window.open(`/p03/model/report/export?${params.toString()}`, "_blank");
    }

    /* Email on the report bar: the dialog captures the report as it is on
     * screen NOW (period, filters, pick) and the server attaches the SAME
     * Excel/PDF document the download buttons give. */
    reportEmailOpen() {
        const gl = this.state.gl;
        const target = this.reportTarget;
        if (!gl || !target) {
            this.showToast(this.t("Run the report first — there is nothing to send yet."));
            return;
        }
        const mod = P03_MODULES[target.module];
        const title = this.t(target.title || target.report);
        gl.mlEmail = {
            open: true, mode: "pack",
            module: target.module, report: target.report,
            params: Object.assign({}, target.params || {}),
            moduleLabel: mod ? `${target.module} · ${mod.en}` : target.module,
            title,
            to: "",
            subject: `1000 FiX — ${title} — ${this._localToday()}`,
            body: "", format: "pdf", sending: false, result: null,
        };
    }

    _localToday() {
        const d = new Date();
        return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    }

    /* The report's PDF is the SERVER's document (report_pdf.py): the official
     * logo and letterhead, document number, period and filters, totals line
     * and page x of y on every page - opened in a tab to view or print. It
     * used to be a page built here and sent to the browser's print dialog,
     * which stamped the browser's own date, title and URL on every sheet and
     * had no logo at all (12 Nov 2026). */
    printReportPdf() {
        this.exportReport("pdf", true);
    }

    /* M32 assistant playground — runs the REAL classifier (/p03/assistant/
     * classify), not a canned demo. */
    assistantSet(text) {
        if (this.state.gl) this.state.gl.assistantText = text;
    }

    async assistantAsk() {
        const gl = this.state.gl;
        if (!gl || gl.assistantBusy) return;
        gl.assistantBusy = true;
        try {
            const res = await this.rpc("/p03/assistant/classify", { text: gl.assistantText || "" });
            gl.assistantResult = res && !res.error ? res : { error: (res && res.error) || "The assistant did not answer." };
        } catch (e) {
            gl.assistantResult = { error: this.t("Connection lost — press ↻ Refresh to reload this screen.") };
        }
        gl.assistantBusy = false;
        this.render(true);
    }

    /* ================================================================
     * M19 GL IN-WORKSPACE SCREENS — the Dynamics-365 pilot. Every screen
     * of the Financial Accounting & GL module renders INSIDE this shell
     * from live /p03/gl/* data; nothing leaves to a stock Odoo view.
     * ================================================================ */

    _glFyWindow() {
        // BD fiscal year July-June. Dates are formatted from LOCAL parts —
        // toISOString() is UTC and shifts both edges back a day east of UTC.
        const now = new Date();
        const y = now.getFullYear();
        const start = now.getMonth() >= 6 ? new Date(y, 6, 1) : new Date(y - 1, 6, 1); // July = month 6
        const end = new Date(start.getFullYear() + 1, 5, 30);
        const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
        return [iso(start), iso(end)];
    }

    openGlScreen(screenId, hit, config) {
        const [fyFrom, fyTo] = this._glFyWindow();
        this.state.gl = {
            screenId,
            hitSc: hit ? hit.sc : null,
            hitM: hit ? hit.m : null,
            modelCfg: config.model ? config : null,
            reportCfg: config.kind === "table_report" ? config : null,
            reportFilters: {},
            cfg: config,
            kind: config.kind,
            report: config.report || null,
            title: hit ? hit.sc.en : "GL",
            moduleTitle: hit ? hit.m.title : "M19 · Financial Accounting & GL",
            data: null,
            loading: true,
            error: null,
            // CoA
            selected: null,
            coaType: "all",
            coaSearch: "",
            // journals
            journalPill: "all",
            drillCode: null,
            jeDetail: null,
            // statement
            stmtFrom: fyFrom,
            stmtTo: fyTo,
            // close console
            selectedCloseId: null,
            evidenceStep: null,
            evidenceText: "",
            // JE editor
            editor: null,
            // ---- M20 AR screens ----
            arState: "all",          // invoice state filter
            arDetail: null,          // invoice record view
            arEditor: null,          // manual invoice editor
            arNoteForm: null,        // credit-note quick create (per invoice)
            receiptForm: null,       // receipt quick create
            allocPick: { receipt_id: null, invoice_id: null, amount: null }, // manual allocation
            creditCustomer: null,    // credit-profile customer (P03 picker standard)
            matchProposals: null,    // auto-match console
            customers: [],           // picker for statements/editor
            stmtCustomer: null,      // statement customer
            arFrom: new Date(new Date().getFullYear(), new Date().getMonth(), 1).toISOString().slice(0, 10),
            arTo: new Date().toISOString().slice(0, 10),
            asOfDate: new Date().toISOString().slice(0, 10),
            snapDetail: null,        // captured snapshot rows
            assistantText: "",
            assistantResult: null,
            assistantBusy: false,
            prompt: null,            // generic reason prompt {title,label,action,id,value}
            mlState: "__all",        // model_list state filter
            mlSelected: null,        // model_list selected row
            // ---- M01 service-order screens ----
            soCfg: config.scope || config.kind === "so_board" || config.kind === "so_intake" ? config : null,
            soScope: config.scope || null,   // all|wip|holds|rework|rwty
            soSearch: "",
            soState: "all",          // state filter pill on so_list
            boardCol: null,          // selected pipeline column (so_board)
            soBusy: null,            // order id with an action in flight
            // ---- M02 field-service screens ----
            fsSuggest: null,         // suggestions for the dispatch modal {order, rows}
            fsSuggestPicked: null,   // employee id picked in the modal
            fsBusy: null,            // field order id with an action in flight
        };
        this.state.viewMode = "gl";
        this.ensureTab(`gl-${screenId}`, this.state.gl.title, hit && hit.sc.t === "f" ? "▤" : "⛁", "gl", { screenId });
        this.loadGlData();
    }

    /* Bilingual GL screen titles — re-resolve on every language switch. */
    get glTitle() {
        const gl = this.state.gl;
        if (!gl) return "";
        return (gl.hitSc && this.tBilingual(gl.hitSc)) || gl.title || "";
    }

    /* Heading icon: the owning module's, not a fixed finance glyph — this
     * view now renders every area's in-workspace screens, not just M19's. */
    get glModuleIcon() {
        const gl = this.state.gl;
        return (gl && gl.hitM && gl.hitM.icon) || "⛁";
    }

    get glModuleTitle() {
        const gl = this.state.gl;
        if (!gl) return "";
        return (gl.hitM && this.tBilingual(gl.hitM)) || gl.moduleTitle || "";
    }

    refreshGlScreen() {
        if (this.state.viewMode === "gl" && this.state.gl) this.loadGlData();
    }

    async loadGlData() {
        const gl = this.state.gl;
        if (!gl) return;
        gl.loading = true;
        gl.error = null;
        try {
            if (gl.kind === "coa") {
                gl.data = await this.rpc("/p03/gl/coa", {});
            } else if (gl.kind === "journals") {
                gl.jeDetail = null;
                gl.data = await this.rpc("/p03/gl/journals", {
                    state: gl.journalPill === "all" ? null : gl.journalPill,
                    account_code: gl.drillCode,
                });
            } else if (gl.kind === "je_editor") {
                const [accounts, templates] = await Promise.all([
                    this.rpc("/p03/gl/accounts", {}),
                    this.rpc("/p03/gl/templates", {}),
                ]);
                gl.data = {
                    accounts: accounts.rows,
                    branches: accounts.branches || [],
                    partners: accounts.partners || [],
                    templates: templates.rows,
                };
                if (!gl.editor) this._glNewEditor();
            } else if (gl.kind === "statement") {
                gl.data = await this.rpc("/p03/gl/statements", {
                    report: gl.report,
                    date_from: gl.stmtFrom,
                    date_to: gl.stmtTo,
                });
                if (!gl.data || gl.data.success === false) {
                    gl.error = (gl.data && gl.data.error) || "Statement unavailable";
                    gl.data = null;
                }
            } else if (gl.kind === "close") {
                gl.data = await this.rpc("/p03/gl/close", {});
                if (!gl.selectedCloseId && gl.data.closes.length) {
                    gl.selectedCloseId = gl.data.closes[0].id;
                }
            } else if (gl.kind === "periods") {
                gl.data = await this.rpc("/p03/gl/periods", {});
            } else if (gl.kind === "dimensions") {
                gl.data = await this.rpc("/p03/gl/dimensions", {});
            } else if (gl.kind === "suspense") {
                gl.data = await this.rpc("/p03/gl/suspense", {});
            } else if (gl.kind === "recon") {
                gl.data = await this.rpc("/p03/gl/recon", {});
            } else if (gl.kind === "audit") {
                gl.data = await this.rpc("/p03/gl/audit", {});
            } else if (gl.kind === "ar_invoices" || gl.kind === "ar_brand") {
                gl.arDetail = null;
                gl.data = await this.rpc("/p03/ar/invoices", {
                    state: gl.arState === "all" ? null : gl.arState,
                });
            } else if (gl.kind === "ar_editor") {
                const [customers, invoices, meta] = await Promise.all([
                    this.rpc("/p03/ar/customers", {}),
                    this.rpc("/p03/ar/invoices", { state: "draft" }),
                    this.rpc("/p03/doc/meta", {}),
                ]);
                gl.customers = customers.rows;
                gl.docMeta = meta;
                gl.data = { drafts: invoices.rows };
                if (!gl.arEditor || !gl.arEditor.header) this._arNewEditor();
            } else if (gl.kind === "ar_events") {
                gl.data = await this.rpc("/p03/ar/events", {});
            } else if (gl.kind === "ar_consolidated") {
                gl.data = await this.rpc("/p03/ar/consolidated", {});
            } else if (gl.kind === "ar_receipts") {
                gl.data = await this.rpc("/p03/ar/receipts", {});
                if (!gl.customers.length) {
                    const res = await this.rpc("/p03/ar/customers", {});
                    gl.customers = res.rows;
                }
            } else if (gl.kind === "ar_links") {
                gl.data = await this.rpc("/p03/ar/payment-links", {});
            } else if (gl.kind === "ar_allocation") {
                const [match, openItems, receipts] = await Promise.all([
                    this.rpc("/p03/ar/match", {}),
                    this.rpc("/p03/ar/open-items", {}),
                    this.rpc("/p03/ar/receipts", { state: "confirmed" }),
                ]);
                gl.matchProposals = match.proposals;
                gl.data = {
                    exceptions: match.exceptions,
                    open_invoices: openItems.rows,
                    unapplied: receipts.rows.filter((r) => r.unapplied > 0.005),
                };
            } else if (gl.kind === "ar_credit") {
                gl.data = await this.rpc("/p03/ar/credit-profiles", {});
                if (!gl.customers.length) {
                    const res = await this.rpc("/p03/ar/customers", {});
                    gl.customers = res.rows;
                }
            } else if (gl.kind === "ar_dunning" || gl.kind === "ar_disputes") {
                gl.data = await this.rpc("/p03/ar/dunning", {});
            } else if (gl.kind === "ar_refunds") {
                gl.data = await this.rpc("/p03/ar/credit-notes", {});
            } else if (gl.kind === "ar_aging") {
                gl.data = await this.rpc("/p03/ar/aging", {});
                gl.snapDetail = null;
            } else if (gl.kind === "ar_leakage") {
                gl.data = await this.rpc("/p03/ar/leakage", {});
            } else if (gl.kind === "ar_statements") {
                const res = await this.rpc("/p03/ar/customers", {});
                gl.customers = res.rows;
                if (!gl.data) gl.data = { statement: null };
            } else if (gl.kind === "table_report") {
                // the SAME params the export and email send (reportTarget):
                // screen, download and attachment stay one query
                const target = this.reportTarget;
                const res = await this.rpc("/p03/model/report", {
                    module: target.module, report: target.report, params: target.params,
                });
                gl.data = res.error ? { error: res.error } : res;
            } else if (gl.kind === "model_list") {
                // one silent retry — a restart in flight must not leave the
                // screen parked on an error banner (audit D8: five of the
                // user's PDFs captured exactly that state)
                const fetchRows = () => this.rpc("/p03/model/records", {
                    model: gl.modelCfg.model,
                    cols: gl.modelCfg.cols,
                    domain: gl.modelCfg.domain || [],
                    state_field: gl.modelCfg.stateField || null,
                    state_filter: gl.mlState || "__all",
                    // Quick Find reaches rows beyond the loaded page
                    search: (gl.mlSearch || "").trim() || null,
                    // bilingual headers: field labels follow the UI language
                    lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
                });
                let res;
                try {
                    res = await fetchRows();
                } catch (e1) {
                    await new Promise((r) => setTimeout(r, 1200));
                    res = await fetchRows();
                }
                gl.data = res.error ? { error: res.error } : res;
            } else if (gl.kind === "so_list") {
                const res = await this.rpc("/p03/orders/list", {
                    limit: 200,
                    scope: gl.soScope === "all" ? null : gl.soScope,
                    search: gl.soSearch || null,
                });
                gl.data = res.error ? { error: res.error } : res;
            } else if (gl.kind === "so_board") {
                const [stats, orders] = await Promise.all([
                    this.rpc("/p03/stats", {}),
                    this.rpc("/p03/orders/list", { limit: 100, scope: "wip" }),
                ]);
                gl.data = { stats, orders: orders.orders || [], scope: orders.scope };
            } else if (gl.kind === "so_intake") {
                const [stats, walkins] = await Promise.all([
                    this.rpc("/p03/stats", {}),
                    this.rpc("/p03/model/records", {
                        model: "fix.walkin.intake",
                        cols: ["customer_id", "device_serial_input", "fault_description", "state", "create_date"],
                        state_field: "state",
                        state_filter: "__all",
                    }),
                ]);
                gl.data = { stats, walkins: walkins.error ? [] : (walkins.rows || []).slice(0, 8) };
            } else if (gl.kind === "fs_board") {
                const [kpis, unassigned, active] = await Promise.all([
                    this.rpc("/p03/field/kpis", {}),
                    this.rpc("/p03/model/records", {
                        model: "fix.field.order",
                        cols: ["name", "order_id", "zone_id", "priority", "scheduled_start", "sla_deadline", "state", "technician_id"],
                        domain: [["state", "in", ["draft", "pending_dispatch", "declined"]]],
                    }),
                    this.rpc("/p03/model/records", {
                        model: "fix.field.order",
                        cols: ["name", "order_id", "zone_id", "priority", "scheduled_start", "sla_deadline", "state", "technician_id"],
                        domain: [["state", "in", ["dispatched", "accepted", "en_route", "arrived", "in_progress"]]],
                    }),
                ]);
                gl.data = {
                    kpis: kpis.M02 || kpis,
                    me: kpis.me_employee_id || false,
                    unassigned: unassigned.rows || [],
                    active: active.rows || [],
                };
            } else if (gl.kind === "bi_role") {
                // M25 role dashboards: one measured payload per role from
                // /p03/bi/role. Money tiles are pre-formatted here so the
                // template never calls Number/String (QWeb has no globals).
                const role = (gl.cfg && gl.cfg.role) || "ceo";
                const res = await this.rpc("/p03/bi/role", { role });
                if (!res || res.error) {
                    gl.data = { error: (res && res.error) || "Dashboard unavailable", groups: [], notes: [] };
                } else {
                    gl.data = {
                        title: res.title || "",
                        as_of: res.as_of || "",
                        notes: res.notes || [],
                        groups: (res.groups || []).map((g) => ({
                            title: g.title,
                            kpis: (g.kpis || []).map((k) => ({
                                l: k.l,
                                v: k.money
                                    ? this.fmtBDT(k.v)
                                    : k.v === null || k.v === undefined ? "—" : String(k.v),
                            })),
                        })),
                    };
                }
            } else if (gl.kind === "bi_exec") {
                // M25 executive C-Suite KPI dashboard: one live payload from
                // /p03/bi/exec (real order/estimate/invoice aggregates). The
                // branch precomputes display-ready rows so the template only
                // loops — no Math or globals in template expressions.
                const res = await this.rpc("/p03/bi/exec", {});
                if (!res || res.error) {
                    gl.data = { error: (res && res.error) || "Dashboard unavailable", kpis: {}, trend: [], channels: [], branches: [] };
                } else {
                    const trend = res.trend || [];
                    let trendMax = 1;
                    for (const pt of trend) { if (pt.orders > trendMax) trendMax = pt.orders; }
                    const channels = res.channels || [];
                    let chanMax = 1;
                    for (const ch of channels) { if (ch.count > chanMax) chanMax = ch.count; }
                    gl.data = {
                        kpis: res.kpis || {},
                        trend: trend.map(pt => ({ label: pt.month, orders: pt.orders, pct: Math.max(4, Math.round((pt.orders * 100) / trendMax)) })),
                        channels: channels.map(ch => ({ label: ch.key, count: ch.count, pct: Math.max(4, Math.round((ch.count * 100) / chanMax)) })),
                        branches: res.branches || [],
                    };
                }
            } else if (gl.kind === "fs_map") {
                gl.data = await this.rpc("/p03/dispatch/map_data", {});
                if (!gl.data || gl.data.error) {
                    gl.data = { branches: [], technicians: [], orders: [] };
                }
            } else if (gl.kind === "fs_crews") {
                // crews: co-dispatched technicians — measured as the field
                // orders whose service order carries >1 work-order technician
                gl.data = await this.rpc("/p03/model/records", {
                    model: "fix.work.order",
                    cols: ["name", "order_id", "technician_id", "state"],
                    domain: [["technician_id", "!=", false]],
                });
            }
        } catch (e) {
            gl.error = "Connection lost — press ↻ Refresh to reload this screen.";
            console.warn("GL screen load failed:", e);
        }
        gl.loading = false;
    }


    /* ---------------- M01 service-order screens (so_*) ----------------
     * The so_list/so_board/so_intake kinds: rows come from /p03/orders/list
     * (real orders with estimate-backed amounts), the board adds /p03/stats.
     * Actions run the SAME whitelisted model methods the Odoo forms use
     * (/p03/model/action, savepointed) or the backend-driven stepper. */

    get soRows() {
        const gl = this.state.gl;
        if (!gl || !gl.data || gl.data.error) return [];
        const orders = gl.data.orders || [];
        if (!gl.soState || gl.soState === "all") return orders;
        return orders.filter((o) => o.state === gl.soState);
    }

    get soStateOptions() {
        const gl = this.state.gl;
        if (!gl || !gl.data || gl.data.error) return [];
        const seen = new Map();
        for (const o of gl.data.orders || []) {
            if (o.state && !seen.has(o.state)) seen.set(o.state, this.stateLabel(o.state));
        }
        return [...seen.entries()].map(([key, label]) => ({ key, label }));
    }

    /* Channel mix as [{key, count}] — Owl expressions cannot carry object
     * literals ({} breaks its expression parser), so this stays in JS.
     * D10 (M01 audit 2026-11-06): the intake table shows the channel LABEL. */
    get soChannelMix() {
        const gl = this.state.gl;
        const mix = (gl && gl.data && gl.data.stats && gl.data.stats.channel_mix) || {};
        return Object.entries(mix).map(([key, count]) => ({
            key: SERVICE_TYPE_LABELS[key] || key, count,
        }));
    }

    get soScopeTitle() {
        const gl = this.state.gl;
        const scope = gl && gl.soScope;
        const titles = {
            all: this.t("All Service Orders"),
            wip: this.t("WIP — orders in active work"),
            holds: this.t("Holds — deferred repairs"),
            rework: this.t("Rework-flagged open orders"),
            rwty: this.t("Delivered & closed — repair warranty"),
        };
        return titles[scope] || this.t("Service Orders");
    }

    soAgeClass(days) {
        if (days === null || days === undefined) return "";
        if (days < 1) return "chip ok";
        if (days < 2) return "chip warn";
        return "chip bad";
    }

    soM2o(value) {
        // many2one search_read values arrive as [id, name]
        return Array.isArray(value) ? (value[1] || "—") : (value || "—");
    }

    /* Date rendering for Owl templates: expressions there expose NO JS
     * globals (String/parseInt are unavailable — measured the hard way), so
     * slicing stays in component code. Falsy (null/""/false) renders —. */
    ymd(value) {
        if (!value) return "—";
        return String(value).slice(0, 10);
    }

    /** The AS-06 forward path (mirrors VALID_TRANSITIONS' happy path; the
     * backend remains the authority — a refused transition comes back as an
     * error toast, never a client-side state change). */
    soNextState(state) {
        const forward = {
            draft: "intake", intake: "diagnostic", diagnostic: "estimate_pending",
            estimate_pending: "estimate_sent", estimate_sent: "awaiting_approval",
            awaiting_approval: "approved", approved: "in_repair", in_repair: "qc_pending",
            qc_pending: "ready", qc_failed: "in_repair", ready: "delivered",
            delivered: "closed",
        };
        return forward[state] || null;
    }

    async soAdvance(order) {
        const next = this.soNextState(order.state);
        if (!next) {
            this.showToast(this.t("This order has no forward transition left."));
            return;
        }
        if (!window.confirm(this.t("Advance order") + " " + order.name + ": " + this.stateLabel(order.state) + " → " + this.stateLabel(next) + "?")) return;
        this.state.gl.soBusy = order.id;
        try {
            const res = await this.rpc("/p03/order/advance_stage", {
                order_id: order.id,
                next_state: next,
            });
            if (res && res.success) {
                this.showToast(order.name + ": " + this.stateLabel(res.state));
                await this.loadGlData();
            } else {
                this.showToast((res && res.error) || this.t("Transition refused by the backend."));
            }
        } finally {
            this.state.gl.soBusy = null;
        }
    }

    async soAction(order, method, labelEn) {
        if (!window.confirm(order.name + " — " + this.t(labelEn) + "?")) return;
        this.state.gl.soBusy = order.id;
        try {
            const res = await this.rpc("/p03/model/action", {
                model: "fix.service.order",
                ids: [order.id],
                method,
            });
            if (res && res.success) {
                this.showToast(order.name + " — " + this.t(labelEn) + " ✓");
                await this.loadGlData();
            } else {
                this.showToast((res && res.error) || this.t("Action refused by the backend."));
            }
        } finally {
            this.state.gl.soBusy = null;
        }
    }

    /* An order list's own data entry (`create: { screen, label }` on the
     * screen): Hold Management listed holds and offered no way to place one. */
    soOpenForm(screenId, recordId) {
        const cfg = P03_DATA_SCREENS[screenId];
        if (!cfg || cfg.kind !== "model_form") return;
        this.openFormScreen(
            screenId,
            { sc: { en: cfg.title || screenId, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
            recordId ? { ...cfg, recordId } : cfg
        );
    }

    soCreate() {
        const create = this.state.gl && this.state.gl.soCfg && this.state.gl.soCfg.create;
        if (create && create.screen) this.soOpenForm(create.screen, null);
    }

    /* A02 audit M01-P2: the order actions of the screen (m01.js SO_ACTIONS)
     * that apply to this row's state. The server remains the authority. */
    soActionsFor(row) {
        const cfg = this.state.gl && this.state.gl.soCfg;
        const list = (cfg && cfg.actions) || [];
        return list.filter((a) => !a.states || a.states.includes(row.state));
    }

    soPickAction(row, ev) {
        const key = ev.target.value;
        ev.target.value = "";
        if (key) this.soRunAction(row, key);
    }

    /** Run one order action: prompt for each server argument (`asks`), add
     * the fixed ones (`kw`), and report the backend's answer. */
    async soRunAction(row, key) {
        const cfg = this.soActionsFor(row).find((a) => a.id === key);
        if (!cfg) return;
        // `form`: the action is captured on a form for this order (a hold was
        // typed as a code into a browser prompt, and its resume date not at all)
        if (cfg.form && P03_DATA_SCREENS[cfg.form]) {
            this.soOpenForm(cfg.form, row.id);
            return;
        }
        // `print`: the order's server document (A02 pass 2, M01-11): job
        // sheet, job card, delivery challan / gate pass or service report
        if (cfg.print) {
            await this.docPrint("fix.service.order", row.id, cfg.print);
            return;
        }
        const kwargs = Object.assign({}, cfg.kw || {});
        const asks = cfg.asks || [];
        for (const ask of asks) {
            const value = window.prompt(row.name + " — " + this.t(ask.label));
            if (value === null) return;
            kwargs[ask.kwarg] = ask.number ? Number(value) : value;
        }
        if (!asks.length && !window.confirm(row.name + " — " + this.t(cfg.l) + "?")) return;
        this.state.gl.soBusy = row.id;
        try {
            const res = await this.rpc("/p03/model/action", {
                model: "fix.service.order",
                ids: [row.id],
                method: cfg.m,
                kwargs,
            });
            const result = (res && res.result) || {};
            if (res && res.success && result.verified !== false) {
                this.showToast(row.name + " — " + this.t(cfg.l) + " ✓");
                await this.loadGlData();
            } else {
                this.showToast((res && res.error) || result.error || this.t("Action refused by the backend."));
            }
        } finally {
            this.state.gl.soBusy = null;
        }
    }

    /* Board pipeline: the 14 AS-06 states folded into board columns with
     * live counts from /p03/stats.by_state. */
    get boardColumns() {
        const gl = this.state.gl;
        if (!gl || !gl.data || gl.data.error || !gl.data.stats) return [];
        const byState = gl.data.stats.by_state || {};
        const cols = [
            { key: "intake", label: this.t("Intake"), states: ["draft", "intake"] },
            { key: "diagnostic", label: this.t("Diagnosis"), states: ["diagnostic"] },
            { key: "estimate", label: this.t("Estimate & Approval"), states: ["estimate_pending", "estimate_sent", "awaiting_approval"] },
            { key: "repair", label: this.t("Repair"), states: ["approved", "in_repair"] },
            { key: "qc", label: this.t("QC"), states: ["qc_pending", "qc_failed"] },
            { key: "ready", label: this.t("Ready"), states: ["ready"] },
            { key: "delivered", label: this.t("Delivered"), states: ["delivered"] },
            { key: "closed", label: this.t("Closed"), states: ["closed"] },
            { key: "cancelled", label: this.t("Cancelled"), states: ["cancelled"] },
        ];
        for (const col of cols) {
            col.count = col.states.reduce((sum, s) => sum + (byState[s] || 0), 0);
            col.orders = (gl.data.orders || []).filter((o) => col.states.includes(o.state)).slice(0, 6);
        }
        return cols;
    }

    get boardRowsForColumn() {
        const gl = this.state.gl;
        if (!gl || !gl.boardCol) return [];
        const col = this.boardColumns.find((c) => c.key === gl.boardCol);
        if (!gl.data || gl.data.error) return [];
        const states = col ? col.states : null;
        const orders = gl.data.orders || [];
        return states ? orders.filter((o) => states.includes(o.state)) : orders;
    }

    get soBoardSelectedLabel() {
        const gl = this.state.gl;
        if (!gl || !gl.boardCol) return "";
        const col = this.boardColumns.find((c) => c.key === gl.boardCol);
        return col ? col.label : "";
    }

    /* ---------------- M02 field-service screens (fs_*) ---------------- */

    get fsKpis() {
        const gl = this.state.gl;
        return (gl && gl.data && gl.data.kpis) || {};
    }

    get fsUnassigned() {
        const gl = this.state.gl;
        return (gl && gl.data && gl.data.unassigned) || [];
    }

    get fsActive() {
        const gl = this.state.gl;
        return (gl && gl.data && gl.data.active) || [];
    }

    get fsCrewPairs() {
        const gl = this.state.gl;
        const rows = (gl && gl.data && gl.data.rows) || [];
        const byOrder = {};
        for (const wo of rows) {
            const key = wo.order_id && wo.order_id.id;
            if (!key) continue;
            byOrder[key] = byOrder[key] || { order: wo.order_id.name || key, techs: new Map() };
            if (wo.technician_id && wo.technician_id.name) {
                byOrder[key].techs.set(wo.technician_id.id, wo.technician_id.name);
            }
        }
        return Object.values(byOrder)
            .filter((c) => c.techs.size > 1)
            .map((c) => ({ order: c.order, techs: [...c.techs.values()].join(" + ") }));
    }

    /** Dispatch modal: pull the ranked suggestions for one field order. */
    async fsOpenSuggest(row) {
        const gl = this.state.gl;
        gl.fsSuggest = { order: row, rows: null };
        gl.fsSuggestPicked = null;
        try {
            const res = await this.rpc("/p03/field/suggest", { field_order_id: row.id });
            if (gl.fsSuggest && gl.fsSuggest.order.id === row.id) {
                gl.fsSuggest.rows = (res && res.suggestions) || [];
            }
        } catch (e) {
            gl.fsSuggest.rows = [];
        }
    }

    fsCloseSuggest() {
        this.state.gl.fsSuggest = null;
        this.state.gl.fsSuggestPicked = null;
    }

    /** Dispatch with the picked (or top-ranked) technician. */
    async fsConfirmDispatch() {
        const gl = this.state.gl;
        if (!gl.fsSuggest || !gl.fsSuggest.rows) return;
        const pickId = gl.fsSuggestPicked || (gl.fsSuggest.rows[0] && gl.fsSuggest.rows[0].employee_id);
        if (!pickId) {
            this.showToast(this.t("No technician available to dispatch."));
            return;
        }
        const order = gl.fsSuggest.order;
        // M02 capture audit (2026-11-18): every dispatch is a Dispatch
        // Decision, which keeps what the engine ranked first. Sending anyone
        // ranked lower needs the override reason (BRU-FSM-04); the server
        // refuses it without one, so ask here rather than fail on save.
        const values = { field_order_id: order.id, technician_id: pickId };
        const top = gl.fsSuggest.rows[0];
        const picked = gl.fsSuggest.rows.find((r) => r.employee_id === pickId);
        if (top && picked && picked.score < top.score) {
            const answer = window.prompt(
                order.name + " — " + this.t("Override reason (customer_preference, workload_balance, skill_detail, proximity_traffic, parts_on_van, continuity or other), then notes")
            );
            if (answer === null) return;
            const text = answer.trim();
            const cut = text.indexOf(" ");
            values.override_reason = cut < 0 ? text : text.slice(0, cut);
            values.override_notes = cut < 0 ? "" : text.slice(cut + 1).trim();
        }
        gl.fsBusy = order.id;
        try {
            const res = await this.rpc("/p03/model/write", {
                model: "fix.dispatch.decision",
                record_id: false,
                values,
            });
            if (res && res.id) {
                this.showToast(order.name + " → " + (picked ? picked.name : this.t("technician")) + " ✓");
                this.fsCloseSuggest();
                await this.loadGlData();
            } else {
                this.showToast((res && res.error) || this.t("Dispatch refused by the backend."));
            }
        } finally {
            gl.fsBusy = null;
        }
    }

    /** Field-order lifecycle button (accept / travel / arrive / work / complete). */
    async fsAction(row, method, labelEn) {
        // an arrival is tested against the order's geofence: it needs the
        // position (without one a fenced order's arrival is always refused)
        const kwargs = {};
        if (method === "action_arrive") {
            const position = window.prompt(row.name + " — " + this.t("Your position: latitude, longitude (e.g. 23.8103, 90.4125)"));
            if (position === null) return;
            kwargs.position = position;
        } else if (!window.confirm(row.name + " — " + this.t(labelEn) + "?")) {
            return;
        }
        this.state.gl.fsBusy = row.id;
        try {
            const res = await this.rpc("/p03/model/action", {
                model: "fix.field.order",
                ids: [row.id],
                method,
                kwargs,
            });
            if (res && res.success) {
                this.showToast(row.name + " — " + this.t(labelEn) + " ✓");
                await this.loadGlData();
            } else {
                this.showToast((res && res.error) || this.t("Action refused by the backend."));
            }
        } finally {
            this.state.gl.fsBusy = null;
        }
    }

    fsNextAction(row) {
        // the forward path of the field-order state machine (authority: the
        // backend VALID transitions; this only picks the next button)
        // Accept / travel / arrive / work / complete are the ASSIGNED
        // technician's steps (_fix_require_assigned_technician): for anyone
        // else every press was refused, so the button is theirs alone.
        const me = this.state.gl && this.state.gl.data && this.state.gl.data.me;
        const tech = row.technician_id && typeof row.technician_id === "object" ? row.technician_id.id : row.technician_id;
        if (!me || tech !== me) return null;
        const forward = {
            draft: ["action_request_dispatch", "Submit for Dispatch"],
            // pending / declined orders are dispatched from the board's
            // suggestion modal, which records the Dispatch Decision
            dispatched: ["action_accept", "Accept"],
            accepted: ["action_start_travel", "Start Travel"],
            en_route: ["action_arrive", "Mark Arrival"],
            arrived: ["action_start_work", "Start Work"],
            in_progress: ["action_complete", "Complete"],
        };
        return forward[row.state] || null;
    }

    /* ---------------- generic model_list screens ---------------- */

    get mlRows() {
        const gl = this.state.gl;
        if (!gl || !gl.data || gl.data.error) return [];
        let rows = gl.data.rows || [];

        // 1. D365 Quick-Find Search Filter across all visible columns
        if (gl.mlSearch && gl.mlSearch.trim()) {
            const q = gl.mlSearch.toLowerCase().trim();
            rows = rows.filter((r) => {
                const cols = gl.modelCfg.cols || Object.keys(r);
                return cols.some((col) => {
                    const val = r[col];
                    if (val == null) return false;
                    if (typeof val === "object") {
                        const s = val.label || val.name || "";
                        return String(s).toLowerCase().includes(q);
                    }
                    return String(val).toLowerCase().includes(q);
                });
            });
        }

        // 2. D365 Column Header Sorting
        if (gl.mlSortCol) {
            const col = gl.mlSortCol;
            const asc = gl.mlSortAsc !== false ? 1 : -1;
            rows = [...rows].sort((a, b) => {
                let va = a[col], vb = b[col];
                if (va && typeof va === "object") va = va.label || va.name || "";
                if (vb && typeof vb === "object") vb = vb.label || vb.name || "";
                if (va == null && vb == null) return 0;
                if (va == null) return 1;
                if (vb == null) return -1;
                if (typeof va === "number" && typeof vb === "number") return (va - vb) * asc;
                return String(va).localeCompare(String(vb)) * asc;
            });
        }

        return rows;
    }

    mlToggleSort(col) {
        const gl = this.state.gl;
        if (gl.mlSortCol === col) {
            gl.mlSortAsc = !gl.mlSortAsc;
        } else {
            gl.mlSortCol = col;
            gl.mlSortAsc = true;
        }
    }

    mlOnSearchInput(ev) {
        const gl = this.state.gl;
        gl.mlSearch = ev.target.value;
        // what is loaded filters at once; the server then finds what is not loaded
        clearTimeout(this._mlSearchTimer);
        this._mlSearchTimer = setTimeout(() => {
            if (this.state.gl === gl && gl.kind === "model_list") this.loadGlData();
        }, 400);
    }

    mlClearSearch() {
        clearTimeout(this._mlSearchTimer);
        this.state.gl.mlSearch = "";
        this.loadGlData();
    }

    /* The next page of a list longer than one load. */
    get mlHasMore() {
        const data = this.state.gl && this.state.gl.data;
        return !!(data && data.rows && data.total > data.rows.length);
    }

    async mlLoadMore() {
        const gl = this.state.gl;
        if (!gl || !gl.data || gl.mlLoadingMore) return;
        gl.mlLoadingMore = true;
        try {
            const res = await this.rpc("/p03/model/records", {
                model: gl.modelCfg.model,
                cols: gl.modelCfg.cols,
                domain: gl.modelCfg.domain || [],
                state_field: gl.modelCfg.stateField || null,
                state_filter: gl.mlState || "__all",
                search: (gl.mlSearch || "").trim() || null,
                offset: gl.data.rows.length,
                lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
            });
            if (res.error) {
                this.showToast(res.error);
            } else {
                gl.data.rows = [...gl.data.rows, ...res.rows];
                gl.data.total = res.total;
            }
        } finally {
            gl.mlLoadingMore = false;
            this.render(true);
        }
    }

    /* The list's own scope, as the grid read it: a scoped view's domain,
     * the status pill and the Quick Find text. An export or email carries
     * exactly the rows the screen shows - it used to carry the whole model
     * (the Unassigned Queue exported every field order). */
    get mlScope() {
        const gl = this.state.gl;
        if (!gl || !gl.modelCfg) return null;
        return {
            domain: gl.modelCfg.domain || [],
            state_field: gl.modelCfg.stateField || null,
            state_filter: gl.mlState && gl.mlState !== "__all" ? gl.mlState : null,
            search: (gl.mlSearch || "").trim() || null,
        };
    }

    /* Branded server-side export (user directive 2026-11-07): the workbook /
     * PDF is rendered by the server from EXACTLY the rows this screen serves,
     * with the official 1000 FiX letterhead (logo + address + ISO badge). */
    mlExportServer(fmt) {
        const gl = this.state.gl;
        if (!gl || !gl.modelCfg || !gl.modelCfg.model) return;
        const scope = this.mlScope;
        const q = new URLSearchParams({
            model: gl.modelCfg.model,
            format: fmt,
            cols: (gl.modelCfg.cols || []).join(","),
            lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
            domain: JSON.stringify(scope.domain),
        });
        if (scope.state_field) q.set("state_field", scope.state_field);
        if (scope.state_filter) q.set("state_filter", scope.state_filter);
        if (scope.search) q.set("search", scope.search);
        // the PDF is titled as the screen is, under its module
        const mid = this.state.activeModuleId;
        const mod = mid && P03_MODULES[mid];
        if (gl.title) q.set("title", gl.title);
        if (mod) { q.set("module", mid); q.set("module_label", `${mid} · ${mod.en}`); }
        window.open(`/p03/model/list/export?${q.toString()}`, "_blank");
    }

    mlEmailOpen() {
        const gl = this.state.gl;
        if (!gl) return;
        // a report screen (register, statement, pack) sends its report
        if (gl.kind !== "model_list" && this.reportTarget) {
            this.reportEmailOpen();
            return;
        }
        if (!gl.modelCfg || !gl.modelCfg.model) return;
        const mid = this.state.activeModuleId;
        const mod = mid && P03_MODULES[mid];
        const title = gl.title || (gl.modelCfg.model || "").split(".").pop().replace(/_/g, " ");
        gl.mlEmail = {
            open: true, mode: "list",
            title,
            module: mod ? mid : null,
            moduleLabel: mod ? `${mid} · ${mod.en}` : null,
            to: "",
            subject: `1000 FiX — ${title} — ${this._localToday()}`,
            body: "", format: "xlsx", sending: false, result: null,
        };
    }

    mlEmailClose() {
        if (this.state.gl) this.state.gl.mlEmail = null;
    }

    async mlEmailSend() {
        const gl = this.state.gl;
        const dlg = gl && gl.mlEmail;
        if (!dlg || dlg.sending) return;
        dlg.sending = true;
        dlg.result = null;
        const base = {
            to: dlg.to,
            subject: dlg.subject,
            body: dlg.body,
            format: dlg.format,
            lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
        };
        const pack = dlg.mode === "pack";
        const payload = pack
            ? Object.assign(base, {
                module: dlg.module, report: dlg.report,
                params: dlg.params || {}, module_label: dlg.moduleLabel,
            })
            : Object.assign(base, this.mlScope, {
                model: gl.modelCfg.model,
                cols: (gl.modelCfg.cols || []).join(","),
                title: dlg.title,
                module: dlg.module,
                module_label: dlg.moduleLabel,
            });
        try {
            const res = await this.rpc(pack ? "/p03/model/report/email" : "/p03/model/list/email", payload);
            dlg.result = res;
            if (res && res.ok) this.showToast(this.t(`Emailed ${res.attachment} to ${res.recipients.length} recipient(s)`));
        } catch (e) {
            dlg.result = { error: (e && e.message) || "Send failed" };
        } finally {
            dlg.sending = false;
        }
    }

    mlExportCsv() {
        const gl = this.state.gl;
        if (!gl || !gl.data || !gl.modelCfg) return;
        const cols = this.mlCols;
        const labels = gl.data.labels || {};
        const rows = this.mlRows;
        
        const headerRow = cols.map(c => `"${(labels[c] || c).replace(/"/g, '""')}"`).join(",");
        const dataRows = rows.map(r => {
            return cols.map(c => {
                const cellText = this.mlCell(r, c);
                return `"${String(cellText).replace(/"/g, '""')}"`;
            }).join(",");
        });
        
        const csvContent = "\uFEFF" + [headerRow, ...dataRows].join("\r\n");
        const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        const filename = `${gl.modelCfg.model || "records"}_export_${new Date().toISOString().slice(0, 10)}.csv`;
        link.setAttribute("href", url);
        link.setAttribute("download", filename);
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        URL.revokeObjectURL(url);
        this.showToast(this.t(`Exported ${rows.length} records to CSV`));
    }

    get mlStates() {
        const gl = this.state.gl;
        if (!gl || !gl.modelCfg || !gl.modelCfg.stateField) return [];
        const seen = new Map();
        for (const r of this.mlRows) {
            const v = r[gl.modelCfg.stateField];
            // selection → its label; boolean → Yes/No (a raw "false" pill
            // leaked into the Identity filter strip — audit D4b)
            if (v && v.key != null && !seen.has(v.key)) seen.set(v.key, v.label);
            else if (typeof v === "boolean" && !seen.has(String(v))) {
                seen.set(String(v), v ? this.t("Yes") : this.t("No"));
            }
        }
        return [...seen.entries()].map(([key, label]) => ({ key, label }));
    }

    mlSetState(key) {
        this.state.gl.mlState = key;
        this.loadGlData();
    }

    mlCell(row, field) {
        const v = row[field];
        if (v == null || v === "") return "—";
        if (typeof v === "object") {
            if (v.label != null) return v.label;          // selection
            if (v.name != null) return v.name;            // many2one
            return String(v);
        }
        // booleans show their verdict — a bare False must never leak the
        // literal "false" into a cell (audit D4, from the user's PDF)
        if (typeof v === "boolean") return v ? "✓" : "✗";
        // format by the field's own type: money always carries ৳ (even below
        // 1,000), integer counts never do; the magnitude heuristic remains
        // only for payloads that predate the `kinds` metadata.
        const kind = this.state.gl && this.state.gl.data && this.state.gl.data.kinds
            ? this.state.gl.data.kinds[field] : null;
        if (kind === "monetary") return fmtBDT(v);
        // a year is a label, not a quantity: 2026, never "2,026"
        if (kind === "integer" && /(^|_)year$/.test(field)) return String(v);
        if (kind === "integer") return fmtNum(v);
        if (typeof v === "number" && Math.abs(v) >= 1000) return fmtNum(v);
        return String(v);
    }

    mlIsState(row, field) {
        const v = row[field];
        return !!(v && typeof v === "object" && v.key != null);
    }

    mlSelect(row) {
        const gl = this.state.gl;
        if (!row) return;
        // The row's actions (mlAction) read gl.mlSelected — keep it pointing
        // at this row so the same workflow methods serve the record pane.
        gl.mlSelected = row;
        const label = row.name || row.reference || row.reference_no || `#${row.id}`;
        this.openRecordTab({
            kind: "model_record",
            id: row.id,
            icon: (this.state.activeModule && this.state.activeModule.icon) || "▤",
            title: String(label),
            subtitle: (gl && gl.modelCfg && gl.modelCfg.model) || "",
            screenId: gl ? gl.screenId : null,
            moduleId: this.state.activeModuleId,
            row,
        });
    }

    /* The record's D365 in-workspace form when the module declares one,
     * else the model's Odoo form in a dialog (last resort). The list
     * reloads on close. */
    mlOpenForm(resId) {
        const gl = this.state.gl;
        if (this.openModuleFormForModel(gl.modelCfg.model, resId || null)) return;
        // No declared D365 form for this model: keep the record IN the
        // workspace as a record tab (never an Odoo dialog — the estate rule
        // is that every record surface renders inside the shell).
        const row = resId ? ((gl.data && gl.data.rows) || []).find((r) => r.id === resId) : null;
        if (resId) {
            this.openRecordTab({
                kind: "model_record",
                id: resId,
                icon: (this.state.activeModule && this.state.activeModule.icon) || "▤",
                title: String((row && (row.name || row.reference || row.reference_no)) || `#${resId}`),
                subtitle: (gl.modelCfg && gl.modelCfg.model) || "",
                screenId: gl.screenId,
                moduleId: this.state.activeModuleId,
                row,
            });
            return;
        }
        this.showToast(this.t("This model has no in-workspace form yet — the record opens read-only in its tab."));
    }

    mlRefresh() {
        this.loadGlData();
    }

    mlNew() {
        this.mlOpenForm(false);
    }

    /* `newForm` on a list whose records nobody types in directly: its "+"
     * opens the form that CREATES them through their workflow - M29 Users are
     * provisioned by a joiner event, so the Users list offers "Provision a New
     * Login" and never a blank login (capture audit 2026-11-14). */
    get mlNewViaLabel() {
        const gl = this.state.gl;
        const id = gl && gl.modelCfg && gl.modelCfg.newForm;
        const cfg = id && P03_DATA_SCREENS[id];
        if (!cfg) return "";
        return this.t(cfg.newLabel || `New ${cfg.title || id}`);
    }

    mlNewVia() {
        const gl = this.state.gl;
        const id = gl && gl.modelCfg && gl.modelCfg.newForm;
        const cfg = id && P03_DATA_SCREENS[id];
        if (!cfg || cfg.kind !== "model_form") return;
        const moduleTitle = (this.state.activeModule && this.state.activeModule.title) || "";
        const sc = { en: cfg.title || id, t: "f" };
        this.openFormScreen(id, { sc, m: { title: moduleTitle } }, { ...cfg, recordId: null });
    }

    /* ================================================================
     * D365 IN-WORKSPACE FORM SCREENS (user directive 2026-10-27).
     *
     * Schema-driven record forms rendered INSIDE the workspace shell in the
     * Dynamics-365 layout — command bar, record header with a status pill,
     * section cards, labelled field grid. NEVER an Odoo dialog: the user
     * must not see Odoo chrome, Odoo field styling or chatter tables.
     * Schema comes from the module fragment (FORM_SCREENS); field metadata
     * and choices from /p03/model/form; saving posts /p03/model/write
     * (savepoint + the caller's own ACL).
     * ================================================================ */
    get formTabs() {
        const gl = this.state.gl;
        if (gl && gl.form && gl.form.picking) return [];
        return (gl && gl.formCfg && gl.formCfg.tabs) || [];
    }

    get formActiveTab() {
        const gl = this.state.gl;
        if (!gl || !gl.form) return "";
        if (gl.form.activeTab) return gl.form.activeTab;
        const tabs = this.formTabs;
        return (tabs.length && tabs[0].id) || "";
    }

    formSetTab(tabId) {
        const gl = this.state.gl;
        if (!gl || !gl.form) return;
        gl.form.activeTab = tabId;
        this.render(true);
    }

    get formSections() {
        const gl = this.state.gl;
        if (gl && gl.form && gl.form.picking) return [];
        const all = (gl && gl.formCfg && gl.formCfg.sections) || [];
        const tabs = this.formTabs;
        if (!tabs || !tabs.length) {
            return all;
        }
        const active = this.formActiveTab;
        return all.filter((s) => !s.tab || s.tab === active);
    }

    get formStatusText() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !gl.formCfg) return "";
        const status = gl.formCfg.status;
        if (!status) return "";
        const typed = gl.form.values ? gl.form.values[status.field] : undefined;
        // a workflow state is rarely an input on the form: it is served apart
        const raw = typed !== undefined ? typed : gl.form.statusValue;
        if (raw === undefined || raw === null) return "";
        if (status.labels) {
            const key = raw === true ? "true" : raw === false ? "false" : String(raw ?? "");
            if (status.labels[key] !== undefined) return this.t(status.labels[key]);
        }
        return raw === true ? this.t("Yes") : raw === false ? this.t("No") : String(raw ?? "");
    }

    formFieldValue(name) {
        const gl = this.state.gl;
        const v = gl && gl.form ? gl.form.values[name] : undefined;
        return v === undefined || v === null ? "" : v;
    }

    /* name -> field metadata (from /p03/model/form) for the template. */
    get formFieldsMeta() {
        const gl = this.state.gl;
        const map = {};
        ((gl && gl.data && gl.data.fields) || []).forEach((f) => {
            // an evidence field (many2one to a file) is an upload: the server
            // types it "attachment" and sends no list of files (M03 audit)
            map[f.name] = f.type === "attachment" ? { ...f, type: "file", attachment: true } : f;
        });
        // a `saveAction` carries its fields to a workflow method: they are
        // inputs on this form even where the generic write must refuse them
        const act = gl && gl.formCfg && gl.formCfg.saveAction;
        if (act) {
            for (const name of Object.values(act.kwargs || {})) {
                if (map[name]) map[name] = { ...map[name], readonly: false };
            }
        }
        return map;
    }

    /* The raw key/id for <select> binding (never an object). */
    formSelectValue(name) {
        const raw = this.formFieldValue(name);
        if (raw && typeof raw === "object") return raw.id;
        return raw;
    }

    /* Display text for read-only D365 fields. */
    formDisplay(name) {
        const meta = this.formFieldsMeta[name];
        const raw = this.formFieldValue(name);
        if (name === "name" && !raw) return "[Auto-Generated on Save]";
        if (name === "state" && !raw) return "Draft (New)";
        if (!meta) return raw === "" || raw === null || raw === undefined ? "—" : String(raw);
        if (meta.type === "many2one") return raw && raw.label ? raw.label : "—";
        if (meta.type === "many2many") {
            const labels = (Array.isArray(raw) ? raw : []).map((v) => {
                if (v && typeof v === "object") return v.label;
                const hit = (meta.choices || []).find((c) => c.id === v);
                return hit ? hit.label : String(v);
            });
            return labels.length ? labels.join(", ") : "—";
        }
        if (meta.type === "selection") {
            const hit = (meta.choices || []).find((c) => c.key === raw);
            return hit ? this.t(hit.label) : raw === "" || raw === null || raw === undefined ? "—" : String(raw);
        }
        if (meta.type === "boolean") return raw ? this.t("Yes") : this.t("No");
        if (meta.type === "monetary") return raw === "" || raw === null || raw === undefined ? "—" : String(raw);
        return raw === "" || raw === null || raw === undefined ? "—" : String(raw);
    }

    /* Helper for rendering binary / base64 image data */
    formImageSrc(name) {
        const v = this.formFieldValue(name);
        if (!v) return "";
        if (typeof v === "string" && (v.startsWith("data:") || v.startsWith("http"))) return v;
        if (typeof v === "string" && v.startsWith("PD94bWw")) return `data:image/svg+xml;base64,${v}`;
        return `data:image/png;base64,${v}`;
    }

    /* Handler for binary photo / file upload in D365 forms */
    formHandleImageUpload(name, ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (e) => {
            const dataUrl = e.target.result;
            const base64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
            this.formSet(name, base64);
            this.render(true);
        };
        reader.readAsDataURL(file);
    }

    /* Helper for physical document download URL (data: URI) */
    formFileDownloadHref(name) {
        const v = this.formFieldValue(name);
        if (!v) return "#";
        // an evidence attachment: its stored file, or the one just picked
        if (typeof v === "object") return v.url || (v.upload ? `data:application/octet-stream;base64,${v.upload}` : "#");
        if (typeof v === "string" && (v.startsWith("data:") || v.startsWith("http"))) return v;
        if (typeof v === "string" && v.startsWith("JVBERi")) return `data:application/pdf;base64,${v}`;
        if (typeof v === "string" && v.startsWith("iVBORw0KGgo")) return `data:image/png;base64,${v}`;
        if (typeof v === "string" && v.startsWith("/9j/")) return `data:image/jpeg;base64,${v}`;
        return `data:application/octet-stream;base64,${v}`;
    }

    /* Helper for displaying physical document filename */
    formFileName(name) {
        const directFn = this.formFieldValue(name + "_filename") ||
                         this.formFieldValue(name.replace(/_file$/, "") + "_filename") ||
                         this.formFieldValue(name.replace(/_file$/, "") + "_name") ||
                         this.formFieldValue("file_name");
        if (directFn) return directFn;
        const v = this.formFieldValue(name);
        if (!v) return "";
        if (typeof v === "object") return v.filename || v.label || "";
        if (typeof v === "string" && v.startsWith("JVBERi")) return `${name}.pdf`;
        if (typeof v === "string" && v.startsWith("iVBORw0KGgo")) return `${name}.png`;
        if (typeof v === "string" && v.startsWith("/9j/")) return `${name}.jpg`;
        return `${name}.bin`;
    }

    /* Handler for physical document upload (PDF, PNG, JPG, DOCX) */
    formHandleFileUpload(name, ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (e) => {
            const dataUrl = e.target.result;
            const base64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
            if ((this.formFieldsMeta[name] || {}).attachment) {
                // saved as the caller's attachment, linked to this record
                this.formSet(name, { upload: base64, filename: file.name });
                this.render(true);
                return;
            }
            this.formSet(name, base64);
            const fnCandidates = [
                name + "_filename",
                name.replace(/_file$/, "") + "_filename",
                name.replace(/_file$/, "") + "_name",
                "file_name"
            ];
            for (const fnField of fnCandidates) {
                if (this.formFieldsMeta[fnField]) {
                    this.formSet(fnField, file.name);
                    break;
                }
            }
            if (this.formFieldsMeta["file_size"]) {
                this.formSet("file_size", file.size);
            }
            if (this.formFieldsMeta["file_mimetype"]) {
                this.formSet("file_mimetype", file.type || "application/octet-stream");
            }
            this.render(true);
        };
        reader.readAsDataURL(file);
    }

    /* Handler for clearing uploaded document and its metadata */
    formClearFile(name) {
        this.formSet(name, false);
        const fnCandidates = [
            name + "_filename",
            name.replace(/_file$/, "") + "_filename",
            name.replace(/_file$/, "") + "_name",
            "file_name"
        ];
        for (const fnField of fnCandidates) {
            if (this.formFieldsMeta[fnField]) {
                this.formSet(fnField, "");
                break;
            }
        }
        if (this.formFieldsMeta["file_size"]) {
            this.formSet("file_size", 0);
        }
        if (this.formFieldsMeta["file_mimetype"]) {
            this.formSet("file_mimetype", "");
        }
        this.render(true);
    }

    openFormScreen(screenId, hit, cfg) {
        const recordId = cfg.recordId || null;
        // `create: false` - a form of a record nobody types in from scratch
        // (a hold on an existing order, an SLA clock the engine started). With
        // no record it used to open blank with a Save button that could only
        // fail; the record is picked from its list instead.
        if (!recordId && cfg.create === false && !cfg.pickRecord) {
            const back = cfg.back && P03_DATA_SCREENS[cfg.back];
            if (back && back.kind !== "model_form") this.openScreen(cfg.back);
            this.showToast(this.t(cfg.pick || "This form shows an existing record: open one from this list."));
            return;
        }
        const activeTab = (cfg.tabs && cfg.tabs.length && cfg.tabs[0].id) || "";
        this.state.gl = {
            screenId,
            hitSc: hit ? hit.sc : null,
            hitM: hit ? hit.m : null,
            kind: "model_form",
            formCfg: cfg,
            title: (hit && hit.sc && hit.sc.en) || cfg.title || "Record",
            moduleTitle: hit ? hit.m.title : "",
            data: null,
            loading: true,
            error: null,
            mlSelected: null,
            mlState: "__all",
            form: { recordId, values: {}, busy: false, error: null,
                    activeTab, lineMeta: [], lineValues: [], lineRemoved: [],
                    // `grids`: several declared one2many grids on one form
                    grids: {},
                    // `pickRecord`: the form acts on an existing record (a hold
                    // is placed on an order), so with none it first asks which
                    picking: !recordId && !!cfg.pickRecord,
                    pick: { term: "", rows: [], labels: {}, total: 0, loading: false, error: null } },
        };
        this.state.viewMode = "gl";
        // Record tabs, not screen tabs: editing record B must never overwrite
        // record A's tab. A NEW record keeps the screen-scoped tab (one draft
        // tab per form), an EXISTING record gets its own closable tab.
        const tabId = recordId ? `form-${screenId}-${recordId}` : `gl-${screenId}`;
        const payload = recordId ? { screenId, recordId } : { screenId };
        this._formCache = this._formCache || {};
        this._formCache[tabId] = { screenId, hit, cfg };
        this.ensureTab(
            tabId,
            `${this.state.gl.title}${recordId ? ` #${recordId}` : ""}`,
            hit && hit.sc.t === "f" ? "▤" : "⛁",
            "gl",
            payload
        );
        this.loadFormData();
    }

    async loadFormData() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        gl.loading = true;
        gl.form.error = null;
        gl.form.unavailable = false;
        if (gl.form.picking) {
            await this.formPickLoad();
            return;
        }
        try {
            const formFields = gl.formCfg.sections.flatMap((s) => s.fields);
            // the status badge reads its field from the loaded values, so it must
            // be requested even when no section shows it (A12 finish E22)
            const statusField = gl.formCfg.status && gl.formCfg.status.field;
            if (statusField && !formFields.some((f) => f.name === statusField)) {
                formFields.push({ name: statusField, readonly: true });
            }
            const res = await this.rpc("/p03/model/form", {
                model: gl.formCfg.model,
                fields: formFields,
                record_id: gl.form.recordId || false,
                // bilingual labels: field/selection text follows the UI language
                lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
                lines: gl.formCfg.lines || false,
                grids: (gl.formCfg.grids || []).map((g) => ({ field: g.field, fields: g.fields })),
                status_field: (gl.formCfg.status && gl.formCfg.status.field) || false,
            });
            gl.data = res;
            gl.form.statusValue = res.status_value;
            gl.form.lineMeta = (res.lines && res.lines.fields) || [];
            gl.form.lineValues = ((res.lines && res.lines.rows) || []).map((r) => ({ ...r }));
            gl.form.lineRemoved = [];
            gl.form.grids = {};
            for (const g of gl.formCfg.grids || []) {
                const payload = (res.grids && res.grids[g.field]) || {};
                gl.form.grids[g.field] = {
                    meta: payload.fields || [],
                    rows: (payload.rows || []).map((r) => ({ ...r })),
                    removed: [],
                };
            }
            if (res.error) {
                // the form could not be LOADED at all (model not served by
                // the workspace registry, or ACL-denied). Distinct from a
                // failed save, which must keep the command bar.
                gl.form.error = res.error;
                gl.form.unavailable = true;
            } else if (res.record) {
                gl.form.values = { ...res.record };
                // the documents attached to this record (M06 audit 2026-11-13)
                this.formAttachmentsLoad();
            } else {
                // the model's own tick-box defaults, so the form shows what is saved
                gl.form.values = { ...(res.defaults || {}) };
                for (const section of gl.formCfg.sections) {
                    for (const field of section.fields) {
                        if (field.value !== undefined) gl.form.values[field.name] = field.value;
                    }
                }
                // the filter of the page the record is created from
                Object.assign(gl.form.values, gl.formCfg.presets || {});
                // a brand-new record with a required child grid starts with
                // one blank target so the form is usable without hunting
                // (fixedRows: the server fills the rows, nothing is keyed in)
                if (gl.formCfg.lines && !gl.formCfg.lines.fixedRows && !gl.form.lineValues.length) this.formAddLine();
            }
        } catch (e) {
            gl.data = null;
            gl.form.error = this.t("Could not load the form — try again");
            gl.form.unavailable = true;
        }
        gl.loading = false;
        this.render(true);
    }

    /* A many2one whose list exceeds the server's choice limit searches on the
     * server as the user types. `line` marks a field of the child grid. */
    formChoiceSearch(meta, query, line) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        clearTimeout(this._choiceTimer);
        this._choiceTimer = setTimeout(async () => {
            const params = { field: meta.name, q: query, domain: meta.choice_domain || [] };
            if (line) {
                params.model = (gl.data.lines && gl.data.lines.model) || false;
                params.parent_model = gl.formCfg.model;
                params.parent_field = gl.formCfg.lines.field;
            } else {
                params.model = gl.formCfg.model;
            }
            const res = await this.rpc("/p03/model/choices", params);
            if (!res || res.error) return;
            const found = new Set(res.choices.map((c) => c.id));
            const inUse = (meta.choices || []).filter((c) => !found.has(c.id) && this._choiceInUse(meta, c.id, line));
            meta.choices = [...inUse, ...res.choices];
            this.render(true);
        }, 250);
    }

    _choiceInUse(meta, id, line) {
        const gl = this.state.gl;
        const same = (v) => (v && typeof v === "object" ? v.id : v) === id;
        if (line) return (gl.form.lineValues || []).some((row) => same(row[meta.name]));
        return same(gl.form.values[meta.name]);
    }

    /* ================= P03 picker standard (14-15 Nov 2026) =================
     * ONE search-and-select popup for every long or server-searched choice in
     * the workspace, M01-M67. The rule (pickNeedsPopup): a list longer than
     * PICK_POPUP_MIN options, or one the server must search, is a lookup box
     * that opens the popup; a short list stays a quick dropdown.
     * It began as the many2many picker (M42 Approved Product Categories: a
     * two-row select-multiple that needed Ctrl+click); the owner approved it
     * and asked for it as the estate standard. Single mode picks on one click;
     * multi mode ticks, keeps the ticks across searches, and applies on Apply.
     * ===================================================================== */

    pickNeedsPopup(choices, remote) {
        return !!remote || (choices || []).length > PICK_POPUP_MIN;
    }

    /* the template's view of the rule (dropdowns outside the form engine) */
    get pickPopupMin() {
        return PICK_POPUP_MIN;
    }

    /* opts: {title, multi, rows: [{id,label}], remote: {model, field, domain,
     * parent_model?, parent_field?, open?}, picked: [{id,label}], onApply,
     * returnFocus: element id} */
    pickerOpen(opts) {
        const pick = {
            title: opts.title || "",
            multi: !!opts.multi,
            base: opts.rows || [],
            remote: opts.remote || null,
            rows: null,
            term: "",
            picked: (opts.picked || []).map((p) => ({ id: p.id, label: p.label })),
            onApply: opts.onApply,
            returnFocus: opts.returnFocus || null,
            loading: false,
            error: null,
        };
        this.state.picker = pick;
        // a server-searched list with nothing loaded opens on its first page
        if (pick.remote && (pick.remote.open || !pick.base.length)) this.pickerSearch("");
        this.render(true);
        setTimeout(() => {
            const box = document.getElementById("d365_many_search");
            if (box) box.focus();
        }, 30);
    }

    get picker() {
        return this.state.picker || null;
    }

    /* The rows the popup lists: the choices (or the server's answer) narrowed
     * by every word typed; with nothing typed, the chosen ones come first. */
    get pickerRows() {
        const pick = this.picker;
        if (!pick) return [];
        const words = (pick.term || "").toLowerCase().split(/\s+/).filter(Boolean);
        const base = pick.remote && pick.rows ? pick.rows : pick.base || [];
        const seen = new Set(base.map((c) => c.id));
        // a chosen value beyond the loaded list is still listed (and removable)
        const extra = pick.picked.filter((p) => !seen.has(p.id));
        const all = [...extra, ...base];
        const rows = words.length
            ? all.filter((c) => words.every((w) => String(c.label || "").toLowerCase().includes(w)))
            : all;
        if (words.length) return rows;
        const ticked = new Set(pick.picked.map((p) => p.id));
        return [...rows.filter((r) => ticked.has(r.id)), ...rows.filter((r) => !ticked.has(r.id))];
    }

    pickerTotal() {
        const pick = this.picker;
        return pick ? (pick.base || []).length : 0;
    }

    pickerIsPicked(id) {
        const pick = this.picker;
        return !!pick && pick.picked.some((p) => p.id === id);
    }

    pickerToggle(row) {
        const pick = this.picker;
        if (!pick) return;
        if (!pick.multi) {
            // single mode: one click picks and closes (the row's extra data -
            // an item's code, unit and price - travels to onApply)
            pick.picked = [{ ...row, id: row.id, label: row.label }];
            this.pickerApply();
            return;
        }
        pick.picked = this.pickerIsPicked(row.id)
            ? pick.picked.filter((p) => p.id !== row.id)
            : [...pick.picked, { id: row.id, label: row.label }];
        this.render(true);
    }

    pickerTickShown() {
        const pick = this.picker;
        if (!pick || !pick.multi) return;
        const have = new Set(pick.picked.map((p) => p.id));
        const add = this.pickerRows.filter((r) => !have.has(r.id)).map((r) => ({ id: r.id, label: r.label }));
        pick.picked = [...pick.picked, ...add];
        this.render(true);
    }

    pickerClearAll() {
        const pick = this.picker;
        if (!pick) return;
        pick.picked = [];
        this.render(true);
    }

    pickerSearch(term) {
        const pick = this.picker;
        if (!pick) return;
        pick.term = term;
        if (!pick.remote) {
            this.render(true);
            return;
        }
        pick.loading = true;
        this.render(true);
        clearTimeout(this._pickerTimer);
        this._pickerTimer = setTimeout(async () => {
            const params = { ...pick.remote };
            delete params.open;
            // a picker may search its own route (the document editors' item
            // and customer searches); the generic one is the model's choices
            const route = params.route || "/p03/model/choices";
            delete params.route;
            let res;
            try {
                res = await this.rpc(route, { ...params, q: term });
            } catch {
                res = { error: this.t("Search failed — try again") };
            }
            if (this.picker !== pick || pick.term !== term) return;
            pick.loading = false;
            pick.rows = res && !res.error ? res.choices : [];
            pick.error = (res && res.error) || null;
            this.render(true);
        }, term ? 250 : 0);
    }

    pickerKey(ev) {
        if (ev.key === "Escape") {
            ev.preventDefault();
            this.pickerCancel();
        } else if (ev.key === "Enter" && ev.target && ev.target.id === "d365_many_search") {
            // Enter on a search that leaves exactly one row picks / ticks it
            ev.preventDefault();
            const rows = this.pickerRows;
            if (rows.length === 1) this.pickerToggle(rows[0]);
        }
    }

    pickerApply() {
        const pick = this.picker;
        if (!pick) return;
        // the row's extra data (an item's code, unit, price) travels with it
        const picked = pick.picked.map((p) => ({ ...p, id: p.id, label: p.label }));
        this._pickerClose();
        if (pick.onApply) pick.onApply(picked);
        this.render(true);
    }

    pickerCancel() {
        if (this.picker) this._pickerClose();
    }

    _pickerClose() {
        const pick = this.picker;
        this.state.picker = null;
        this.render(true);
        // focus returns to the box that opened the popup
        const back = pick && pick.returnFocus;
        if (back) {
            setTimeout(() => {
                const btn = document.getElementById(back);
                if (btn) btn.focus();
            }, 30);
        }
    }

    /* A picker for a plain list (the finance editors, branch and technician
     * masters): rows [{id,label}], the current id, and what a pick sets. */
    pickOneOpen(title, rows, currentId, onPick, returnFocus) {
        const hit = (rows || []).find((r) => String(r.id) === String(currentId));
        this.pickerOpen({
            // translated here: t() inside a template handler has no component
            title: this.t(title),
            rows,
            picked: hit ? [hit] : [],
            // the id goes over as the <select> sent it: a string (String is
            // not a template global, so the template cannot convert it)
            onApply: (p) => onPick(p.length ? String(p[0].id) : ""),
            returnFocus,
        });
    }

    pickLabel(rows, id) {
        if (id === "" || id === null || id === undefined || id === false) return "";
        const hit = (rows || []).find((r) => String(r.id) === String(id));
        return hit ? hit.label : "";
    }

    /* ---- the form engine's pickers (every model_form of M01-M67) ---- */
    _formRemote(name, line) {
        const gl = this.state.gl;
        const meta = line ? this.formLineMeta(name) : this.formFieldsMeta[name] || {};
        const params = { field: name, domain: meta.choice_domain || [] };
        if (line) {
            params.model = (gl.data && gl.data.lines && gl.data.lines.model) || false;
            params.parent_model = gl.formCfg.model;
            params.parent_field = gl.formCfg.lines.field;
        } else {
            params.model = gl.formCfg.model;
        }
        // a header many2one beyond the limit arrives with no list: open on page one
        if (meta.remote) params.open = true;
        return params;
    }

    _pickRows(meta) {
        return meta.type === "selection"
            ? (meta.choices || []).map((c) => ({ id: c.key, label: this.t(c.label) }))
            : meta.choices || [];
    }

    _rememberChoice(meta, row) {
        if (row && !(meta.choices || []).some((c) => c.id === row.id)) {
            meta.choices = [row, ...(meta.choices || [])];
        }
    }

    /* many2one / selection: a lookup box when the list is long or remote */
    formUsesPicker(fm) {
        if (fm.type === "many2one") return this.pickNeedsPopup(fm.choices, fm.remote || fm.truncated);
        if (fm.type === "selection") return this.pickNeedsPopup(fm.choices, false);
        return false;
    }

    formOneLabel(name) {
        const meta = this.formFieldsMeta[name] || {};
        const raw = this.formFieldValue(name);
        if (raw === "" || raw === false || raw === null || raw === undefined) return "";
        if (typeof raw === "object") return raw.label || "";
        const hit = this._pickRows(meta).find((c) => c.id === raw);
        return hit ? hit.label : String(raw);
    }

    formOneOpen(name) {
        const meta = this.formFieldsMeta[name] || {};
        const raw = this.formFieldValue(name);
        const id = raw && typeof raw === "object" ? raw.id : raw;
        const has = !(id === "" || id === false || id === null || id === undefined);
        const remote = meta.type === "many2one" && (meta.remote || meta.truncated);
        this.pickerOpen({
            title: this.t(meta.label || name),
            rows: this._pickRows(meta),
            remote: remote ? this._formRemote(name) : null,
            picked: has ? [{ id, label: this.formOneLabel(name) }] : [],
            onApply: (p) => {
                const row = p[0];
                if (meta.type === "many2one") this._rememberChoice(meta, row);
                this.formSet(name, row ? row.id : meta.type === "selection" ? "" : false);
            },
            // the lookup box carries the field's id (its label points at it)
            returnFocus: "d365_fld_" + name + "_" + (this.state.gl.form.recordId || "new"),
        });
    }

    formOneClear(name) {
        const meta = this.formFieldsMeta[name] || {};
        this.formSet(name, meta.type === "selection" ? "" : false);
        this.render(true);
    }

    /* many2many: chips on the form, the popup in multi mode. The value is
     * kept as [{id, label}]; the save posts it as the whole selection, which
     * the server replaces with (6, 0, ids). */
    formManyItems(name) {
        const raw = this.formFieldValue(name);
        const meta = this.formFieldsMeta[name] || {};
        return (Array.isArray(raw) ? raw : []).map((v) => {
            if (v && typeof v === "object") return { id: v.id, label: v.label };
            const hit = (meta.choices || []).find((c) => c.id === v);
            return { id: v, label: hit ? hit.label : String(v) };
        });
    }

    formManyRemove(name, id) {
        this.formSet(name, this.formManyItems(name).filter((v) => v.id !== id));
        this.render(true);
    }

    formManyOpen(name) {
        const meta = this.formFieldsMeta[name] || {};
        this.pickerOpen({
            title: this.t(meta.label || name),
            multi: true,
            rows: meta.choices || [],
            // a list over the choice limit is searched on the server
            remote: meta.truncated ? this._formRemote(name) : null,
            picked: this.formManyItems(name),
            onApply: (p) => this.formSet(name, p),
            returnFocus: "d365_many_btn_" + name,
        });
    }

    /* child grid cells follow the same rule */
    formLineUsesPicker(lf) {
        if (lf.type === "many2one") return this.pickNeedsPopup(lf.choices, lf.truncated);
        if (lf.type === "selection") return this.pickNeedsPopup(lf.choices, false);
        return false;
    }

    formLineOneLabel(rowIndex, name) {
        const raw = this.formLineValue(rowIndex, name);
        if (raw === "" || raw === false || raw === null || raw === undefined) return "";
        if (typeof raw === "object") return raw.label || "";
        const hit = this._pickRows(this.formLineMeta(name)).find((c) => c.id === raw);
        return hit ? hit.label : String(raw);
    }

    formLineOneOpen(rowIndex, name) {
        const meta = this.formLineMeta(name);
        const raw = this.formLineValue(rowIndex, name);
        const id = raw && typeof raw === "object" ? raw.id : raw;
        const has = !(id === "" || id === false || id === null || id === undefined);
        this.pickerOpen({
            title: this.t(meta.label || name),
            rows: this._pickRows(meta),
            remote: meta.type === "many2one" && meta.truncated ? this._formRemote(name, true) : null,
            picked: has ? [{ id, label: this.formLineOneLabel(rowIndex, name) }] : [],
            onApply: (p) => {
                const row = p[0];
                if (meta.type === "many2one") this._rememberChoice(meta, row);
                this.formLineSet(rowIndex, name, row ? row.id : "");
                this.render(true);
            },
            returnFocus: "d365_line_" + rowIndex + "_" + name,
        });
    }

    /* ---- the finance editors and master pickers outside the form engine ---- */
    get pickAccountRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.accounts) || []).map((a) => ({ id: a.id, label: `${a.code} — ${a.name}` }));
    }

    get pickPartnerRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.partners) || []).map((p) => ({ id: p.id, label: p.name }));
    }

    get pickBranchRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.branches) || []).map((b) => ({ id: b.id, label: b.name }));
    }

    get pickCustomerRows() {
        const gl = this.state.gl;
        return ((gl && gl.customers) || []).map((c) => ({ id: c.id, label: c.name }));
    }

    get pickPaymentMethodRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.payment_methods) || []).map((p) => ({ id: p.id, label: p.name }));
    }

    get pickUnappliedRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.unapplied) || []).map((r) => ({ id: r.id, label: `${r.name} · ${r.customer}` }));
    }

    get pickOpenInvoiceRows() {
        const gl = this.state.gl;
        return ((gl && gl.data && gl.data.open_invoices) || []).map((r) => ({ id: r.id, label: `${r.name} · ${r.customer}` }));
    }

    /* the branch / technician masters arrive as plain names */
    pickNameRows(names, allLabel) {
        const rows = (names || []).map((n) => ({ id: n, label: n }));
        return allLabel ? [{ id: allLabel, label: this.t(allLabel) }, ...rows] : rows;
    }

    get pickConsoleBranchRows() {
        const data = this.state.dispatchMapData;
        const rows = ((data && data.branches) || []).map((b) => ({ id: b.id, label: b.name }));
        return [{ id: "", label: this.t("All 50 Branches") }, ...rows];
    }

    /* ---- many2one search box, for a comodel too long for a select ---- */
    _formLookup(name) {
        const form = this.state.gl.form;
        form.lookup = form.lookup || {};
        if (!form.lookup[name]) form.lookup[name] = { term: null, label: "", rows: [], open: false };
        return form.lookup[name];
    }

    formLookupText(name) {
        const box = this._formLookup(name);
        if (box.term !== null) return box.term;
        const raw = this.formFieldValue(name);
        return raw && typeof raw === "object" ? raw.label || "" : box.label;
    }

    formLookupOpen(name) {
        return this._formLookup(name).open;
    }

    formLookupRows(name) {
        return this._formLookup(name).rows;
    }

    formLookupInput(name, term) {
        const gl = this.state.gl;
        const box = this._formLookup(name);
        box.term = term;
        box.open = true;
        if (!term) {
            box.label = "";
            this.formSet(name, false);
        }
        clearTimeout(this._formLookupTimer);
        this._formLookupTimer = setTimeout(async () => {
            const meta = ((gl.data && gl.data.fields) || []).find((f) => f.name === name);
            const domain = (meta && meta.choice_domain) || [];
            const res = await this.rpc("/p03/model/lookup", { model: gl.formCfg.model, field: name, term, domain });
            if (box.term === term) {
                box.rows = res.rows || [];
                box.error = res.error || null;
                this.render(true);
            }
        }, 250);
    }

    formLookupPick(name, row) {
        const box = this._formLookup(name);
        box.term = null;
        box.label = row.label;
        box.open = false;
        this.formSet(name, row.id);
    }

    formLookupClose(name, ev) {
        if (ev.currentTarget.contains(ev.relatedTarget)) return;
        // the box loses focus as its form is removed (Cancel, Save & Close,
        // another screen): nothing is left to close, and reading the gone
        // form threw "reading 'lookup'" (12 Nov 2026)
        const gl = this.state.gl;
        if (!gl || !gl.form) return;
        const box = this._formLookup(name);
        // leaving text that was never picked must not read as the saved value
        box.term = null;
        box.open = false;
        this.render(true);
    }

    formSet(name, value) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        gl.form.dirty = gl.form.dirty || {};
        gl.form.dirty[name] = true;
        // QWeb handlers pass strings: coerce to the model type here (JS
        // scope), never in the template (String/Number are not template
        // globals — the 2026-10-27 "ctx.String is not a function" lesson).
        const meta = this.formFieldsMeta[name] || {};
        if (meta.type === "many2one") {
            value = value === "" || value === false || value === null ? false : Number(value);
        } else if (meta.type === "boolean") {
            value = !!value;
        } else if (meta.type === "monetary" || meta.type === "float" || meta.type === "integer") {
            value = value === "" || value === false ? false : Number(value);
        }
        gl.form.values[name] = value;
        if (gl.formCfg.status && gl.formCfg.status.field === name) this.render(true);
    }

    /* ---- declared one2many child grid (allocation targets, JE template
     * lines): the header alone is refused by the models' own constraints
     * ("rule has no targets", "template is not balanced"), so the D365 form
     * edits header + lines in ONE save. ---- */
    get formLineCfg() {
        const gl = this.state.gl;
        if (gl && gl.form && gl.form.picking) return null;
        const cfg = (gl && gl.formCfg && gl.formCfg.lines) || null;
        // an insert-only grid: entered with the new record, then read-only on it
        if (cfg && cfg.lockOnRecord && gl.form && gl.form.recordId) {
            return { ...cfg, readonlyGrid: true };
        }
        return cfg;
    }

    get formLineFields() {
        const gl = this.state.gl;
        return (gl && gl.form && gl.form.lineMeta) || [];
    }

    get formLineRows() {
        const gl = this.state.gl;
        return (gl && gl.form && gl.form.lineValues) || [];
    }

    formLineMeta(name) {
        return this.formLineFields.find((f) => f.name === name) || {};
    }

    formLineValue(rowIndex, name) {
        const row = this.formLineRows[rowIndex] || {};
        const v = row[name];
        return v === undefined || v === null ? "" : v;
    }

    /* Text of a read-only grid cell: a many2one arrives as {id, label}. */
    formLineDisplay(rowIndex, name) {
        const raw = this.formLineValue(rowIndex, name);
        const meta = this.formLineMeta(name);
        if (raw && typeof raw === "object") return raw.label || "";
        if (meta.type === "selection") {
            const hit = (meta.choices || []).find((c) => c.key === raw);
            return hit ? this.t(hit.label) : raw;
        }
        return raw;
    }

    formLineSelectValue(rowIndex, name) {
        const raw = this.formLineValue(rowIndex, name);
        if (raw && typeof raw === "object") return raw.id;
        return raw;
    }

    formLineSet(rowIndex, name, value) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        const rows = gl.form.lineValues;
        if (!rows[rowIndex]) return;
        const meta = this.formLineMeta(name);
        if (meta.type === "many2one") {
            value = value === "" || value === false || value === null ? false : Number(value);
        } else if (meta.type === "boolean") {
            value = !!value;
        } else if (meta.type === "monetary" || meta.type === "float" || meta.type === "integer") {
            value = value === "" || value === false ? false : Number(value);
        }
        rows[rowIndex][name] = value;
        if (this.formLineCfg && this.formLineCfg.total) this.render(true);
    }

    formAddLine() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !this.formLineCfg) return;
        const row = {};
        if (this.formLineCfg.defaults) Object.assign(row, this.formLineCfg.defaults);
        gl.form.lineValues.push(row);
        this.render(true);
    }

    formRemoveLine(rowIndex) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        const row = gl.form.lineValues[rowIndex];
        if (row && row.id) gl.form.lineRemoved.push(row.id);
        gl.form.lineValues.splice(rowIndex, 1);
        this.render(true);
    }

    /* Running total for the cfg.lines.total chip (e.g. shares must hit 100%). */
    get formLineTotal() {
        const cfg = this.formLineCfg;
        const gl = this.state.gl;
        if (!cfg || !cfg.total || !gl || !gl.form) return null;
        const sum = (gl.form.lineValues || []).reduce(
            (acc, row) => acc + (Number(row[cfg.total.field]) || 0),
            0
        );
        return Math.round(sum * 100) / 100;
    }

    /* Debit-minus-credit for a balanced line grid (recurring JE templates). */
    get formLineBalance() {
        const cfg = this.formLineCfg;
        const gl = this.state.gl;
        if (!cfg || !cfg.balance || !gl || !gl.form) return null;
        const [dr, cr] = cfg.balance.fields;
        const sum = (gl.form.lineValues || []).reduce(
            (acc, row) => acc + (Number(row[dr]) || 0) - (Number(row[cr]) || 0),
            0
        );
        return Math.round(sum * 100) / 100;
    }

    /* ---- several declared one2many grids on one form (18 Nov 2026) ----
     * `grids: [{field, title, note, tab, fields[], addLabel}]`: a candidate's
     * education, training, experience, languages, referees, family and
     * documents are each an add-more-lines table on their own tab, saved
     * with the header in ONE write. A binary cell is an upload: a stored
     * file arrives as a link ({stored, filename, url}) and is never resent. */
    get formGridsOnTab() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !gl.form || gl.form.picking || gl.form.unavailable) return [];
        const tab = this.formActiveTab;
        const hasTabs = this.formTabs.length > 0;
        return (gl.formCfg.grids || []).filter((g) => !g.tab || !hasTabs || g.tab === tab);
    }

    _gridState(field) {
        const gl = this.state.gl;
        return (gl && gl.form && gl.form.grids && gl.form.grids[field]) || { meta: [], rows: [], removed: [] };
    }

    formGridFields(field) {
        return this._gridState(field).meta;
    }

    formGridRows(field) {
        return this._gridState(field).rows;
    }

    /* The columns a grid shows: a file's name travels with its file cell. */
    formGridColumns(field) {
        const meta = this.formGridFields(field);
        const binaries = meta.filter((m) => m.type === "binary").map((m) => m.name);
        const companions = new Set();
        for (const b of binaries) {
            const fn = this._gridFilenameField(field, b);
            if (fn) companions.add(fn);
        }
        return meta.filter((m) => !companions.has(m.name));
    }

    formGridCount(field) {
        return this._gridState(field).rows.length;
    }

    formGridLocked(grid) {
        const gl = this.state.gl;
        if (grid.readonlyGrid) return true;
        if (grid.lockOnRecord && gl && gl.form && gl.form.recordId) return true;
        return false;
    }

    _gridMeta(field, name) {
        return this.formGridFields(field).find((f) => f.name === name) || {};
    }

    formGridValue(field, i, name) {
        const row = this.formGridRows(field)[i] || {};
        const v = row[name];
        return v === undefined || v === null ? "" : v;
    }

    formGridSelectValue(field, i, name) {
        const raw = this.formGridValue(field, i, name);
        return raw && typeof raw === "object" ? raw.id : raw;
    }

    formGridDisplay(field, i, name) {
        const raw = this.formGridValue(field, i, name);
        const meta = this._gridMeta(field, name);
        if (raw && typeof raw === "object") return raw.label || raw.filename || "";
        if (meta.type === "selection") {
            const hit = (meta.choices || []).find((c) => c.key === raw);
            return hit ? this.t(hit.label) : raw;
        }
        if (meta.type === "boolean") return raw ? this.t("Yes") : this.t("No");
        return raw;
    }

    formGridSet(field, i, name, value) {
        const row = this.formGridRows(field)[i];
        if (!row) return;
        const meta = this._gridMeta(field, name);
        if (meta.type === "many2one") {
            value = value === "" || value === false || value === null ? false : Number(value);
        } else if (meta.type === "boolean") {
            value = !!value;
        } else if (meta.type === "monetary" || meta.type === "float" || meta.type === "integer") {
            value = value === "" || value === false ? false : Number(value);
        }
        row[name] = value;
        row.__dirty = row.__dirty || {};
        row.__dirty[name] = true;
        if (meta.type === "boolean" || meta.type === "selection") this.render(true);
    }

    formGridAdd(field) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        const cfg = (gl.formCfg.grids || []).find((g) => g.field === field);
        const state = gl.form.grids[field] || (gl.form.grids[field] = { meta: [], rows: [], removed: [] });
        state.rows.push({ ...((cfg && cfg.defaults) || {}) });
        this.render(true);
    }

    formGridRemove(field, i) {
        const state = this._gridState(field);
        const row = state.rows[i];
        if (row && row.id) state.removed.push(row.id);
        state.rows.splice(i, 1);
        this.render(true);
    }

    _gridFilenameField(field, name) {
        const names = this.formGridFields(field).map((f) => f.name);
        const cands = [name + "_filename", name.replace(/_file$/, "") + "_filename",
                       name.replace(/_file$/, "") + "_name", "file_name"];
        return cands.find((c) => names.includes(c)) || null;
    }

    formGridFileName(field, i, name) {
        const v = this.formGridValue(field, i, name);
        if (!v) return "";
        if (typeof v === "object") return v.filename || "";
        const fn = this._gridFilenameField(field, name);
        return (fn && this.formGridValue(field, i, fn)) || this.t("New file");
    }

    formGridFileHref(field, i, name) {
        const v = this.formGridValue(field, i, name);
        if (!v) return "#";
        if (typeof v === "object") return v.url || "#";
        if (v.startsWith("JVBERi")) return `data:application/pdf;base64,${v}`;
        if (v.startsWith("iVBORw0KGgo")) return `data:image/png;base64,${v}`;
        if (v.startsWith("/9j/")) return `data:image/jpeg;base64,${v}`;
        return `data:application/octet-stream;base64,${v}`;
    }

    formGridUpload(field, i, name, ev) {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        if (file.size > 10 * 1024 * 1024) {
            this.showToast("⚠ " + this.t("The file is larger than 10 MB."));
            ev.target.value = "";
            return;
        }
        const reader = new FileReader();
        reader.onload = (e) => {
            const dataUrl = e.target.result;
            const base64 = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
            this.formGridSet(field, i, name, base64);
            const fn = this._gridFilenameField(field, name);
            if (fn) this.formGridSet(field, i, fn, file.name);
            this.render(true);
        };
        reader.readAsDataURL(file);
    }

    formGridClearFile(field, i, name) {
        this.formGridSet(field, i, name, false);
        const fn = this._gridFilenameField(field, name);
        if (fn) this.formGridSet(field, i, fn, "");
        this.render(true);
    }

    /* Step one of a `pickRecord` form: the records it can act on, searched
     * through the same whitelisted reader the lists use. */
    async formPickLoad() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !gl.formCfg.pickRecord) return;
        const cfg = gl.formCfg.pickRecord;
        const pick = gl.form.pick;
        pick.loading = true;
        try {
            const res = await this.rpc("/p03/model/records", {
                model: gl.formCfg.model,
                cols: cfg.cols || [],
                domain: cfg.domain || [],
                search: pick.term || null,
                lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
            });
            if (!res || res.error) {
                pick.rows = [];
                pick.error = (res && res.error) || this.t("Could not load records");
            } else {
                pick.rows = res.rows || [];
                pick.labels = res.labels || {};
                pick.total = res.total || pick.rows.length;
                pick.error = null;
            }
        } catch (e) {
            pick.rows = [];
            pick.error = this.t("Could not load records");
        }
        pick.loading = false;
        gl.loading = false;
        this.render(true);
    }

    /* Owl expressions take no statements, so the search box calls these. */
    formPickTerm(value) {
        const gl = this.state.gl;
        if (gl && gl.form && gl.form.pick) gl.form.pick.term = value;
    }

    formPickKey(ev) {
        if (ev && ev.key === "Enter") this.formPickLoad();
    }

    formPick(recordId) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !recordId) return;
        gl.form.recordId = recordId;
        gl.form.picking = false;
        this.loadFormData();
    }

    /* `saveAction`: the form's button runs a workflow method with what was
     * entered ({ method, kwargs: { <server argument>: <form field> } }) - a
     * hold is placed by action_defer_order, which also pauses the SLA clock
     * and is refused to anyone but a supervisor. A plain write could not do
     * that: the fields are guarded. */
    async formSaveAction(close) {
        const gl = this.state.gl;
        const act = gl.formCfg.saveAction;
        const specs = {};
        gl.formCfg.sections.forEach((sec) => sec.fields.forEach((f) => { specs[f.name] = f; }));
        const kwargs = Object.assign({}, act.kw || {});
        for (const [kwarg, name] of Object.entries(act.kwargs || {})) {
            let v = gl.form.values[name];
            // an upload travels as is: the server stores it and passes its id
            if (v && typeof v === "object" && !v.upload) v = v.key !== undefined ? v.key : v.id;
            if (v === undefined || v === null || v === "" || v === false) {
                if (specs[name] && specs[name].required) {
                    gl.form.error = `${this.t(specs[name].label || name)}: ${this.t("this is required.")}`;
                    gl.form.busy = false;
                    this.render(true);
                    return;
                }
                continue;
            }
            kwargs[kwarg] = v;
        }
        try {
            const res = await this.rpc("/p03/model/action", {
                model: gl.formCfg.model,
                ids: [gl.form.recordId],
                method: act.method,
                kwargs,
            });
            if (!res || !res.success) {
                gl.form.error = (res && res.error) || this.t("Action refused by the backend.");
                gl.form.busy = false;
                this.render(true);
                return;
            }
            const warning = res.result && res.result.warning;
            this.showToast(warning ? "⚠ " + warning : this.t(act.done || "Saved ✓"));
            gl.form.busy = false;
            if (close) this.formBackToList();
            else this.loadFormData();
        } catch (e) {
            gl.form.error = this.t("The save failed — server-side rules are enforced");
            gl.form.busy = false;
            this.render(true);
        }
    }

    async formSave(close) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || gl.form.busy) return;
        gl.form.busy = true;
        gl.form.error = null;
        if (gl.formCfg.saveAction) {
            await this.formSaveAction(close);
            return;
        }
        const values = {};
        for (const section of gl.formCfg.sections) {
            for (const field of section.fields) {
                const v = gl.form.values[field.name];
                if (v !== undefined && v !== null && v !== "") {
                    values[field.name] = v;
                } else if (gl.form.recordId && gl.form.dirty && gl.form.dirty[field.name]) {
                    // a field the user emptied: dropping it read "Saved" and changed nothing
                    values[field.name] = false;
                }
            }
        }
        let lines = null;
        const lineCfg = this.formLineCfg;
        if (lineCfg && !lineCfg.readonlyGrid) {
            const rows = [];
            for (const row of gl.form.lineValues || []) {
                const vals = {};
                for (const field of lineCfg.fields || []) {
                    const v = row[field.name];
                    if (v !== undefined && v !== null && v !== "") vals[field.name] = v;
                }
                if (Object.keys(vals).length) rows.push({ id: row.id || null, values: vals });
            }
            lines = { field: lineCfg.field, rows, removed: gl.form.lineRemoved || [] };
        }
        const grids = [];
        for (const g of gl.formCfg.grids || []) {
            const state = (gl.form.grids || {})[g.field];
            if (!state || g.readonlyGrid) continue;
            const editable = (state.meta || []).filter((m) => !m.readonly).map((m) => m.name);
            const rows = [];
            for (const row of state.rows) {
                const vals = {};
                for (const name of editable) {
                    const v = row[name];
                    // a stored file comes back as a link: it is kept, not resent
                    if (v && typeof v === "object" && v.stored) continue;
                    if (v !== undefined && v !== null && v !== "") vals[name] = v;
                    else if (row.id && row.__dirty && row.__dirty[name]) vals[name] = false;
                }
                if (Object.keys(vals).length) rows.push({ id: row.id || null, values: vals });
            }
            grids.push({ field: g.field, rows, removed: state.removed || [] });
        }
        try {
            const res = await this.rpc("/p03/model/write", {
                model: gl.formCfg.model,
                record_id: gl.form.recordId || false,
                values,
                lines,
                grids,
            });
            if (res.error) {
                gl.form.error = res.error;
                gl.form.busy = false;
                this.render(true);
                return;
            }
            this.showToast(this.t("Saved ✓"));
            gl.form.busy = false;
            if (close) {
                this.formBackToList();
            } else {
                gl.form.recordId = res.id;
                this.loadFormData();
            }
        } catch (e) {
            gl.form.error = this.t("The save failed — server-side rules are enforced");
            gl.form.busy = false;
            this.render(true);
        }
    }

    formBackToList() {
        const gl = this.state.gl;
        const back = gl && gl.formCfg && gl.formCfg.back;
        if (back && P03_DATA_SCREENS[back]) {
            this.openScreen(back);
        } else if (back) {
            this.openScreen(back);
        } else {
            this.showToast(this.t("Saved — returning"));
            this.state.viewMode = "workspace";
            this.render(true);
        }
    }

    /* Record documents (controllers/p03_attachments.py). The service-order
     * view's "Upload Attachment" only showed a message and the forms had no
     * document panel, so signed receipts and consents could only be attached
     * in the back office (M06 audit 2026-11-13). Listed as the user; uploaded
     * only with write access to the record; PDF / JPG / PNG / DOCX, 10 MB. */
    async formAttachmentsLoad() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form" || !gl.form.recordId) return;
        const att = { rows: [], loading: true, canUpload: false, namesHidden: false, error: null };
        gl.form.att = att;
        try {
            const res = await this.rpc("/p03/model/attachments", {
                model: gl.formCfg.model,
                record_id: gl.form.recordId,
            });
            att.rows = (res && res.rows) || [];
            att.canUpload = !!(res && res.can_upload);
            att.namesHidden = !!(res && res.names_hidden);
            att.error = (res && res.error) || null;
        } catch (e) {
            // the endpoint is unreachable (e.g. a server not yet restarted on
            // this build): show no panel rather than an error on every form
            if (gl.form.att === att) gl.form.att = null;
            if (this.state.gl === gl) this.render(true);
            return;
        }
        att.loading = false;
        if (this.state.gl === gl) this.render(true);
    }

    async recordAttachmentsLoad(orderId) {
        if (!orderId) return;
        try {
            const res = await this.rpc("/p03/model/attachments", {
                model: "fix.service.order",
                record_id: orderId,
            });
            const rec = this.state.activeRecord;
            if (!res || res.error || !rec || rec.order_id !== orderId) return;
            this.state.recordAttachments = (res.rows || []).map((a) => ({
                id: a.id,
                title: a.name,
                type: a.type || "FILE",
                size: `${a.size_kb} KB`,
                date: a.date,
                tag: "Record",
                icon: ATTACH_ICONS[(a.type || "").toLowerCase()] || "📎",
                url: a.url,
            }));
            this.render(true);
        } catch (e) {
            // the order's own payload list stays
        }
    }

    /* Read the chosen file, upload it onto model/recordId, then `done()`. */
    uploadRecordFile(model, recordId, ev, done) {
        const input = ev.target;
        const file = input.files && input.files[0];
        input.value = "";
        if (!file || !recordId) return;
        if (file.size > 10 * 1024 * 1024) {
            this.showToast("⚠ " + this.t("The file is larger than 10 MB."));
            return;
        }
        const reader = new FileReader();
        reader.onload = async (e) => {
            const dataUrl = String(e.target.result || "");
            const data = dataUrl.includes(",") ? dataUrl.split(",")[1] : dataUrl;
            let res = null;
            try {
                res = await this.rpc("/p03/model/attachment/upload", {
                    model,
                    record_id: recordId,
                    name: file.name,
                    data,
                });
            } catch (err) {
                res = null;
            }
            if (res && res.success) {
                this.showToast(this.t("Document attached ✓"));
                if (done) await done();
            } else {
                this.showToast("⚠ " + ((res && res.error) || this.t("The upload failed. Try again.")));
            }
        };
        reader.readAsDataURL(file);
    }

    formAttachmentUpload(ev) {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "model_form") return;
        this.uploadRecordFile(gl.formCfg.model, gl.form.recordId, ev, () => this.formAttachmentsLoad());
    }

    recordAttachmentUpload(ev) {
        const rec = this.state.activeRecord;
        if (!rec || !rec.order_id) return;
        this.uploadRecordFile("fix.service.order", rec.order_id, ev, () => this.recordAttachmentsLoad(rec.order_id));
    }

    async mlAction(method, label) {
        const gl = this.state.gl;
        const row = gl.mlSelected;
        if (!row) { this.showToast("Select a row first"); return; }
        const cfg = (gl.modelCfg.actions || []).find((a) => a.m === method) || {};
        // `print`: the record's professional document (A02 ERP audit X-17) -
        // a client action, no server method: /p03/doc/print_url maps the model
        // to its report and checks read access ('a4' or 'receipt')
        if (cfg.print) {
            await this.docPrint(gl.modelCfg.model, row.id, cfg.print);
            return;
        }
        // `form`: the action is captured on a NEW record of another form for
        // this row ("Record Proforma" on a purchase order); `prefill` names the
        // field of that form that takes the selected row
        if (cfg.form && P03_DATA_SCREENS[cfg.form]) {
            const base = P03_DATA_SCREENS[cfg.form];
            const label = row.display_name || row.name || `#${row.id}`;
            const presets = cfg.prefill ? { [cfg.prefill]: { id: row.id, label: String(label) } } : {};
            // `carry` copies more of the row onto the new record, as
            // {formField: rowColumn} ("Raise Call-Off" carries the blanket's
            // vendor onto the purchase order); the column must be on the list
            for (const [field, column] of Object.entries(cfg.carry || {})) {
                const value = row[column];
                if (value && typeof value === "object" && value.id) {
                    presets[field] = { id: value.id, label: String(value.name || value.display_name || value.id) };
                } else if (value !== undefined && value !== null && value !== "") {
                    presets[field] = value;
                }
            }
            this.openFormScreen(
                cfg.form,
                { sc: { en: base.title || cfg.form, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
                Object.keys(presets).length ? { ...base, presets } : base
            );
            return;
        }
        if (cfg.ask) {
            // needs a typed value (e.g. the customer's POD OTP at hand-over,
            // or an MSP resolution note) — the generic prompt modal collects
            // it, then the action runs with kwargs. `kwarg` names the value's
            // parameter on the server method (default: otp).
            gl.prompt = { title: label, label: cfg.ask, value: "", _ml: { row, method, label, kwarg: cfg.kwarg || "otp" } };
            return;
        }
        if (cfg.asks && cfg.asks.length) {
            // several typed values (e.g. closing a legal matter needs an
            // outcome AND a note) — chain native prompts exactly like the
            // service-order runner; cancelling any prompt aborts the action.
            const kwargs = Object.assign({}, cfg.kw || {});
            // a record with no `name` (a warranty claim: claim_no) read
            // "undefined — Amount received..." - fall back to its first column
            const firstCol = (gl.modelCfg.cols || [])[0];
            const firstVal = firstCol ? row[firstCol] : null;
            const who = row.display_name || row.name
                || (firstVal && typeof firstVal === "object" ? firstVal.label || firstVal[1] : firstVal)
                || `#${row.id}`;
            for (const ask of cfg.asks) {
                const value = window.prompt(who + " — " + this.t(ask.label));
                if (value === null) return;
                kwargs[ask.kwarg] = ask.number ? Number(value) : value;
            }
            const res = await this._arCall("/p03/model/action", {
                model: gl.modelCfg.model, ids: [row.id], method, kwargs,
            }, label + " ✓");
            if (res.success) {
                this._mlActionResult(res);
                this.loadGlData();
                this.state.gl.mlSelected = null;
                if (this.state.viewMode === "record_view") this.refreshRecordTab();
            }
            return;
        }
        const res = await this._arCall("/p03/model/action", {
            model: gl.modelCfg.model, ids: [row.id], method,
            kwargs: cfg.kw || undefined,
        }, label ? label + " ✓" : "Done ✓");
        if (res.success) {
            this._mlActionResult(res);
            this.loadGlData();
            this.state.gl.mlSelected = null;
        }
    }

    /** An action may answer with a result the user must see — e.g. the
     * whistleblowing reveal returns the reporter's identity (or the note
     * that the report was anonymous). Surface it; never let it vanish
     * into the RPC log. */
    _mlActionResult(res) {
        const r = (res && res.result) || {};
        // a print action (commercial document standard) answers its PDF's URL
        if (r.print_url) {
            window.open(r.print_url, "_blank", "noopener");
            return;
        }
        // shown once and stored nowhere: it must not vanish with a toast
        if (r.secret) this.state.gl.secretDialog = { note: r.note || "", secret: r.secret };
        else if (r.reporter) this.showToast(this.t("Reporter") + ": " + r.reporter);
        else if (r.note) this.showToast(r.note);
        // a method that succeeds with a caveat (M03 hub intake: seal mismatch,
        // leg put on hold, or a value still needed) answers {warning}; it was
        // dropped and the user read only "✓" (M03 capture audit 2026-11-12)
        else if (r.warning) this.showToast("⚠ " + r.warning);
    }

    /* ---------------- CoA ---------------- */

    // The model_list columns the server actually returned. A field the
    // caller may not read (groups=) is dropped by /p03/model/records; showing
    // its header over empty cells read as broken data (M15-recon, the blind
    // van count, fix_real UI walk 11 Nov 2026).
    get mlCols() {
        const gl = this.state.gl;
        const cols = (gl && gl.modelCfg && gl.modelCfg.cols) || [];
        const labels = gl && gl.data && !gl.data.error && gl.data.labels;
        if (!labels || !Object.keys(labels).length) return cols;
        return cols.filter((c) => c in labels);
    }

    get glCoaFiltered() {
        const gl = this.state.gl;
        if (!gl || !gl.data) return [];
        return gl.data.rows.filter((r) => {
            if (gl.coaType !== "all" && r.type !== gl.coaType) return false;
            if (gl.coaSearch) {
                const q = gl.coaSearch.toLowerCase();
                if (!(r.code.toLowerCase().includes(q) || (r.name || "").toLowerCase().includes(q))) return false;
            }
            return true;
        });
    }

    glSelectAccount(row) {
        this.state.gl.selected = row;
    }

    /* ---------------- Journals ---------------- */

    glSetJournalPill(pill) {
        this.state.gl.journalPill = pill;
        this.loadGlData();
    }

    async glOpenJe(moveId) {
        const gl = this.state.gl;
        const row = ((gl && gl.data && (gl.data.rows || gl.data.moves)) || []).find((r) => r.id === moveId || r.move_id === moveId) || {};
        this.openRecordTab({
            kind: "journal_entry",
            id: moveId,
            icon: "📘",
            title: row.name || this.t("Journal entry"),
            subtitle: row.journal || "",
            screenId: gl ? gl.screenId : null,
            moduleId: this.state.activeModuleId,
        });
    }

    glBackToJournals() {
        this.state.gl.jeDetail = null;
    }

    async glApproveJe(moveId) {
        try {
            const res = await this.rpc("/p03/gl/je/approve", { move_id: moveId });
            this.showToast(res.message || res.error);
            if (res.success) {
                this.glOpenJe(moveId);
                this.loadGlData();
            }
        } catch (e) {
            this.showToast(this.t('Approval failed — the SoD rules are enforced server-side'));
        }
    }

    /* ---------------- JE editor (draft → SoD review) ---------------- */

    _glNewEditor() {
        this.state.gl.editor = {
            ref: "",
            date: new Date().toISOString().slice(0, 10),
            lines: [
                { account_id: "", label: "", debit: "", credit: "", partner_id: "", branch_id: "", cost_centre: "", business_line: "" },
                { account_id: "", label: "", debit: "", credit: "", partner_id: "", branch_id: "", cost_centre: "", business_line: "" },
            ],
            templateName: "",
            schedule: "monthly",
            autoReverse: false,
        };
    }

    glEditorSet(line, field, value) {
        line[field] = value;
    }

    glEditorAddLine() {
        this.state.gl.editor.lines.push({ account_id: "", label: "", debit: "", credit: "", partner_id: "", branch_id: "", cost_centre: "", business_line: "" });
    }

    glEditorRemoveLine(idx) {
        if (this.state.gl.editor.lines.length > 2) this.state.gl.editor.lines.splice(idx, 1);
    }

    get glEditorTotals() {
        const lines = (this.state.gl && this.state.gl.editor && this.state.gl.editor.lines) || [];
        const num = (v) => parseFloat(v) || 0.0;
        const debit = lines.reduce((s, l) => s + num(l.debit), 0);
        const credit = lines.reduce((s, l) => s + num(l.credit), 0);
        return { debit, credit, balanced: Math.round((debit - credit) * 100) / 100 === 0 };
    }

    _glEditorPayload() {
        const editor = this.state.gl.editor;
        return {
            ref: editor.ref,
            date: editor.date,
            lines: editor.lines
                .filter((l) => l.account_id && (parseFloat(l.debit) || parseFloat(l.credit)))
                .map((l) => ({
                    account_id: parseInt(l.account_id, 10),
                    label: l.label,
                    debit: parseFloat(l.debit) || 0.0,
                    credit: parseFloat(l.credit) || 0.0,
                    partner_id: l.partner_id ? parseInt(l.partner_id, 10) : false,
                    branch_id: l.branch_id ? parseInt(l.branch_id, 10) : false,
                    cost_centre: l.cost_centre,
                    business_line: l.business_line,
                })),
        };
    }

    async glSaveDraft() {
        const totals = this.glEditorTotals;
        if (!totals.balanced) {
            this.showToast(`Entry not balanced: debit ${totals.debit.toFixed(2)} vs credit ${totals.credit.toFixed(2)}`);
            return;
        }
        try {
            const res = await this.rpc("/p03/gl/je/create", this._glEditorPayload());
            this.showToast(res.message || res.error);
            if (res.success) this._glNewEditor();
        } catch (e) {
            this.showToast(this.t('Could not save the draft entry'));
        }
    }

    async glSaveTemplate() {
        const editor = this.state.gl.editor;
        const payload = this._glEditorPayload();
        if (payload.lines.length < 2) {
            this.showToast(this.t('A template needs at least two filled lines'));
            return;
        }
        try {
            const res = await this.rpc("/p03/gl/templates/create", {
                name: editor.templateName || editor.ref || "Workspace accrual template",
                schedule: editor.schedule,
                auto_reverse: editor.autoReverse,
                next_run_date: editor.date,
                ref: editor.ref,
                lines: payload.lines,
            });
            this.showToast(res.message || res.error);
            if (res.success) this.loadGlData(); // refresh the templates panel
        } catch (e) {
            this.showToast(this.t('Could not save the template'));
        }
    }

    /* ---------------- Statements ---------------- */

    glStmtInput(field, value) {
        this.state.gl[field] = value;
    }

    glRunStatement() {
        this.loadGlData();
    }

    glDrillAccount(code) {
        // Statement drill-down: the Journals screen filtered to one account
        this.state.gl.drillCode = code;
        this.openGlScreen("M19-journals", null, { kind: "journals" });
        this.state.gl.title = `Journals — account ${code}`;
    }

    /* ---------------- Close console ---------------- */

    get glSelectedClose() {
        const gl = this.state.gl;
        if (!gl || !gl.data) return null;
        return gl.data.closes.find((c) => c.id === gl.selectedCloseId) || null;
    }

    glSelectClose(id) {
        this.state.gl.selectedCloseId = id;
    }

    async glCloseAction(action, step) {
        const gl = this.state.gl;
        try {
            const res = await this.rpc("/p03/gl/close/action", {
                close_id: gl.selectedCloseId,
                action,
                step_id: step ? step.id : null,
                evidence: action === "mark_done" ? (gl.evidenceText || "").trim() : null,
                state: action === "set_state" ? "in_progress" : null,
            });
            this.showToast(res.message || res.error);
            gl.evidenceStep = null;
            gl.evidenceText = "";
            if (res.success) this.loadGlData();
        } catch (e) {
            this.showToast(this.t('Close action failed'));
        }
    }

    glEvidencePrompt(step) {
        this.state.gl.evidenceStep = step;
        this.state.gl.evidenceText = "";
    }

    /* ---------------- Periods / templates ---------------- */

    async glLockPeriod(closeId) {
        try {
            const res = await this.rpc("/p03/gl/periods/lock", { close_id: closeId });
            this.showToast(res.message || res.error);
            if (res.success) this.loadGlData();
        } catch (e) {
            this.showToast(this.t('Lock failed'));
        }
    }

    async glGenerateTemplate(templateId) {
        try {
            const res = await this.rpc("/p03/gl/templates/generate", { template_id: templateId });
            this.showToast(res.message || res.error);
            if (res.success) this.loadGlData();
        } catch (e) {
            this.showToast(this.t('Template run failed'));
        }
    }

    /* Open the in-workspace JE editor (the "+ New Journal Entry" path —
       previously called but never defined, a latent M19 defect). */
    openGlJeEditor() {
        this.openScreen("M19-je");
    }

    /* ================================================================
     * M20 AR IN-WORKSPACE SCREENS — the CD-M20-02 extension of the GL
     * pilot. All 15 screens of AR, Invoicing & Collections render inside
     * this shell from live /p03/ar/* data; write actions call the same
     * model methods the Odoo forms use (NID rule, FR-ARB-025, authority
     * ladders all enforced server-side).
     * ================================================================ */

    async _arCall(url, payload, okMessage) {
        try {
            const res = await this.rpc(url, payload);
            this.showToast(res.success ? (okMessage || "Done ✓") : (res.error || "Refused"));
            return res;
        } catch (e) {
            this.showToast(this.t('The action failed — server-side rules are enforced'));
            return { success: false };
        }
    }

    /* ---------------- invoices ---------------- */

    arSetStateFilter(value) {
        this.state.gl.arState = value;
        this.loadGlData();
    }

    async arOpenInvoice(invoiceId) {
        const gl = this.state.gl;
        const row = ((gl && gl.data && gl.data.rows) || []).find((r) => r.id === invoiceId) || {};
        this.openRecordTab({
            kind: "ar_invoice",
            id: invoiceId,
            icon: "🧾",
            title: row.name || this.t("Invoice"),
            subtitle: row.customer || "",
            screenId: gl ? gl.screenId : null,
            moduleId: this.state.activeModuleId,
        });
    }

    arBackToInvoices() {
        this.state.gl.arDetail = null;
    }

    /* ---------------- manual invoice editor (FR-ARB-010) ---------------- */

    /* ---- M20 invoice editor: the commercial document standard (17 Nov 2026) ----
     * SL / type / item code (part number or charge code, picked in the search
     * popup) / description / serial / qty / unit / unit price / disc % /
     * amount / VAT / total; the footer is the server's M51 preview. */
    _arBlankLine(type) {
        return {
            line_type: type || "part",
            product_id: null,
            code: "",
            item_label: "",
            description: "",
            serial: "",
            quantity: 1,
            uom: "",
            uom_id: null,
            unit_price: 0,
            discount_pct: 0,
            on_hand: null,
        };
    }

    _arNewEditor() {
        this.state.gl.arEditor = {
            customer_id: null,
            customer_label: "",
            walk_in: false,
            date: new Date().toISOString().slice(0, 10),
            reason: "",
            tab: "customer",
            header: {
                customer_category: "individual",
                bill_to_name: "",
                bill_to_phone: "",
                bill_to_address: "",
                customer_bin: "",
                customer_po_ref: "",
                customer_po_date: "",
                service_item: "",
                challan_ref: "",
                delivery_address: "",
                vehicle_no: "",
                remarks: "",
                payment_method_id: "",
            },
            overall_discount: 0,
            lines: [this._arBlankLine("part")],
            preview: null,
        };
    }

    get arDocMeta() {
        const gl = this.state.gl;
        return (gl && gl.docMeta) || { line_types: [], categories: [], uoms: [], payment_methods: [] };
    }

    get arLineTypeRows() {
        return this.arDocMeta.line_types.map((lt) => ({ id: lt.key, label: this.t(lt.label), kind: lt.kind }));
    }

    arLineKind(line) {
        const hit = this.arDocMeta.line_types.find((lt) => lt.key === line.line_type);
        return hit ? hit.kind : "charge";
    }

    arEditorSet(field, value) {
        this.state.gl.arEditor[field] = value;
        if (field === "overall_discount" || field === "date") this._arPreviewSoon();
    }

    arEditorTab(tab) {
        this.state.gl.arEditor.tab = tab;
    }

    arHeaderSet(field, value) {
        this.state.gl.arEditor.header[field] = value;
    }

    arLineSet(index, field, value) {
        const line = this.state.gl.arEditor.lines[index];
        if (!line) return;
        if (field === "line_type") {
            const before = this.arLineKind(line);
            line.line_type = value;
            // a stock line takes an inventory item, a charge line a charge code
            if (before !== this.arLineKind(line)) {
                line.product_id = null;
                line.code = "";
                line.item_label = "";
                line.uom = "";
                line.uom_id = null;
                line.on_hand = null;
            }
        } else {
            line[field] = value;
        }
        this._arPreviewSoon();
    }

    arEditorAddLine(type) {
        this.state.gl.arEditor.lines.push(this._arBlankLine(type || "part"));
        this._arPreviewSoon();
    }

    arEditorRemoveLine(index) {
        this.state.gl.arEditor.lines.splice(index, 1);
        if (this.state.gl.arEditor.lines.length < 1) this.state.gl.arEditor.lines.push(this._arBlankLine("part"));
        this._arPreviewSoon();
    }

    arPickCustomer() {
        const editor = this.state.gl.arEditor;
        this.pickerOpen({
            title: this.t("Customer — search by name, phone, BIN or code"),
            rows: [],
            remote: { route: "/p03/doc/customers", open: true },
            picked: editor.customer_id ? [{ id: editor.customer_id, label: editor.customer_label }] : [],
            onApply: async (p) => {
                const row = p[0];
                if (!row) return;
                editor.customer_id = row.id;
                editor.customer_label = row.label;
                const res = await this.rpc("/p03/doc/customer", { customer_id: row.id });
                const c = res && res.customer;
                if (c) {
                    editor.walk_in = !!c.walk_in;
                    const h = editor.header;
                    h.customer_category = c.category || h.customer_category;
                    h.bill_to_name = c.walk_in ? "" : c.name;
                    h.bill_to_phone = c.phone || "";
                    h.bill_to_address = c.address || "";
                    h.customer_bin = c.bin || "";
                }
                this.render(true);
            },
            returnFocus: "ar_pick_inv_customer",
        });
    }

    arPickItem(index) {
        const line = this.state.gl.arEditor.lines[index];
        if (!line) return;
        const stock = this.arLineKind(line) === "stock";
        this.pickerOpen({
            title: stock
                ? this.t("Part number — search the inventory by part no., name or barcode")
                : this.t("Service / charge code — search by code or name"),
            rows: [],
            remote: { route: "/p03/doc/items", line_type: line.line_type, open: true },
            picked: line.product_id ? [{ id: line.product_id, label: line.item_label }] : [],
            onApply: (p) => {
                const row = p[0];
                if (!row) return;
                line.product_id = row.id;
                line.code = row.code || "";
                line.item_label = row.label;
                line.on_hand = row.on_hand;
                if (!line.description) line.description = row.name || "";
                line.uom = row.uom || "";
                line.uom_id = row.uom_id || null;
                if (!(parseFloat(line.unit_price) > 0) && row.price) line.unit_price = row.price;
                this._arPreviewSoon();
                this.render(true);
            },
            returnFocus: "ar_line_item_" + index,
        });
    }

    _arPreviewSoon() {
        clearTimeout(this._arPreviewTimer);
        this._arPreviewTimer = setTimeout(() => this._arPreview(), 300);
    }

    async _arPreview() {
        const editor = this.state.gl && this.state.gl.arEditor;
        if (!editor) return;
        let res;
        try {
            res = await this.rpc("/p03/doc/preview", {
                lines: editor.lines.map((l) => ({
                    product_id: l.product_id,
                    quantity: l.quantity,
                    unit_price: l.unit_price,
                    discount_pct: l.discount_pct,
                    description: l.description,
                })),
                overall_discount: editor.overall_discount,
                invoice_date: editor.date,
            });
        } catch {
            res = null;
        }
        if (this.state.gl.arEditor !== editor) return;
        editor.preview = res;
        this.render(true);
    }

    arLinePreview(index) {
        const editor = this.state.gl && this.state.gl.arEditor;
        const rows = (editor && editor.preview && editor.preview.lines) || [];
        return rows[index] || { gross: 0, discount: 0, taxable: 0, vat_rate: 0, vat: 0, total: 0, error: "" };
    }

    get arEditorTotals() {
        const editor = this.state.gl && this.state.gl.arEditor;
        const t = editor && editor.preview && editor.preview.totals;
        return t || { items: 0, quantity: 0, gross: 0, discount: 0, taxable: 0, vat: 0, total: 0 };
    }

    get arEditorWords() {
        const editor = this.state.gl && this.state.gl.arEditor;
        return (editor && editor.preview && editor.preview.words) || "";
    }

    /* kept for the old template callers */
    arLineTotal(line) {
        return (parseFloat(line.taxable) || 0) + (parseFloat(line.vat) || 0);
    }

    _arEditorProblems() {
        const editor = this.state.gl.arEditor;
        const h = editor.header;
        const problems = [];
        if (!editor.customer_id) problems.push(this.t("Pick a customer (or Walk-in Customer)."));
        if (!editor.reason.trim()) problems.push(this.t("A reason code is mandatory for manual invoices (FR-ARB-010)."));
        if (h.customer_category === "walk_in" && !h.bill_to_name.trim()) problems.push(this.t("Walk-in: enter the customer's name."));
        if (h.customer_category === "walk_in" && !h.bill_to_phone.trim()) problems.push(this.t("Walk-in: enter the customer's phone."));
        if (["corporate", "dealer", "government"].includes(h.customer_category) && !h.customer_bin.trim()) {
            problems.push(this.t("Corporate, dealer and government invoices state the buyer's BIN."));
        }
        const priced = editor.lines.filter((l) => l.product_id || parseFloat(l.unit_price) > 0);
        if (!priced.length) problems.push(this.t("Add at least one priced line."));
        editor.lines.forEach((l, i) => {
            if (!(l.product_id || parseFloat(l.unit_price) > 0)) return;
            if (this.arLineKind(l) === "stock" && !l.product_id) {
                problems.push(this.t("Line") + " " + (i + 1) + ": " + this.t("pick the part number of the inventory item."));
            }
            if (!l.product_id && !String(l.description || "").trim()) {
                problems.push(this.t("Line") + " " + (i + 1) + ": " + this.t("describe the charge."));
            }
        });
        return problems;
    }

    async arSaveDraftInvoice() {
        const editor = this.state.gl.arEditor;
        const problems = this._arEditorProblems();
        if (problems.length) {
            this.showToast(problems[0]);
            return;
        }
        const res = await this._arCall("/p03/ar/invoice/create", {
            customer_id: editor.customer_id,
            invoice_date: editor.date,
            reason: editor.reason,
            header: editor.header,
            overall_discount: editor.overall_discount,
            lines: editor.lines.map((l) => ({
                line_type: l.line_type,
                product_id: l.product_id,
                description: l.description,
                serial: l.serial,
                quantity: l.quantity,
                uom_id: l.uom_id,
                unit_price: l.unit_price,
                discount_pct: l.discount_pct,
            })),
        }, "Draft saved — review, then Issue");
        if (res.success) {
            this._arNewEditor();
            this.loadGlData();
        }
    }

    /* variant "receipt": the 80 mm thermal receipt; else the A4 document */
    async docPrint(model, recordId, variant) {
        const res = await this.rpc("/p03/doc/print_url", { model, record_id: recordId, variant: variant || "a4" });
        if (res && res.url) window.open(res.url, "_blank", "noopener");
        else this.showToast(this.t("Nothing to print"));
    }

    async arIssueDraft(invoiceId) {
        const res = await this._arCall("/p03/ar/invoice/issue", { invoice_id: invoiceId }, "Issued — Mushak + number + GL");
        if (res.success) this.loadGlData();
    }

    async arRegisterPaid(invoiceId) {
        // close-out only on settlement evidence: the model refuses while a
        // residual remains (receipts, credit notes, VDS certificates)
        const res = await this._arCall("/p03/model/action", {
            model: "fix.ar.invoice", ids: [invoiceId], method: "action_register_paid",
        }, "Closed as paid");
        if (res.success) this.loadGlData();
    }

    /* ---------------- generic reason prompt ---------------- */

    glPrompt(title, label, action, id) {
        this.state.gl.prompt = { title, label, action, id, value: "" };
    }

    glPromptCancel() {
        this.state.gl.prompt = null;
    }

    async glPromptOk() {
        const p = this.state.gl.prompt;
        if (!p) return;
        if (p._ml && p._ml.kwarg === "justification" && !(p.value || "").trim()) {
            this.showToast(this.t("Write the justification: the approver cannot approve without one."));
            return;
        }
        this.state.gl.prompt = null;
        const endpoints = {
            cancel_invoice: ["/p03/ar/invoice/cancel", { invoice_id: p.id, reason: p.value }, "Cancelled — mirror posted"],
            writeoff_invoice: ["/p03/ar/invoice/writeoff", { invoice_id: p.id, reason: p.value }, "Written off"],
            reverse_receipt: ["/p03/ar/receipt/reverse", { receipt_id: p.id, reason: p.value }, "Receipt reversed"],
            discard_receipt: ["/p03/ar/receipt/discard", { receipt_id: p.id, reason: p.value }, "Draft receipt discarded"],
            suppress_dunning: ["/p03/ar/dunning/suppress", { dunning_id: p.id, reason: p.value }, "Dunning suppressed"],
            resolve_dispute: ["/p03/ar/dispute/resolve", { dispute_id: p.id, note: p.value }, "Dispute resolved"],
            lift_dunning: ["/p03/ar/dunning/lift", { dunning_id: p.id, note: p.value }, "Suppression lifted"],
            route_je: ["/p03/gl/je/route", { move_id: p.id, reason: p.value }, "Routed for approval"],
            discard_je: ["/p03/gl/je/discard", { move_id: p.id, reason: p.value }, "Draft discarded"],
            set_cutover: ["/p03/gl/close/action", { close_id: p.id, action: "set_cutover", entry: p.value }, "Cutover entry set"],
        };
        // model_list "ask" actions (e.g. the customer's POD OTP at hand-over,
        // or an MSP resolution note) — the kwarg names the server parameter
        if (p._ml) {
            const { row, method, label, kwarg } = p._ml;
            const res = await this._arCall(
                "/p03/model/action",
                { model: this.state.gl.modelCfg.model, ids: [row.id], method, kwargs: { [kwarg || "otp"]: p.value } },
                label + " ✓"
            );
            if (res.success) {
                this._mlActionResult(res);
                this.loadGlData();
                this.state.gl.mlSelected = null;
                if (this.state.viewMode === "record_view") this.refreshRecordTab();
            }
            return;
        }
        const call = endpoints[p.action];
        if (!call) return;
        const res = await this._arCall(call[0], call[1], call[2]);
        if (res.success) {
            this.loadGlData();
            if (this.state.viewMode === "record_view") this.refreshRecordTab();
        }
    }

    /* ---------------- billable events ---------------- */

    async arEventGenerate(eventId) {
        const res = await this._arCall("/p03/ar/event/generate", { event_id: eventId }, "Processed");
        if (res.success) this.loadGlData();
    }

    async arEventProcessAll() {
        const res = await this._arCall("/p03/ar/event/process-all", {}, "Batch processed");
        if (res.success) this.loadGlData();
    }

    /* ---------------- receipts ---------------- */

    arOpenReceiptForm() {
        this.state.gl.receiptForm = {
            customer_id: null,
            amount: null,
            payment_method_id: null,
            reference: "",
            branch_id: null,
            nid: "",
        };
    }

    arReceiptFormSet(field, value) {
        this.state.gl.receiptForm[field] = value;
    }

    async arReceiptCreate() {
        const form = this.state.gl.receiptForm;
        if (!form.customer_id || !form.amount || !form.payment_method_id) {
            this.showToast(this.t('Customer, amount and payment method are required'));
            return;
        }
        const res = await this._arCall("/p03/ar/receipt/create", { ...form }, "Receipt captured (draft)");
        if (res.success) {
            this.state.gl.receiptForm = null;
            this.loadGlData();
        }
    }

    async arReceiptConfirm(receiptId) {
        const res = await this._arCall("/p03/ar/receipt/confirm", { receipt_id: receiptId }, "Confirmed — GL posted");
        if (res.success) this.loadGlData();
    }

    /* ---------------- matching & allocation ---------------- */

    async arAutoMatch() {
        try {
            const res = await this.rpc("/p03/ar/match", {});
            this.state.gl.matchProposals = res.proposals;
            this.state.gl.data.exceptions = res.exceptions;
            this.showToast(`${res.proposals.length} proposal(s) scored · ${res.exceptions.length} exception(s)`);
        } catch (e) {
            this.showToast(this.t('Auto-match failed'));
        }
    }

    async arApplyProposal(p) {
        const res = await this._arCall("/p03/ar/allocation/create", {
            receipt_id: p.receipt_id,
            invoice_id: p.invoice_id,
            amount: p.amount,
        }, `Allocated ৳${p.amount.toFixed(2)} (score ${p.score})`);
        if (res.success) this.loadGlData();
    }

    arAllocSet(field, value) {
        // ids arrive as strings — parsed here, never with parseInt in the template
        this.state.gl.allocPick[field] =
            field === "amount" ? value : value ? parseInt(value, 10) : null;
    }

    async arAllocManual() {
        const pick = this.state.gl.allocPick;
        if (!pick.receipt_id || !pick.invoice_id || !pick.amount) {
            this.showToast(this.t('Pick a receipt, an invoice and an amount'));
            return;
        }
        const res = await this._arCall("/p03/ar/allocation/create", { ...pick }, "Allocated");
        if (res.success) {
            this.state.gl.allocPick = { receipt_id: null, invoice_id: null, amount: null };
            this.loadGlData();
        }
    }

    /* ---------------- credit control ---------------- */

    arProfileNew() {
        // the customer comes from the picker's state (P03 picker standard);
        // a short list is still a dropdown, read by its id
        const sel = document.getElementById("ar-credit-customer");
        const picked = this.state.gl.creditCustomer;
        const customerId = picked ? parseInt(picked, 10) : sel ? parseInt(sel.value, 10) : null;
        if (!customerId) {
            this.showToast(this.t('Pick a customer first'));
            return;
        }
        return this.arProfileSave(
            { customer_id: customerId, limit: 0, terms: 30, hold: false },
            "limit",
            0
        );
    }

    arStmtCustomerSet(value) {
        this.state.gl.stmtCustomer = value ? parseInt(value, 10) : null;
    }

    async arProfileSave(row, field, value) {
        const res = await this._arCall("/p03/ar/credit-profile/save", {
            customer_id: row.customer_id,
            credit_limit: field === "limit" ? value : row.limit,
            terms_days: field === "terms" ? value : row.terms,
            hold: field === "hold" ? value : row.hold,
            hold_reason: row.hold_reason || "",
        }, "Credit profile saved");
        if (res.success) this.loadGlData();
    }

    /* ---------------- dunning & disputes ---------------- */

    async arRunDunning() {
        const res = await this._arCall("/p03/ar/dunning/run", {}, "Dunning ladder run");
        if (res.success) this.loadGlData();
    }

    async arDisputeCreate(invoiceId, amount, reason) {
        if (!invoiceId || !amount) {
            this.showToast(this.t('Disputed amount is required'));
            return;
        }
        const res = await this._arCall("/p03/ar/dispute/create", {
            invoice_id: invoiceId, amount, reason: reason || "",
        }, "Dispute opened — dunning suspends on the disputed amount");
        if (res.success) this.loadGlData();
    }

    /* ---------------- ageing ---------------- */

    async arCaptureSnapshot() {
        const res = await this._arCall("/p03/ar/aging/capture", {
            as_of: this.state.gl.asOfDate,
        }, "Snapshot captured — immutable from now");
        if (res.success) this.loadGlData();
    }

    async arAgingSelectSnapshot(snapshotId) {
        const gl = this.state.gl;
        gl.snapDetail = { loading: true };
        try {
            const res = await this.rpc("/p03/ar/aging/snapshot", { snapshot_id: snapshotId });
            gl.snapDetail = res;
        } catch (e) {
            gl.snapDetail = { snapshot: null, rows: [] };
        }
    }

    /* ---------------- credit notes ---------------- */

    arOpenNoteForm(invoiceId) {
        this.state.gl.arNoteForm = { invoice_id: invoiceId, amount: null, reason: "goodwill" };
    }

    arNoteFormSet(field, value) {
        this.state.gl.arNoteForm[field] = value;
    }

    async arCreateNote() {
        const form = this.state.gl.arNoteForm;
        if (!form.amount) {
            this.showToast(this.t('Credit amount is required'));
            return;
        }
        const res = await this._arCall("/p03/ar/credit-note/create", { ...form }, "Credit note created");
        if (res.success) {
            this.state.gl.arNoteForm = null;
            this.loadGlData();
        }
    }

    async arIssueNote(noteId) {
        const res = await this._arCall("/p03/ar/credit-note/issue", { note_id: noteId }, "Issued & applied");
        if (res.success) this.loadGlData();
    }

    /* ---------------- payment links ---------------- */

    async arCreateLink(invoiceId) {
        const res = await this._arCall("/p03/ar/payment-link/create", { invoice_id: invoiceId }, "Single-use link generated (gateway = porting phase)");
        if (res.success) this.loadGlData();
    }

    /* ---------------- consolidated bills ---------------- */

    async arConsolidatedGenerate(customerId) {
        const today = new Date();
        const start = new Date(today.getFullYear(), today.getMonth(), 1).toISOString().slice(0, 10);
        const res = await this._arCall("/p03/ar/consolidated/generate", {
            customer_id: customerId,
            period_start: start,
            period_end: today.toISOString().slice(0, 10),
        }, "Consolidated bill generated");
        if (res.success) this.loadGlData();
    }

    async arConsolidatedSend(billId) {
        const res = await this._arCall("/p03/ar/consolidated/send", { bill_id: billId }, "Marked sent");
        if (res.success) this.loadGlData();
    }

    /* ---------------- statements ---------------- */

    async arRunStatement() {
        const gl = this.state.gl;
        if (!gl.stmtCustomer) {
            this.showToast(this.t('Pick a customer'));
            return;
        }
        try {
            const res = await this.rpc("/p03/ar/statement", {
                customer_id: gl.stmtCustomer,
                date_from: gl.arFrom,
                date_to: gl.arTo,
            });
            gl.data = { statement: res.statement };
        } catch (e) {
            this.showToast(this.t('Statement run failed'));
        }
    }

    /* Resolve a cross-navigation term to a real module/screen — no dead
       hardcoded targets. */
    /* Where a cross link leads: {module, screen} or null. "M02 Field Dispatch
     * Handoff" names its module first; it was matched as one whole phrase
     * against titles and screen names, so 237 of the estate's cross links
     * answered "No module matches" (2026-11-12). The module opens; a screen of
     * it opens too when every word of the rest of the phrase names that
     * screen. A phrase that names no module ("P04 client portal", "All
     * modules consume the engine") is a description, not a link. */
    resolveCross(term) {
        const text = String(term || "").trim();
        const named = text.match(/^(M\d\d)\b\s*(.*)$/i);
        const target = named && P03_MODULES[named[1].toUpperCase()];
        if (target) {
            const wordsOf = (s) => String(s || "").toLowerCase().split(/[^a-z0-9]+/).filter(Boolean);
            // whole words: "work" must not match inside "rework"
            const covers = (name, words) => words.every((w) => name.some((n) => n.startsWith(w)));
            const words = wordsOf(named[2]).filter((w) => w.length > 2);
            let screen = null;
            // a phrase that only names the module ("M37 Catalogue", "M01
            // Service Orders") opens the module page
            const moduleName = wordsOf(target.en + " " + target.title);
            if (words.length >= 2 && !covers(moduleName, words)) {
                // a link never opens a blank form; the SCREEN's own name must
                // say it (not its group's); and only an unambiguous phrase of
                // two words or more picks a screen ("M22 Training" opened the
                // training BUDGET; "M53 Commissions" unsourced commissions)
                const hits = target.groups
                    .flatMap((g) => g.screens)
                    .filter((sc) => sc.t !== "f" && covers(wordsOf(sc.en), words));
                if (hits.length === 1) screen = hits[0].id;
            }
            return { module: named[1].toUpperCase(), screen };
        }
        const q = text.toLowerCase();
        if (!q) return null;
        const mod = Object.values(P03_MODULES).find((m) =>
            m.title.toLowerCase().includes(q) || m.en.toLowerCase().includes(q) ||
            m.area.toLowerCase() === q);
        if (mod) return { module: mod.code, screen: null };
        for (const m of Object.values(P03_MODULES)) {
            for (const g of m.groups) {
                for (const sc of g.screens) {
                    if (sc.en.toLowerCase().includes(q) || g.en.toLowerCase().includes(q)) {
                        return { module: m.code, screen: sc.id };
                    }
                }
            }
        }
        return null;
    }

    openCross(term) {
        const to = this.resolveCross(term);
        if (!to) {
            this.showToast(this.t("This is a reference, not a screen of the workspace."));
            return null;
        }
        const opened = this.openModule(to.module);
        return to.screen ? this.openScreen(to.screen) : opened;
    }

    /* Open the P03 Report Center (A10/A11) for the report library. */
    /* A built-in report chip: opens the in-workspace screen that already
     * renders this report's data (M19/M20 routed); honest toast otherwise —
     * NEVER a doAction that leaves the workspace shell. */
    openReport(reportName, mid = this.state.activeModuleId) {
        const route = P03_REPORT_ROUTES[`${mid}:${reportName}`];
        if (route && (P03_DATA_SCREENS[route] || P03_LIVE_SCREENS[route])) {
            this.openScreen(route);
            return;
        }
        this.showToast(this.tf("Report '{name}' arrives with the workspace phase of its module", { name: reportName }));
    }

    openFregReport(reportName) {
        this.openReport(reportName, this.state.activeFreg ? this.state.activeFreg.mid : this.state.activeModuleId);
    }

    /* The header "▤ Reports" chip: scroll to the Built-in Reports card. */
    scrollToBuiltinReports() {
        const el = document.getElementById("builtin-reports");
        if (el) el.scrollIntoView({ behavior: "smooth", block: "center" });
    }

    /* Receipts screen: live tender mix (Payment Method Mix report data). */
    get glReceiptMethodMix() {
        const gl = this.state.gl;
        if (!gl || gl.kind !== "ar_receipts" || !gl.data) return [];
        const mix = {};
        for (const r of gl.data.rows) {
            if (r.state === "reversed" || r.state === "discarded") continue;
            const key = r.method || "—";
            const slot = mix[key] || (mix[key] = { method: key, count: 0, amount: 0 });
            slot.count += 1;
            slot.amount += r.amount || 0;
        }
        return Object.values(mix).sort((a, b) => b.amount - a.amount);
    }

    openReportCenter() {
        this.actionService.doAction("cd_p03_portal.action_p03_report_center");
    }

    async loadRecentOrders() {
        try {
            const res = await this.rpc("/p03/orders/list", { limit: 25 });
            if (res && res.orders) this.state.recentOrders = res.orders;
        } catch (e) {
            console.warn("Could not fetch /p03/orders/list:", e);
        }
    }

    /* --- Real chart getters (from /p03/stats) --- */
    get sparkSvg1() {
        return markup(fxSparkSvg(this.state.stats?.trend?.values, CHART_VARS[0]));
    }
    get sparkSvg2() { return ""; }
    get sparkSvg3() { return ""; }
    get sparkSvg4() { return ""; }
    get sparkSvg5() { return ""; }
    get sparkSvg6() { return ""; }

    get revenueLineSvg() {
        const t = this.state.stats?.trend;
        if (!t) return markup('<div class="chart-empty">Loading live data…</div>');
        if (!t.values.some((v) => v)) {
            return markup('<div class="chart-empty">No service orders recorded yet — the 12-month trend appears once intake data exists.</div>');
        }
        return markup(fxLineSvg(t.labels, t.values));
    }

    get channelLegend() {
        const mix = this.state.stats?.channel_mix || {};
        return Object.entries(mix).map(([k, v], i) => ({
            label: SERVICE_TYPE_LABELS[k] || k,
            value: v,
            color: `var(--chart-${(i % 8) + 1})`,
        }));
    }

    get channelDonutSvg() {
        const mix = this.state.stats?.channel_mix;
        if (!mix) return markup('<div class="chart-empty">Loading live data…</div>');
        const data = Object.entries(mix).map(([k, v]) => ({ v }));
        const total = Object.values(mix).reduce((a, b) => a + b, 0);
        if (!total) {
            return markup('<div class="chart-empty">No intake in the last 30 days — the channel mix appears with the first order.</div>');
        }
        return markup(fxDonutSvg(data, String(total), "orders · 30 days"));
    }

    /* --- Role Center charts (person-aware home) — same live-data policy:
           null series render an explicit empty state, never a fake curve. */
    get rcCharts() {
        const rc = this.state.roleCenter;
        if (!rc) return [];
        const spec = rc.specs && rc.specs[this.state.activeRoleId];
        if (!spec) return [];
        return spec.charts
            .map((id) => ({ id, data: (rc.charts && rc.charts[this.state.activeRoleId] || {})[id] }))
            .filter((c) => c.data !== undefined);
    }

    rcChartTitle(id) {
        return {
            trend: "Service Orders — 12-Month Trend (live)",
            channel: "Intake Channel Mix — Last 30 Days (live)",
            state_mix: "Order Pipeline by State (live)",
            dept_headcount: "People by Department (live)",
        }[id] || id;
    }

    rcChartSvg(id, data) {
        if (id === "trend") {
            if (!data || !data.values) return markup('<div class="chart-empty">Loading live data…</div>');
            if (!data.values.some((v) => v)) {
                return markup('<div class="chart-empty">No service orders recorded yet — the 12-month trend appears once intake data exists.</div>');
            }
            return markup(fxLineSvg(data.labels, data.values));
        }
        if (id === "channel") {
            if (!data) return markup('<div class="chart-empty">Loading live data…</div>');
            const entries = Object.entries(data);
            const total = entries.reduce((a, b) => a + b[1], 0);
            if (!total) return markup('<div class="chart-empty">No intake in the last 30 days — the channel mix appears with the first order.</div>');
            return markup(fxDonutSvg(entries.map(([, v]) => ({ v })), String(total), "orders · 30 days"));
        }
        if (id === "state_mix") {
            const rows = data ? Object.entries(data).map(([k, v]) => ({ label: STATE_LABELS[k] || k, value: v })) : [];
            if (!rows.length) return markup('<div class="chart-empty">No orders in the pipeline yet.</div>');
            return markup(fxBarSvg(rows, "orders"));
        }
        if (id === "dept_headcount") {
            const rows = (data && data.rows) || [];
            if (!rows.length) return markup('<div class="chart-empty">No employee departments configured yet.</div>');
            return markup(fxBarSvg(rows, "people"));
        }
        return markup("");
    }

    rcChartLegend(id, data) {
        if (id !== "channel" || !data) return [];
        return Object.entries(data).map(([k, v], i) => ({
            label: SERVICE_TYPE_LABELS[k] || k,
            value: v,
            color: `var(--chart-${(i % 8) + 1})`,
        }));
    }

    /* --- Financial preview of the intake form (display only; the
           persisted money is backend-computed on fix.estimate) --- */
    get lineSubtotal() {
        return this.state.formData.lines.reduce((sum, ln) => sum + (Number(ln.price) || 0) * (Number(ln.qty) || 0), 0);
    }
    get lineVat() {
        return Math.round(this.lineSubtotal * 0.15);
    }
    get lineGrandTotal() {
        return this.lineSubtotal + this.lineVat;
    }

    /* --- Navigation & Tabstrip Management --- */
    openHome() {
        this.state.viewMode = "home";
        this.state.activeTab = "home";
    }

    /* Team chat: the native Odoo Discuss app, addressed by action xmlid so
     * the link survives any path Odoo's mail module re-asserts on upgrade.
     * Opened in a new tab — never a doAction, which would swap the D365
     * shell away. */
    openChat() {
        window.open("/odoo/action-mail.action_discuss", "_blank", "noopener");
        this.showToast(this.t("Team Chat opened in a new tab (Discuss)"));
    }

    openModule(mid) {
        const mod = P03_MODULES[mid] || P03_MODULES.M01;
        this.state.activeModuleId = mid;
        this.state.activeModule = mod;
        this.state.viewMode = "workspace";
        this.state.financeKpis = null;
        this.ensureTab(`mod-${mid}`, `${mid} · ${mod.en}`, mod.icon, "workspace", { mid });
        this.state.megaMenuOpen = false;
        // A08 modules fetch REAL KPI aggregates (metric keys on the kpis);
        // A02 modules have their own service KPI endpoint (same shape);
        // A11 · M25/M26 serve their own KPI payloads.
        if ((mod.kpis || []).some(k => k.m)) {
            const kpiRoute = mid === "M02" ? "/p03/field/kpis"
                : (mid === "M31" ? "/p03/workshop/kpis"
                : (mid === "M03" ? "/p03/logistics/kpis"
                : (mid === "M04" ? "/p03/branch/kpis"
                : (mid === "M05" ? "/p03/msp/kpis"
                : (mid === "M06" ? "/p03/data/kpis"
                : (mid === "M29" ? "/p03/security/kpis"
                : (mid === "M28" ? "/p03/platform/kpis"
                : (mid === "M62" ? "/p03/dataops/kpis"
                : (mid === "M63" ? "/p03/workflow/kpis"
                : (mid === "M25" ? "/p03/bi/kpis"
                : (mid === "M26" ? "/p03/ml/kpis"
                : (mod.area === "A12" ? "/p03/platform/kpis"
                : (mod.area === "A10" ? "/p03/grc/kpis"
                : (mod.area === "A05" ? "/p03/circular/kpis"
                : (mod.area === "A09" ? "/p03/people/kpis"
                : (mod.area === "A07" ? "/p03/asset/kpis"
                : (mod.area === "A06" ? "/p03/supply/kpis"
                : (mod.area === "A02" ? "/p03/service/kpis" : "/p03/finance/kpis"))))))))))))))))));
            this.rpc(kpiRoute, { module: mid })
                .then((res) => {
                    if (this.state.activeModuleId === mid && res && res[mid]) {
                        this.state.financeKpis = res[mid];
                    }
                })
                .catch(() => { /* KPIs stay placeholder "—" on failure */ });
        }
    }

    openFreg(mid, fnIndex) {
        const mod = P03_MODULES[mid] || P03_MODULES.M01;
        const sub = (mod.freg && mod.freg.sub[fnIndex]) || ["1", "General Capability", 8];
        // A sub-module may declare what actually implements it:
        //   ['6', 'Kits & Bundles', 4, { model, screens, reports, forms }]
        // Without that 4th element this panel used to borrow the MODULE's
        // first six screens — identical for every sub-module, so sub-module 6
        // listed Brand and Typed Taxonomy and nothing about kits.
        const map = sub[3] || null;

        const all = [];
        mod.groups.forEach(g => {
            g.screens.forEach(s => all.push({ ...s, groupEn: g.en }));
        });
        // Report screens are declared in SCREENS and reached through the
        // module's report chips, not its nav groups - resolve them there too,
        // or a mapped report silently drops out of the panel.
        const resolve = (id) => {
            const nav = all.find(s => s.id === id);
            if (nav) return nav;
            const cfg = P03_DATA_SCREENS[id];
            return cfg ? { id, en: cfg.title || id, bn: cfg.title_bn || cfg.bn, t: "r", groupEn: "Reports" } : null;
        };
        const screens = map && map.screens ? map.screens.map(resolve).filter(Boolean) : [];

        // The page's "+ New", form chips and report chips all resolve against
        // the ACTIVE module. A Function Register tab restored after another
        // module was opened kept that other module's id, so its button and
        // chips belonged to the wrong module.
        this.state.activeModuleId = mid;
        this.state.activeModule = mod;

        const panels = this.fregPanels(mid, mod, map);
        this.state.activeFreg = {
            create: this.fregCreate(mid, map),
            mid,
            fnIndex,
            subModuleNo: sub[0],
            subModuleTitle: sub[1],
            functionCount: sub[2],
            module: mod,
            model: (map && map.model) || null,
            cols: (map && map.cols) || [],
            sliced: !!(map && map.domain && map.domain.length),
            // a sub-module with no record of its own (domain events are
            // counted, not listed) is fed by one of the module's reports
            report: (map && !map.model && map.report) || null,
            reportTitle: "",
            mapped: !!map,
            screens,
            reports: panels.reports,
            forms: panels.forms,
            loading: !!(map && (map.model || map.report)),
            gridData: { cols: [], rows: [] }
        };
        this.state.viewMode = "freg";
        this.ensureTab(`freg-${mid}-${fnIndex}`, `⌘ ${sub[1]}`, "⌘", "freg", { mid, fnIndex });
        if (map && map.model) this.loadFregRecords(map);
        else if (map && map.report) this.loadFregReport(mid, map.report);
    }

    /* The two panels of a sub-module page. A mapping that names its reports
     * and forms is taken as written (an empty list included). One that names
     * none used to show two empty panels on 400+ pages although the module
     * declares the chips: it now lists the module's own chips that PROVABLY
     * belong to the sub-module - a report whose screen is one of its screens,
     * a form bound to its record or to the record of one of its lists.
     * Nothing is guessed from names. */
    fregPanels(mid, mod, map) {
        if (!map) return { reports: [], forms: [] };
        const ids = map.screens || [];
        const models = new Set(
            [map.model, ...ids.map((id) => (P03_DATA_SCREENS[id] || {}).model)].filter(Boolean)
        );
        const chips = P03_FORM_CHIPS || {};
        const reports = map.reports || (mod.reports || []).filter(
            (name) => ids.includes(P03_REPORT_ROUTES[`${mid}:${name}`])
        );
        const forms = map.forms || (mod.forms || []).filter((name) => {
            const cfg = P03_DATA_SCREENS[chips[`${mid}:${name}`]];
            return !!(cfg && cfg.kind === "model_form" && models.has(cfg.model));
        });
        return { reports, forms };
    }

    /* A report-fed sub-module: the same rows its report screen shows. */
    async loadFregReport(mid, report) {
        const fr = this.state.activeFreg;
        try {
            const res = await this.rpc("/p03/model/report", { module: mid, report, params: {} });
            if (!this.state.activeFreg || this.state.activeFreg !== fr) return;
            if (!res || res.error) {
                fr.gridData = { cols: [], rows: [], error: (res && res.error) || "unavailable" };
            } else {
                const cols = res.cols || [];
                const labels = res.labels || {};
                fr.reportTitle = res.title || "";
                fr.gridData = {
                    cols: cols.map((c) => labels[c] || c),
                    rows: (res.rows || []).map((r) => cols.map((c) => {
                        const v = r[c];
                        if (typeof v === "boolean") return v ? "✓" : "✗";
                        return v === null || v === undefined || v === "" ? "—" : v;
                    })),
                    total: (res.rows || []).length,
                };
            }
        } catch (e) {
            fr.gridData = { cols: [], rows: [], error: this.t("Could not load records") };
        }
        fr.loading = false;
        this.render(true);
    }

    /* What the "+ New" of a sub-module page captures: the sub-module's OWN
     * record. The page used to carry the module's one create button whatever
     * the sub-module was, so M01 "Estimate & Customer Approval Loop" (records:
     * fix.estimate) offered "+ New Service Order" - 358 of the 603 sub-module
     * pages had a form of their own and showed the module's (2026-11-12).
     *   { module: true }   its record IS the module's: the module's button
     *   { screen, label }  its own in-workspace form
     *   null               nothing is captured here - its own lists refuse
     *                      "+ New" (a workflow elsewhere makes the record) or
     *                      the module has no form for it: no button, as on
     *                      those lists */
    fregCreate(mid, map) {
        const creatable = (id) => {
            const cfg = id && P03_DATA_SCREENS[id];
            return !!(cfg && cfg.kind === "model_form" && cfg.create !== false);
        };
        // the mapping may say so itself: `create: false` for a page that only
        // works on existing records (a slice of the module's list: holds,
        // delivered orders, the WIP board), `create: '<form screen>'` to name
        // the form
        // A record created from a filtered page (M63 "Scheduled & Event Jobs":
        // engine = airflow) starts with that filter filled in, so it shows on
        // the page it was made from. Only a plain `field = value` clause on a
        // field the form shows and lets the user type; the user can still
        // change it, and the server validates the save as usual.
        const presetsFor = (cfg) => {
            if (!map || !map.domain || !cfg || cfg.model !== map.model) return null;
            const editable = new Set();
            for (const section of cfg.sections || []) {
                for (const field of section.fields || []) {
                    if (!field.readonly) editable.add(field.name);
                }
            }
            const presets = {};
            for (const clause of map.domain) {
                if (!Array.isArray(clause) || clause.length !== 3 || clause[1] !== "=") continue;
                const [name, , value] = clause;
                const plain = ["string", "number", "boolean"].includes(typeof value);
                if (plain && editable.has(name)) presets[name] = value;
            }
            return Object.keys(presets).length ? presets : null;
        };
        // `newLabel` on a form is the button's own wording ("Place Order on
        // Hold"): shown as written, not as "+ New <form title>"
        const offer = (id) => {
            const cfg = P03_DATA_SCREENS[id];
            const out = cfg.newLabel
                ? { screen: id, label: cfg.newLabel, verbatim: true }
                : { screen: id, label: cfg.title || id };
            // `createLabel` on the mapping: the page's own wording when the
            // form belongs to another module ("+ New Seller Agreement" on
            // M12, which opens M08's contract form) (2026-11-19)
            if (map && map.createLabel) {
                out.label = map.createLabel;
                out.verbatim = true;
            }
            const presets = presetsFor(cfg);
            if (presets) out.presets = presets;
            return out;
        };
        if (map && map.create === false) return null;
        // `create: 'module'`: the page captures the module's own record
        // although its grid lists another model - M19 "Journals" lists the
        // journal register and captures through the journal-entry editor,
        // which is the module's button and no model_form (2026-11-13)
        if (map && map.create === "module") return P03_MODULE_CREATE[mid] ? { module: true } : null;
        // a named form is taken as written - also on a report-fed page: M25
        // "Standard Report Library" lists computed packs and captures the
        // schedule that sends one (2026-11-13)
        if (map && typeof map.create === "string") {
            return creatable(map.create) ? offer(map.create) : null;
        }
        // a page fed by a computed report has no record of its own to create
        if (map && map.report && !map.model) return null;
        const moduleCreate = P03_MODULE_CREATE[mid];
        const moduleModel = moduleCreate ? moduleCreate.model : (mid === "M01" ? "fix.service.order" : null);
        if (!map || !map.model || map.model === moduleModel) {
            // the module's own record: the module's button - or none, when the
            // module declares no create surface
            return moduleModel ? { module: true } : null;
        }
        const chips = P03_FORM_CHIPS || {};
        const byScreen = chips[`${mid}:__by_screen__`] || {};
        const byModel = chips[`${mid}:__by_model__`] || {};
        const lists = (map.screens || [])
            .map((id) => ({ id, cfg: P03_DATA_SCREENS[id] }))
            .filter((s) => s.cfg && s.cfg.kind === "model_list" && s.cfg.model === map.model);
        const creating = lists.filter((s) => s.cfg.create !== false);
        if (lists.length && !creating.length) return null;
        // the form its own list opens (a screen override first, as "+ New" there)
        const screen = [...creating.map((s) => byScreen[s.id]), byModel[map.model]].find(
            (id) => creatable(id) && P03_DATA_SCREENS[id].model === map.model
        );
        return screen ? offer(screen) : null;
    }

    get fregNewLabel() {
        const create = this.state.activeFreg && this.state.activeFreg.create;
        if (!create) return "";
        if (create.module) return this.newButtonLabel;
        const title = this.t(create.label);
        if (create.verbatim) return `+ ${title}`;
        return /^new\s/i.test(create.label) ? `+ ${title}` : `${this.t("+ New")} ${title}`;
    }

    onFregNew() {
        const fr = this.state.activeFreg;
        const create = fr && fr.create;
        if (!create) return;
        if (create.module) {
            this.onModuleNew();
            return;
        }
        const base = P03_DATA_SCREENS[create.screen];
        const cfg = create.presets ? { ...base, presets: create.presets } : base;
        this.openFormScreen(
            create.screen,
            { sc: { en: cfg.title || create.label, t: "f" }, m: { title: (fr.module && fr.module.title) || "" } },
            cfg
        );
    }

    /* The sub-module's OWN live records, from the same whitelisted endpoint
     * every other live screen uses. The table this replaces was built by
     * generateGridData(), whose every return path ended `rows: []` — it chose
     * column headers by keyword and never carried data, in any module. */
    async loadFregRecords(map) {
        const fr = this.state.activeFreg;
        try {
            const res = await this.rpc("/p03/model/records", {
                model: map.model,
                cols: map.cols || [],
                // a sub-module is often a SLICE of a shared model (holds,
                // rework, escalations) - the same safe domain list screens use
                domain: map.domain || [],
                lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
            });
            if (!this.state.activeFreg || this.state.activeFreg !== fr) return;
            if (!res || res.error) {
                fr.gridData = { cols: [], rows: [], error: (res && res.error) || "unavailable" };
            } else {
                const labels = res.labels || {};
                const cols = (res.rows && res.rows.length)
                    ? Object.keys(res.rows[0]).filter(k => k !== "id")
                    : (map.cols || []);
                fr.gridData = {
                    cols: cols.map(c => labels[c] || c),
                    rows: (res.rows || []).map(r => {
                        const row = cols.map(c => {
                            const v = r[c];
                            // a boolean shows its verdict, as the lists do
                            // (mlCell): "Active: true" leaked the literal, and
                            // false read "—" like a value nobody recorded
                            if (typeof v === "boolean") return v ? "✓" : "✗";
                            if (v === null || v === undefined || v === "") return "—";
                            if (typeof v === "object") return v.label || v.name || v.key || "—";
                            return v;
                        });
                        // the record id rides as a non-enumerated property so
                        // the grid still renders only cells, exactly as the
                        // order grids carry `row.orderId`
                        Object.defineProperty(row, "recId", { value: r.id, enumerable: false });
                        return row;
                    }),
                    total: res.total || (res.rows || []).length,
                };
            }
        } catch (e) {
            fr.gridData = { cols: [], rows: [], error: this.t("Could not load records") };
        }
        fr.loading = false;
        this.render(true);
    }

    openScreen(screenId, customGroupEn) {
        let hit = null;
        for (const mid in P03_MODULES) {
            const m = P03_MODULES[mid];
            for (const g of m.groups) {
                for (const sc of g.screens) {
                    if (sc.id === screenId) {
                        hit = { mid, m, g, sc };
                        break;
                    }
                }
                if (hit) break;
            }
            if (hit) break;
        }

        if (!hit) {
            const mod = this.state.activeModule;
            // Non-registry screens (report/form routes like M33-rpt-growth)
            // must NOT inherit the module's FIRST screen's title — that made
            // every built-in report render as "Party Directory" (user PDF,
            // audit D14). Synthesize the hit from the data-screen config.
            const ds = P03_DATA_SCREENS[screenId];
            const fallbackSc = ds
                ? { id: screenId, en: ds.title || ds.report || screenId, bn: ds.title_bn || ds.title || ds.report || screenId, t: ds.kind === "model_form" ? "f" : "r" }
                : mod.groups[0].screens[0];
            hit = { mid: this.state.activeModuleId, m: mod, g: mod.groups[0], sc: fallbackSc };
        }

        // In-workspace D365 screens (M19 GL pilot): render INSIDE the shell
        // from live /p03/gl/* data — checked BEFORE the live-model dispatch
        // so these screens never leave the workspace for a stock Odoo view.
        const dataScreen = P03_DATA_SCREENS[screenId];
        if (dataScreen) {
            // D365 in-workspace record forms (user directive 2026-10-27):
            // schema-driven form screens render inside the shell, never as
            // an Odoo dialog.
            if (dataScreen.kind === "model_form") {
                this.openFormScreen(screenId, hit, dataScreen);
                return;
            }
            this.openGlScreen(screenId, hit, dataScreen);
            return;
        }

        // Live surfaces (A08 finance): screens backed by real Odoo models
        // open the actual list (or form, for type-f screens) view instead of
        // the empty placeholder grid.
        const liveModel = P03_LIVE_SCREENS[screenId];
        if (liveModel) {
            const isForm = hit.sc.t === "f";
            this.actionService.doAction({
                type: "ir.actions.act_window",
                name: hit.sc.en,
                res_model: liveModel,
                views: isForm ? [[false, "form"]] : [[false, "list"], [false, "form"]],
                target: "current",
            });
            return;
        }

        // A08 finance screens are ONLY ever live data screens: one without a
        // data screen shows an honest "not built" state, never the generic
        // service-order grid (repair filters, order rows) other areas use.
        // The same honesty applies to ANY unregistered dashboard (t:'d') or
        // calculator (t:'c') screen: code reached here only when no live or
        // data surface is registered, so the old behavior — silently falling
        // through to console mode and rendering the M02 dispatch console —
        // showed the WRONG module's content. Render "not built" instead.
        if (hit.m.area === "A08" || hit.sc.t === "d" || hit.sc.t === "c") {
            this.state.activeScreen = {
                id: hit.sc.id, en: hit.sc.en, bn: hit.sc.bn, t: hit.sc.t, mid: hit.mid,
                moduleTitle: hit.m.title, groupTitle: customGroupEn || hit.g.en,
                notBuilt: true, gridData: { cols: [], rows: [] },
            };
            this.state.filteredGridRows = [];
            this.state.viewMode = "screen";
            this.ensureTab(`screen-${hit.sc.id}`, `◌ ${hit.sc.en}`, "◌", "screen", { screenId: hit.sc.id });
            return;
        }

        const glyph = hit.sc.t === "g" ? "⛁" : hit.sc.t === "f" ? "▤" : hit.sc.t === "d" ? "▦" : hit.sc.t === "c" ? "⌘" : "◈";
        const grid = generateGridData(hit.sc.id, hit.g.en, hit.m.en);

        // Order-like screens surface the REAL recent orders (amounts from
        // the order's latest estimate; null until one exists). The order id
        // rides as a non-enumerated property — the grid renders only cells.
        if (/order|all|intake|wip/i.test(hit.sc.id) && this.state.recentOrders.length > 0) {
            grid.rows = this.state.recentOrders.map(o => {
                const row = [
                    o.name,
                    o.customer_id ? o.customer_id[1] : "—",
                    o.device_id ? o.device_id[1] : "—",
                    o.branch_id ? o.branch_id[1] : "—",
                    o.technician_id ? o.technician_id[1] : "Unassigned",
                    this.stateLabel(o.state),
                    o.sla_resolution_deadline ? o.sla_resolution_deadline.slice(0, 10) : "—",
                    fmtBDT(o.grand_total),
                    fmtBDT(o.vat_amount)
                ];
                row.orderId = o.id;
                return row;
            });
        }

        this.state.activeScreen = {
            id: hit.sc.id,
            en: hit.sc.en,
            bn: hit.sc.bn,
            t: hit.sc.t,
            mid: hit.mid,
            moduleTitle: hit.m.title,
            groupTitle: customGroupEn || hit.g.en,
            gridData: grid
        };
        this.state.filteredGridRows = [...grid.rows];
        // Type-f screens render as the grid view (no separate form template
        // exists in the workspace canvas) — live ones opened a real Odoo
        // form above; the rest show the honest empty state.
        this.state.viewMode = hit.sc.t === "d" || hit.sc.t === "c" ? "console" : "screen";
        this.ensureTab(`screen-${hit.sc.id}`, `${glyph} ${hit.sc.en}`, glyph, this.state.viewMode, { screenId: hit.sc.id });
    }

    /* Open a record from the SUB-MODULE records grid.
     *
     * Not `openRecord` - that one is hard-wired to service orders
     * (`/p03/order/get`), so clicking a kit, a rate card or a referral there
     * sent its NAME as an order id and raised "Oops! Something went wrong"
     * (reported 2026-11-01 with a screenshot of M37 / Kits & Bundles).
     *
     * Routes through the module's declared form for the sub-module's model,
     * which is the same path a normal list row takes. */
    async openFregRecord(row) {
        const fr = this.state.activeFreg;
        if (!fr) return;
        if (!fr.model) {
            // a report row is a total, not a record: its report screen is the detail
            if (fr.report && fr.screens && fr.screens[0]) this.openScreen(fr.screens[0].id);
            return;
        }
        const recId = (row && row.recId) || null;
        const ids = (fr.screens || []).map((s) => s.id);
        const cfgOf = (id) => P03_DATA_SCREENS[id] || {};
        // The screen that holds THIS record, not just the sub-module's first
        // one (which may be a console or a report): a list whose rows open a
        // form of their own (FORM_CHIPS __by_screen__), else the model's list.
        const byScreen = (P03_FORM_CHIPS || {})[`${fr.mid}:__by_screen__`] || {};
        const rowForm = (id) => {
            const form = byScreen[id] && P03_DATA_SCREENS[byScreen[id]];
            return form && form.kind === "model_form" && form.model === fr.model ? byScreen[id] : null;
        };
        const formHost = ids.find((id) => rowForm(id)) || null;
        const listId = ids.find((id) => cfgOf(id).kind === "model_list" && cfgOf(id).model === fr.model) || null;
        const target = formHost || listId || ids[0] || null;
        if (target) this.openScreen(target);
        if (!recId) return;
        if (formHost) {
            const formId = rowForm(formHost);
            this.openFormScreen(
                formId,
                this.state.activeScreen ? { sc: this.state.activeScreen, m: { title: (fr.module && fr.module.title) || "" } } : null,
                { ...P03_DATA_SCREENS[formId], recordId: recId }
            );
            return;
        }
        // a service order opens as it does from every order list: the order
        // record (stepper, estimates, actions), not a second copy of the
        // intake form
        if (fr.model === "fix.service.order") {
            this.openRecord(recId);
            return;
        }
        if (this.openModuleFormForModel(fr.model, recId)) return;
        // No in-workspace form: the record pane. It renders the ROW, and was
        // opened without one - every value read "—" under the heading
        // "#undefined" (2026-11-12: fault codes, diagnostic nodes, SLA
        // policies and every other sub-module record that has no form).
        const cols = (listId && cfgOf(listId).cols) || fr.cols || [];
        let full = null;
        try {
            const res = await this.rpc("/p03/model/records", {
                model: fr.model,
                cols,
                domain: [["id", "=", recId]],
                lang: this.state.lang === "bn" ? "bn_BD" : "en_US",
            });
            full = (res && !res.error && res.rows && res.rows[0]) || null;
        } catch (e) {
            full = null;
        }
        if (!full) {
            this.showToast(this.t("Could not load the record"));
            return;
        }
        this.openRecordTab({
            kind: "model_record",
            id: recId,
            icon: (this.state.activeModule && this.state.activeModule.icon) || "▤",
            title: String((row && row[0]) || full.name || ("#" + recId)),
            subtitle: fr.model,
            screenId: target,
            moduleId: this.state.activeModuleId,
            row: full,
        });
    }

    /* --- Master-detail record: REAL backend fetch --- */
    async openRecord(orderRow) {
        const orderId = orderRow && orderRow.id ? orderRow.id : orderRow;
        const tabId = `rec-${orderId}`;
        this.ensureTab(tabId, "▤ …", "▤", "record", { orderId });
        const tab = this.state.openTabs.find(t => t.id === tabId);
        this.state.viewMode = "record";
        this.state.activeRecord = null; // loading state
        try {
            const res = await this.rpc("/p03/order/get", { order_id: orderId });
            if (!res || !res.success) {
                this.showToast(res?.error || "Order not found");
                return;
            }
            const o = res.order;
            this.state.activeRecord = {
                id: o.name,
                order_id: o.id,
                name: o.name,
                customer_name: o.customer_name,
                customer_phone: o.customer_phone,
                device_name: o.device_name,
                serial_number: o.serial_number,
                branch_name: o.branch_name,
                technician: o.technician || "Unassigned",
                priority: (o.priority || "normal").toUpperCase(),
                current_stage: STAGE_OF_STATE[o.state] || 1,
                state: o.state,
                service_type: o.service_type,
                fault_description: o.fault_description,
                total_amount: o.grand_total,
                vat_amount: o.vat_amount,
                taxable_amount: o.grand_total != null && o.vat_amount != null
                    ? o.grand_total - o.vat_amount : null,
                sla_clock: o.sla_resolution_deadline || "",
                company: res.company
            };
            this.state.recordLines = (res.estimate_lines || []).map((l, i) => ({
                id: i,
                desc: l.description,
                type: l.line_type === "labour" ? "Labor" : l.line_type === "part" ? "Part" : "Diagnostic",
                qty: l.quantity,
                price: l.unit_price,
                total: l.line_total,
                status: `Estimate: ${o.estimate_state || "draft"}`
            }));
            this.state.recordAttachments = (res.attachments || []).map((a, i) => ({
                id: i,
                title: a.title,
                type: a.type || "FILE",
                size: a.size_kb ? `${a.size_kb} KB` : "—",
                date: (a.date || "").slice(0, 16).replace("T", " "),
                tag: "Record",
                icon: ATTACH_ICONS[(a.type || "").toLowerCase()] || "📎"
            }));
            this.state.recordAuditTrail = (res.audit_trail || []).map(m => ({
                time: (m.time || "").slice(0, 19).replace("T", " "),
                actor: m.actor,
                event: (m.body || "").replace(/<[^>]+>/g, "").slice(0, 140) || "—",
                state: "",
                ip: ""
            }));
            tab.title = `▤ ${o.name}`;
            // real attachment ids (the order payload numbers them 0..n), so each
            // document can be downloaded
            this.recordAttachmentsLoad(o.id);
        } catch (e) {
            console.error("Failed to load order", e);
            // `t(...)` was not defined here: a failed load (e.g. no access to the
            // order's branch) crashed with "Oops!" instead of saying so
            this.showToast(this.t("Failed to load the order from the backend."));
        }
    }

    openNewForm() {
        const mid = this.state.activeModuleId || "M01";
        const create = P03_MODULE_CREATE[mid];
        if (create && create.screen && P03_DATA_SCREENS[create.screen]) {
            const cfg = P03_DATA_SCREENS[create.screen];
            this.openFormScreen(
                create.screen,
                { sc: { en: cfg.title || create.label, t: "f" }, m: { title: (this.state.activeModule && this.state.activeModule.title) || "" } },
                cfg
            );
            return;
        }
        if (create && create.model) {
            if (this.openModuleFormForModel(create.model)) {
                return;
            }
        }
        if (P03_DATA_SCREENS["M01-form-order"]) {
            const cfg = P03_DATA_SCREENS["M01-form-order"];
            this.openFormScreen(
                "M01-form-order",
                { sc: { en: cfg.title || "New Service Order", t: "f" }, m: { title: "M01 · Service Requests & Orders" } },
                cfg
            );
            return;
        }
        this.state.formData = this.blankForm();
        this.state.formModalOpen = true;
        this.state.modalStep = 1;
    }

    closeModal() {
        this.state.formModalOpen = false;
    }

    setModalStep(step) {
        this.state.modalStep = step;
    }

    /* =================================================================
     * UNIVERSAL RECORD TABS (user directive 2026-10-29).
     *
     * Every record surface — M20 invoices, M19 journal entries, every
     * module's model_list rows — opens the record in its OWN closable tab
     * in the workspace tabstrip instead of expanding a panel below the
     * grid. One engine serves M01–M67:
     *   - smart reuse: reopening a record focuses its existing tab;
     *   - per-tab payload cache: switching back is instant, no refetch;
     *   - cap + eviction: >16 tabs evicts the oldest record tab
     *     (session-tab guidance: a tab bar must stay a map, not a pile).
     * ================================================================= */
    async openRecordTab(desc) {
        const tabId = `rec-${desc.kind}-${desc.id}`;
        const icon = desc.icon || "▤";
        // the tabstrip renders tab.icon in its own slot — the title carries
        // only the record name
        this.ensureTab(tabId, desc.title || String(desc.id), icon, "record_view", desc);
        this.state.viewMode = "record_view";
        const cached = this._recCache[tabId];
        if (cached) {
            this.state.recView = cached;
            return;
        }
        this.state.recView = { ...desc, tabId, loading: true, data: null, error: null };
        try {
            const data = await this._fetchRecordData(desc);
            const error = (data && data.error) || null;
            const view = { ...desc, tabId, loading: false, data: error ? null : data, error };
            this.state.recView = view;
            if (!error) this._recCache[tabId] = view;
        } catch (e) {
            this.state.recView = { ...desc, tabId, loading: false, data: null, error: this.t("Could not load the record") };
        }
    }

    async _fetchRecordData(desc) {
        if (desc.kind === "ar_invoice") {
            return await this.rpc("/p03/ar/invoice", { invoice_id: desc.id });
        }
        if (desc.kind === "journal_entry") {
            return await this.rpc("/p03/gl/je", { move_id: desc.id });
        }
        if (desc.kind === "model_record") {
            // the row is already the server payload; the pane renders its
            // declared columns and the same workflow actions as the grid
            return { row: desc.row || {} };
        }
        return null;
    }

    /* Re-render a record tab after an action (issue, post, approve…) —
     * drops the cache entry and refetches. */
    async refreshRecordTab() {
        const rv = this.state.recView;
        if (!rv || !rv.tabId) return;
        delete this._recCache[rv.tabId];
        const desc = { kind: rv.kind, id: rv.id, title: rv.title, subtitle: rv.subtitle, icon: rv.icon, row: rv.row, screenId: rv.screenId, moduleId: rv.moduleId };
        this.state.recView = { ...desc, tabId: rv.tabId, loading: true };
        const data = await this._fetchRecordData(desc);
        const error = (data && data.error) || null;
        const view = { ...desc, tabId: rv.tabId, loading: false, data: error ? null : data, error };
        this.state.recView = view;
        if (!error) this._recCache[rv.tabId] = view;
        // the source grid must show the new state next time it is opened
        if (this.state.gl && this.state.gl.kind !== "model_form") {
            const stale = Object.keys(this._recCache).filter((k) => k !== rv.tabId);
            stale.forEach((k) => delete this._recCache[k]);
        }
    }

    /* Run a record action, then refresh both the pane and the source grid. */
    async recAction(fn) {
        try {
            await fn();
        } finally {
            await this.refreshRecordTab();
            if (this.state.gl && typeof this.loadGlData === "function" && this.state.gl.screenId) {
                this.loadGlData();
            }
        }
    }

    closeRecordTab() {
        const rv = this.state.recView;
        if (!rv) return;
        this.closeTab(rv.tabId);
    }

    /* Back-link from the record pane to the grid it came from. */
    goBackToScreen() {
        const rv = this.state.recView;
        if (rv && rv.screenId) this.openScreen(rv.screenId);
    }

    /* The declared workflow actions for a model_list row, filtered to the
     * row's current state exactly as the grid action bar does. */
    recActionsFor(row) {
        const gl = this.state.gl;
        const cfg = (gl && gl.modelCfg && gl.modelCfg.actions) || [];
        if (!row) return [];
        const state = this._mlStateKey(row);
        return cfg.filter((a) => !a.states || a.states.includes(state));
    }

    /* /p03/model/records serves a selection as {key, label}; an action's
     * `states` lists keys. Comparing the object hid every state-gated action
     * in the record pane (fix_real 12 Nov: a draft quotation showed none). */
    _mlStateKey(row) {
        const gl = this.state.gl;
        const field = (gl && gl.modelCfg && gl.modelCfg.stateField) || "state";
        const v = row ? row[field] : null;
        return v && typeof v === "object" ? v.key : v;
    }

    /* Why a list command cannot run now ("" when it can): a row action needs
     * a selected row whose state it applies to. Shown as the disabled
     * button's tooltip instead of a click that only says "Select a row". */
    mlActionBlock(act) {
        const gl = this.state.gl;
        const row = gl && gl.mlSelected;
        if (!row) {
            const empty = !(gl && gl.data && gl.data.rows && gl.data.rows.length);
            if (!empty) return this.t("Select a record in the list first");
            return this.t(gl.modelCfg && gl.modelCfg.create !== false
                ? "No record to act on yet: create one with + New first"
                : "No record to act on yet");
        }
        if (act.states && !act.states.includes(this._mlStateKey(row))) {
            return this.t("Not available for a record in this state");
        }
        return "";
    }

    /* [label, value] pairs for the record pane, from the screen's declared
     * columns and the row payload (server labels win). */
    recFieldPairs(row) {
        const gl = this.state.gl;
        if (!row) return [];
        const cfg = gl && gl.modelCfg;
        const cols = (cfg && cfg.cols) || Object.keys(row).filter((k) => k !== "id").slice(0, 24);
        const labels = (gl && gl.data && gl.data.labels) || {};
        return cols.map((c) => [labels[c] || c, this.mlCell(row, c)]);
    }

    ensureTab(tabId, title, icon, mode, payload = {}) {
        // The strip renders `icon` in its own span, so a title that also
        // starts with it would show the glyph twice ("⛁ ⛁ Dedup Rule").
        if (icon && typeof title === "string" && title.startsWith(`${icon} `)) {
            title = title.slice(icon.length + 1);
        }
        const existing = this.state.openTabs.find(t => t.id === tabId);
        if (!existing) {
            this.state.openTabs.push({ id: tabId, title, icon, mode, payload });
            // Cap: evict the OLDEST record tab once past the limit — the
            // tabstrip must stay navigable (home and screens are kept).
            const cap = this._REC_TAB_CAP || 16;
            if (this.state.openTabs.length > cap) {
                const victim = this.state.openTabs.find(
                    (t) => t.mode === "record_view" && t.id !== tabId && t.id !== this.state.activeTab
                );
                if (victim) {
                    this.state.openTabs = this.state.openTabs.filter((t) => t.id !== victim.id);
                    delete this._recCache[victim.id];
                }
            }
        }
        this.state.activeTab = tabId;
    }

    switchTab(tab) {
        this.state.activeTab = tab.id;
        this.state.viewMode = tab.mode;
        if (tab.mode === "workspace" && tab.payload?.mid) {
            this.state.activeModuleId = tab.payload.mid;
            this.state.activeModule = P03_MODULES[tab.payload.mid] || P03_MODULES.M01;
        } else if (tab.mode === "freg" && tab.payload?.mid) {
            this.openFreg(tab.payload.mid, tab.payload.fnIndex);
        } else if (tab.mode === "screen" && tab.payload?.screenId) {
            this.openScreen(tab.payload.screenId);
        } else if (tab.mode === "gl" && tab.payload?.screenId) {
            // record forms restore with their OWN recordId — a per-record tab
            // must never reload into the wrong record
            if (tab.payload.recordId) {
                const dataScreen = P03_DATA_SCREENS[tab.payload.screenId];
                if (dataScreen) {
                    const cached = this._formCache && this._formCache[tab.id];
                    const hit = (cached && cached.hit) || {
                        sc: { en: dataScreen.title || tab.payload.screenId, t: "f" },
                        m: { title: (this.state.activeModule && this.state.activeModule.title) || "" },
                    };
                    this.openFormScreen(tab.payload.screenId, hit, { ...dataScreen, recordId: tab.payload.recordId });
                    return;
                }
            }
            this.openScreen(tab.payload.screenId);
        } else if (tab.mode === "record_view") {
            // restore the cached record payload; refetch only when evicted
            const cached = this._recCache[tab.id];
            if (cached) {
                this.state.viewMode = "record_view";
                this.state.recView = cached;
            } else {
                this.openRecordTab(tab.payload || {});
            }
        } else if (tab.mode === "record" && tab.payload?.orderId) {
            this.openRecord(tab.payload.orderId);
        } else if (tab.mode === "dispatch_console") {
            this.state.viewMode = "dispatch_console";
            this.loadDispatchMap();
        } else if (tab.mode === "branch_console") {
            this.state.viewMode = "branch_console";
            this.loadConsoleData(this.state.selectedBranchId);
        } else if (tab.mode === "workshop_console") {
            this.state.viewMode = "workshop_console";
            this.loadConsoleData(this.state.selectedBranchId);
        }
    }

    closeTab(tabId, ev) {
        if (ev) ev.stopPropagation();
        if (tabId === "home") return; // Keep home tab permanent
        if (this._recCache) delete this._recCache[tabId];
        this.state.openTabs = this.state.openTabs.filter(t => t.id !== tabId);
        if (this.state.activeTab === tabId) {
            const last = this.state.openTabs[this.state.openTabs.length - 1];
            this.switchTab(last);
        }
    }

    // --- Grid Filtering ---
    applyGridFilter(field, val) {
        this.state.gridFilter[field] = val;
        if (!this.state.activeScreen || !this.state.activeScreen.gridData) return;

        let rows = this.state.activeScreen.gridData.rows;
        const branch = this.state.gridFilter.branch;
        const status = this.state.gridFilter.status;
        const q = this.state.gridFilter.search.toLowerCase();

        if (branch && branch !== "All branches") {
            rows = rows.filter(r => r.some(c => String(c).toLowerCase().includes(branch.toLowerCase())));
        }
        if (status && status !== "All" && status !== "Any") {
            rows = rows.filter(r => String(r[5] || "").toLowerCase() === status.toLowerCase());
        }
        if (q) {
            rows = rows.filter(r => r.some(c => String(c).toLowerCase().includes(q)));
        }
        this.state.filteredGridRows = rows;
    }

    setFilterViewPill(pill) {
        this.state.gridFilter.viewPill = pill;
        if (pill === "all") {
            this.state.gridFilter.status = "All";
        } else if (pill === "risk") {
            this.state.gridFilter.status = "diagnostic";
        }
        this.applyGridFilter("viewPill", pill);
    }

    // --- BPF stepper: strictly backend-driven (AS-06) ---
    async advanceStage() {
        if (!this.state.activeRecord) return;
        const nextStageId = Math.min(8, (STAGE_OF_STATE[this.state.activeRecord.state] || 1) + 1);
        const targetState = STATE_OF_STAGE[nextStageId];
        try {
            const res = await this.rpc("/p03/order/advance_stage", {
                order_id: this.state.activeRecord.order_id,
                next_state: targetState
            });
            if (res && res.success) {
                this.state.activeRecord.state = res.state;
                this.state.activeRecord.current_stage = STAGE_OF_STATE[res.state] || 1;
                this.showToast(`Workflow stage advanced to: ${res.state}`);
                await this.openRecord(this.state.activeRecord.order_id);
            } else {
                this.showToast(res?.error || "Transition refused by the backend.");
            }
        } catch (e) {
            this.showToast(this.t('Stage transition failed — see server log.'));
        }
    }

    holdStage() {
        if (!this.state.activeRecord) return;
        this.showToast(this.t('Hold requires a reason dialog — lands with the SLA-hold phase (state stays unchanged).'));
    }

    // --- Intake form line items ---
    addLineItem() {
        this.state.formData.lines.push({ desc: "", type: "Part", qty: 1, price: 0 });
    }

    removeLineItem(idx) {
        if (this.state.formData.lines.length > 1) {
            this.state.formData.lines.splice(idx, 1);
        }
    }

    // --- Two-way backend form submission ---
    async submitServiceOrder() {
        const fd = this.state.formData;
        if (!fd.customer_name || !fd.customer_phone || !fd.fault_description || !fd.serial) {
            this.showToast(this.t('Customer name, phone, serial and fault description are required.'));
            this.state.modalStep = 1;
            return;
        }
        this.showToast(this.t('Submitting Service Order to backend…'));
        try {
            const res = await this.rpc("/p03/order/create", {
                customer_name: fd.customer_name,
                customer_phone: fd.customer_phone,
                branch_name: fd.branch_name,
                brand: fd.brand,
                model: fd.model,
                device_type: fd.device_type || "",
                serial: fd.serial,
                fault_description: fd.fault_description,
                priority: fd.priority,
                service_type: fd.service_type,
                entitlement: fd.entitlement,
                idempotency_key: (typeof crypto !== "undefined" && crypto.randomUUID)
                    ? crypto.randomUUID() : String(Date.now())
            });

            if (res && res.success) {
                this.closeModal();
                this.showToast(`Order created: ${res.order_name}${res.idempotent_replay ? " (idempotent replay)" : ""}`);
                await this.loadRecentOrders();
                await this.openRecord(res.order_id);
            } else {
                this.showToast(`Backend rejected: ${res?.error || "unknown error"}`);
            }
        } catch (err) {
            console.error("Submission failed:", err);
            this.showToast(this.t('Submission failed — the order was NOT created.'));
        }
    }

    // --- Search & Shell Controls ---
    toggleNavRail() {
        this.state.navExpanded = !this.state.navExpanded;
    }

    toggleMegaMenu() {
        this.state.megaMenuOpen = !this.state.megaMenuOpen;
    }

    toggleTheme() {
        this.state.theme = this.state.theme === "light" ? "dark" : "light";
    }

    toggleDensity() {
        this.state.density = this.state.density === "compact" ? "normal" : "compact";
    }

    toggleLang() {
        this.setLang(this.state.lang === "en" ? "bn" : "en", { persist: true });
    }

    /* ---- i18n helpers (DE-17): ONE language at a time, English fallback ---- */

    _initLang() {
        let lang = null;
        try {
            lang = window.localStorage.getItem("p03_lang");
        } catch (_) { /* private mode */ }
        if (lang !== "bn" && lang !== "en") {
            const userLang = (this.userService && this.userService.lang) || "";
            lang = userLang.startsWith("bn") ? "bn" : "en";
        }
        this.state.lang = lang;
    }

    setLang(lang, { persist = false } = {}) {
        this.state.lang = lang;
        if (persist) {
            try {
                window.localStorage.setItem("p03_lang", lang);
            } catch (_) { /* private mode */ }
        }
    }

    /* t(s): the Bangla rendering in bn mode, the English key otherwise.
     * Unknown keys fall back to the English — never an invented value. */
    t(s) {
        if (this.state.lang === "bn" && s && Object.prototype.hasOwnProperty.call(P03_BN, s)) {
            return P03_BN[s];
        }
        return s;
    }

    /* tf(s, params): t() plus {token} substitution for interpolated strings. */
    tf(s, params = {}) {
        return this.t(s).replace(/\{(\w+)\}/g, (m, k) =>
            Object.prototype.hasOwnProperty.call(params, k) ? String(params[k]) : m);
    }

    /* tState(raw): model state keys → the active language's label. */
    tState(raw) {
        const row = raw != null ? P03_STATES[String(raw)] : null;
        if (!row) return raw;
        return this.state.lang === "bn" ? row.bn : row.en;
    }

    /* The active language's value for meta entities that carry both. */
    tBilingual(entity) {
        if (!entity) return "";
        return this.state.lang === "bn" ? entity.bn || entity.en : entity.en;
    }

    onModuleSearch(ev) {
        this.state.moduleSearchQuery = ev.target.value.toLowerCase();
    }

    get filteredNavAreas() {
        const q = this.state.moduleSearchQuery;
        if (!q) return this.areas;
        return this.areas.map(a => {
            const matchedMods = a.mods.filter(mKey => {
                const m = P03_MODULES[mKey];
                return m && (m.code.toLowerCase().includes(q) || m.en.toLowerCase().includes(q) || m.bn.includes(q));
            });
            return { ...a, mods: matchedMods };
        }).filter(a => a.mods.length > 0);
    }

    // --- Job Card (A02 pass 2, M01-01) ---
    // The server's job card report (cd_service_order.report_jobcard): no VAT,
    // no Mushak wording. The client-side card computed a flat 15% VAT and
    // printed it as a "GOVT. NBR MUSHAK 6.3".
    async openJobCardModal() {
        const rec = this.state.activeRecord;
        if (!rec || !rec.order_id) {
            this.showToast(this.t('Open a service order first — the Job Card prints the live record.'));
            return;
        }
        await this.docPrint("fix.service.order", rec.order_id, "jobcard");
    }

    // --- Field Dispatch Modal ---
    openDispatchModal() {
        if (!this.state.activeRecord) {
            this.showToast(this.t('Open a service order first.'));
            return;
        }
        this.state.dispatchModalOpen = true;
    }

    closeDispatchModal() {
        this.state.dispatchModalOpen = false;
    }

    async confirmDispatch() {
        const df = this.state.dispatchForm;
        if (!df.technician) {
            this.showToast(this.t('Enter the technician to assign (matched against HR records).'));
            return;
        }
        try {
            const res = await this.rpc("/p03/dispatch/assign", {
                order_id: this.state.activeRecord.order_id,
                technician: df.technician,
                van_route: df.vanRoute,
                eta_window: df.etaWindow,
                notes: df.notes
            });
            if (res && res.success) {
                this.showToast(`Dispatched: ${res.technician} on ${res.work_order}`);
                this.closeDispatchModal();
                await this.openRecord(this.state.activeRecord.order_id);
            } else {
                this.showToast(res?.error || "Dispatch refused by the backend.");
            }
        } catch (e) {
            this.showToast(this.t('Dispatch failed — see server log.'));
        }
    }

    // --- Inventory Reservation Modal ---
    openInventoryModal() {
        if (!this.state.activeRecord) {
            this.showToast(this.t('Open a service order first.'));
            return;
        }
        this.state.inventoryModalOpen = true;
    }

    closeInventoryModal() {
        this.state.inventoryModalOpen = false;
    }

    async confirmInventoryReserve() {
        const inv = this.state.inventoryForm;
        if (!inv.partSku) {
            this.showToast(this.t('Enter the part SKU (matched against the product catalogue).'));
            return;
        }
        try {
            const res = await this.rpc("/p03/inventory/reserve", {
                order_id: this.state.activeRecord.order_id,
                part_sku: inv.partSku,
                qty: inv.qty,
                warehouse_bin: inv.bin
            });
            if (res && res.success) {
                this.showToast(`Reserved ${res.qty}× ${res.part} on ${res.work_order} (৳ ${res.unit_cost.toLocaleString("en-IN")}/unit)`);
                this.closeInventoryModal();
                await this.openRecord(this.state.activeRecord.order_id);
            } else {
                this.showToast(res?.error || "Reservation refused by the backend.");
            }
        } catch (e) {
            this.showToast(this.t('Reservation failed — see server log.'));
        }
    }

    // --- Dynamics-365 Tell Me Command Palette ---
    openTellMe() {
        this.state.tellMeOpen = true;
        this.state.tellMeQuery = "";
        this.state.tellMeLiveRecords = [];
    }

    closeTellMe() {
        this.state.tellMeOpen = false;
        this.state.tellMeQuery = "";
        this.state.tellMeLiveRecords = [];
    }

    async onTellMeInput(ev) {
        this.state.tellMeQuery = ev.target.value;
        const q = (ev.target.value || "").trim();
        if (q.length >= 2) {
            try {
                const res = await this.rpc("/p03/tellme", { query: q, limit: 12 });
                if (res && res.results) {
                    this.state.tellMeLiveRecords = res.results.filter(r => r.kind === "record");
                }
            } catch (err) {
                console.warn("TellMe RPC query error:", err);
            }
        } else {
            this.state.tellMeLiveRecords = [];
        }
    }

    get tellMeResults() {
        const q = (this.state.tellMeQuery || "").trim().toLowerCase();
        const baseActions = [
            { id: "act-new", title: "+ Create New Service Order", icon: "▤", group: "Actions", fn: () => { this.closeTellMe(); this.openNewForm(); } },
            { id: "act-disp", title: "⚡ Open Dispatch Console & Map", icon: "🗺", group: "Actions", fn: () => { this.closeTellMe(); this.openDispatchConsole(); } },
            { id: "act-branch", title: "🏢 Open Branch Operations Console", icon: "🏢", group: "Actions", fn: () => { this.closeTellMe(); this.openBranchConsole(); } },
            { id: "act-workshop", title: "🔧 Open Workshop Bench Console", icon: "🔧", group: "Actions", fn: () => { this.closeTellMe(); this.openWorkshopConsole(); } },
            { id: "act-tech", title: "⚡ Assign Field Technician", icon: "⚡", group: "Actions", fn: () => { this.closeTellMe(); this.openDispatchModal(); } },
            { id: "act-print", title: "🖨 Print Job Card", icon: "🖨", group: "Actions", fn: () => { this.closeTellMe(); this.openJobCardModal(); } },
            { id: "act-inv", title: "📦 Reserve Parts from Inventory (M15)", icon: "📦", group: "Actions", fn: () => { this.closeTellMe(); this.openInventoryModal(); } },
            { id: "act-exp", title: "⤓ Export Active Data Grid to CSV", icon: "⤓", group: "Actions", fn: () => { this.closeTellMe(); this.exportGridCsv(); } }
        ];

        const liveRecords = (this.state.tellMeLiveRecords || []).map(r => ({
            id: `rec-${r.res_id || r.id}`,
            title: r.title,
            sub: r.sub || r.res_model,
            icon: r.icon || "📄",
            group: "Live Database Records (≤4 Clicks)",
            fn: () => {
                this.closeTellMe();
                if (r.res_model === "fix.service.order" && r.res_id) {
                    this.openRecord(r.res_id);
                } else if (r.res_id) {
                    this.actionService.doAction({
                        type: "ir.actions.act_window",
                        res_model: r.res_model || "fix.service.order",
                        res_id: r.res_id,
                        views: [[false, "form"]],
                    });
                }
            }
        }));

        if (!q) {
            return {
                actions: baseActions,
                records: [],
                modules: Object.values(P03_MODULES).slice(0, 6),
                screens: [
                    { id: "M01-all", title: "All Service Orders", icon: "⛁", group: "Service Operations", fn: () => { this.closeTellMe(); this.openScreen("M01-all"); } },
                    { id: "M02-dispatch", title: "Live Dispatch Board", icon: "🚐", group: "Field Service", fn: () => { this.closeTellMe(); this.openScreen("M02-dispatch"); } },
                    { id: "M03-cons", title: "Consignments & Custody Chain", icon: "📦", group: "Logistics", fn: () => { this.closeTellMe(); this.openScreen("M03-cons"); } },
                    { id: "M15-onhand", title: "Parts Stock & Inventory", icon: "📦", group: "Supply Chain", fn: () => { this.closeTellMe(); this.openScreen("M15-onhand"); } }
                ]
            };
        }

        const mods = Object.values(P03_MODULES).filter(m =>
            m.code.toLowerCase().includes(q) || m.en.toLowerCase().includes(q) || m.bn.includes(q)
        ).slice(0, 8);

        const scrs = [];
        Object.values(P03_MODULES).forEach(m => {
            m.groups.forEach(g => {
                g.screens.forEach(s => {
                    if (s.en.toLowerCase().includes(q) || s.id.toLowerCase().includes(q) || g.en.toLowerCase().includes(q) || m.en.toLowerCase().includes(q) || m.code.toLowerCase().includes(q)) {
                        scrs.push({
                            id: s.id,
                            title: `${s.en} (${m.code})`,
                            icon: "⛁",
                            group: m.title,
                            fn: () => { this.closeTellMe(); this.openScreen(s.id); }
                        });
                    }
                });
            });
        });

        const acts = baseActions.filter(a => a.title.toLowerCase().includes(q));

        return {
            actions: acts,
            records: liveRecords,
            modules: mods,
            screens: scrs.slice(0, 8)
        };
    }

    exportGridCsv() {
        const rows = this.state.filteredGridRows || [];
        if (!rows.length) {
            this.showToast(this.t('No rows in the active grid — nothing to export.'));
            return;
        }
        const cols = (this.state.activeScreen && this.state.activeScreen.gridData)
            ? this.state.activeScreen.gridData.cols
            : ["Row"];
        let csv = cols.join(",") + "\n";
        rows.forEach(r => {
            csv += r.map(c => `"${String(c).replace(/"/g, '""')}"`).join(",") + "\n";
        });
        if (typeof window !== "undefined") {
            const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = `1000FiX_Export_${Date.now()}.csv`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
        }
        this.showToast(`Exported ${rows.length} live records to CSV ✓`);
    }

    /* Console pipeline: REAL orders grouped into the 8 BPF stages. */
    get pipelineByStage() {
        const groups = {};
        this.bpfStages.forEach(st => { groups[st.id] = []; });
        this.state.recentOrders.forEach(o => {
            const stage = STAGE_OF_STATE[o.state] || 1;
            if (groups[stage]) {
                groups[stage].push(o);
            }
        });
        return groups;
    }

    /* Open the approval inbox item's source record via a real window action. */
    openActivity(act) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: act.res_model,
            res_id: act.res_id,
            views: [[false, "form"]],
        });
    }

    showToast(msg) {
        this.state.toastMessage = msg;
        this.state.toastVisible = true;
        clearTimeout(this._toastTimer);
        this._toastTimer = setTimeout(() => {
            this.state.toastVisible = false;
        }, 3200);
    }
}

// Register P03Workspace for all relevant action paths
registry.category("actions").add("p03_workspace", P03Workspace, { force: true });
registry.category("actions").add("cd_p03_portal.workspace", P03Workspace, { force: true });
