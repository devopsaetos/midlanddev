/** @odoo-module **/

import { Component, useState, onWillStart } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { user } from "@web/core/user";
import { _t } from "@web/core/l10n/translation";
import { formatCurrency } from "@web/core/currency";
import { formatFloat } from "@web/views/fields/formatters";
import { standardActionServiceProps } from "@web/webclient/actions/action_service";

const CATEGORIES = ["material", "labour", "overhead"];
const CATEGORY_LABELS = { material: "Material", labour: "Labour", overhead: "Overhead" };
const BILL_TYPES = ["in_invoice", "in_refund"];

// Sidebar icons (24px stroke paths)
const ICONS = {
    overview: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
    projects: "M4 21V5l8-3 8 3v16M9 21v-5h6v5M8 8h1M15 8h1M8 12h1M15 12h1",
    tasks: "M10 6h10M10 12h10M10 18h10M4 6l1 1 2-2M4 12l1 1 2-2M4 18l1 1 2-2",
    costsheets: "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
    budgets: "M12 3a9 9 0 1 0 9 9h-9zM15 2.6A8 8 0 0 1 21.4 9H15z",
    requisitions: "M9 3h6v3H9zM7 4.5H5V21h14V4.5h-2M8 11h8M8 15h8M8 19h5",
    po: "M3 4h2l2.5 11h11L21 7H6.5M9.5 20h.01M17 20h.01",
    bills: "M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6M9 16h3",
    issue: "M4 7l8-4 8 4v10l-8 4-8-4zM4 7l8 4 8-4M12 11v10",
    stock: "M7 7h13l-3-3M17 17H4l3 3",
    material: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
    subcontracts: "M16 20v-2a4 4 0 0 0-8 0v2M12 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6M21 20v-1a3 3 0 0 0-3-3M3 20v-1a3 3 0 0 1 3-3",
    inspections: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6zM9 12l2 2 4-4",
    instructions: "M5 21V4h12l-2.5 4L17 12H5",
    analysis: "M4 20h16M7 16v-6M12 16V5M17 16v-8",
    taskwise: "M4 5h16v14H4zM4 10h16M10 10v9",
    ledger: "M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM5 17a3 3 0 0 1 3-3h11",
    poregister: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
};

const STAGE_LABELS = { draft: "Draft", confirm: "Confirmed", approve: "Approved", done: "Done" };
const PO_STATE_LABELS = { draft: "RFQ", sent: "RFQ Sent", "to approve": "To Approve", purchase: "Confirmed", done: "Locked", cancel: "Cancelled" };
const PAYMENT_LABELS = { not_paid: "Not paid", in_payment: "In payment", paid: "Paid", partial: "Partial", reversed: "Reversed" };
const INSPECTION_LABELS = { draft: "Draft", confirm: "Confirmed", process: "In process", complete: "Completed", cancel: "Cancelled" };
const INSTRUCTION_LABELS = { draft: "Draft", start: "Running", pause: "Paused", finished: "Finished" };
const TRANSACTION_TYPES = { issue: "Issue", return: "Return", transfer_in: "Transfer in", transfer_out: "Transfer out" };
const SUBCONTRACT_ACTIVE = ["valid", "confirm"];

export class ConstructionDashboard extends Component {
    static template = "construction_dashboard.ConstructionDashboard";
    static props = { ...standardActionServiceProps };

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.currencyId = user.activeCompany?.currency_id;
        // sidebar brand: the company currently selected in the company switcher
        this.companyName = user.activeCompany?.name || "";
        this.companyInitial = (this.companyName.trim()[0] || "").toUpperCase();
        this.icons = ICONS;
        this.categories = CATEGORIES;
        this.categoryLabels = CATEGORY_LABELS;
        this.state = useState({
            loading: true,
            view: "overview", // overview | project | costsheet | tasks | task | sheets | budgets
            scope: "all", // all | project | task (cost sheet type)
            projectFilter: false,
            search: "",
            closedGroups: {},
            notificationsOpen: false,
            projectId: false,
            project: null,
            projectTab: "po",
            sheetId: false,
            sheet: null,
            sheetTab: "material",
            taskId: false,
            task: null,
            taskTab: "po",
            taskFilter: { project: false, openOnly: true, stage: false },
            sheetFilter: { type: "project", stage: "" },
            budgetTab: "task",
        });
        onWillStart(() => this.loadAll());
    }

    // ------------------------------------------------------------------
    // Loading
    // ------------------------------------------------------------------

    async _safe(promise, fallback) {
        try {
            return await promise;
        } catch {
            return fallback;
        }
    }

    async loadAll() {
        this.state.loading = true;
        const projectDomain = [["project_id", "!=", false]];
        const [
            projects, tasks, sheets, pos, bills, subcontracts, inspections, instructions,
            materialGroups, stockLines, issueCount, requisitionCount, projectBudgets, taskBudgets, stages,
        ] = await Promise.all([
            this.orm.searchRead("project.project", [], ["id", "name", "partner_id"]),
            this.orm.searchRead("project.task", projectDomain,
                ["id", "name", "project_id", "is_closed", "stage_id", "date_deadline", "parent_id"]),
            this.orm.searchRead("task.cost.sheet", projectDomain, [
                "id", "sequence", "name", "sheet_type", "project_id", "task_id", "stage_id", "stage", "create_date",
                "budget_material", "budget_labour", "budget_overhead", "budget_total",
                "actual_material", "actual_labour", "actual_overhead", "actual_total",
                "variance_total", "pct_total",
            ]),
            this.orm.searchRead("purchase.order", projectDomain, [
                "id", "name", "project_id", "task_id", "task_cost_sheet_id", "partner_id", "state",
                "amount_total", "date_order",
            ]),
            this.orm.searchRead("account.move", [["move_type", "in", BILL_TYPES], ...projectDomain], [
                "id", "name", "project_id", "task_id", "task_cost_sheet_id", "partner_id", "state",
                "payment_state", "amount_total", "amount_residual", "invoice_date", "invoice_date_due", "move_type",
            ]),
            this._safe(this.orm.searchRead("task.subcontract", projectDomain,
                ["id", "name", "project_id", "task_id", "assigned_to", "state"]), []),
            this._safe(this.orm.searchRead("task.inspection", projectDomain,
                ["id", "reference", "name", "project_id", "task_id", "inspection_date", "state"]), []),
            this._safe(this.orm.searchRead("task.instruction.details", projectDomain,
                ["id", "name", "project_id", "task_id", "date", "state"]), []),
            this._safe(this.orm.formattedReadGroup("construction.site.material", projectDomain,
                ["product_id", "uom_id"], ["issued_qty:sum", "consumed_qty:sum", "remaining_qty:sum"]), []),
            this._safe(this.orm.searchRead("stock.transaction.line",
                [["construction_project_id", "!=", false], ["state", "=", "confirm"]], [
                    "id", "transaction_id", "transaction_type", "transaction_date", "product_id",
                    "product_uom_id", "scrap_qty", "consumed_value", "task_cost_sheet_id",
                    "construction_project_id", "construction_task_id",
                ], { order: "transaction_date desc", limit: 500 }), []),
            this._safe(this.orm.searchCount("issue.requistion", [...projectDomain, ["state", "not in", ["done", "cancel"]]]), 0),
            this._safe(this.orm.searchCount("material.purchase.requisition", [...projectDomain, ["state", "not in", ["done", "cancel", "reject"]]]), 0),
            this._safe(this.orm.searchRead("project.budget", projectDomain, [
                "id", "sequence", "name", "project_id", "state", "date_from", "date_to",
                "material_budget", "labour_budget", "overhead_budget", "total_budget",
                "task_total", "remaining_total", "is_overrun", "overrun_message",
            ]), []),
            // a Task Budget's project comes from its Project Budget; one without takes its task's project (below)
            this._safe(this.orm.searchRead("task.budget", ["|", ["project_id", "!=", false], ["task_id", "!=", false]], [
                "id", "sequence", "name", "project_id", "task_id", "state", "date_from", "date_to",
                "material_total", "labour_total", "overhead_total", "total",
            ]), []),
            // project stages, so a stage with no task yet still shows in "By stage"
            this._safe(this.orm.searchRead("project.task.type", [["project_ids", "!=", false]],
                ["id", "name", "sequence", "project_ids"], { order: "sequence, id" }), []),
        ]);
        const taskProject = new Map(tasks.map((t) => [t.id, t.project_id]));
        for (const b of taskBudgets) {
            if (!b.project_id && b.task_id) {
                b.project_id = taskProject.get(b.task_id[0]) || false;
            }
        }
        Object.assign(this, {
            projects, tasks, sheets, pos, bills, subcontracts, inspections, instructions,
            materialGroups, stockLines, issueCount, requisitionCount, projectBudgets, taskBudgets, stages,
        });
        this.state.loading = false;
        if (this.state.view === "project" && this.state.projectId) {
            await this.openProject(this.state.projectId);
        } else if (this.state.view === "costsheet" && this.state.sheetId) {
            await this.openSheet(this.state.sheetId);
        } else if (this.state.view === "task" && this.state.taskId) {
            this.openTask(this.state.taskId);
        }
    }

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------

    money(value, short = false) {
        return formatCurrency(value || 0, this.currencyId, short ? { humanReadable: true } : { digits: [16, 0] });
    }

    num(value) {
        return formatFloat(value || 0, { digits: [16, Number.isInteger(value || 0) ? 0 : 2] });
    }

    pct(actual, budget) {
        return budget ? Math.round((actual / budget) * 100) : 0;
    }

    health(budget, actual) {
        if (!budget && actual) {
            return { label: _t("No budget"), cls: "o_cd2_tone_over" };
        }
        if (budget && actual > budget) {
            return { label: _t("Over budget"), cls: "o_cd2_tone_over" };
        }
        if (budget && actual / budget >= 0.75) {
            return { label: _t("Watch"), cls: "o_cd2_tone_watch" };
        }
        return { label: _t("On track"), cls: "o_cd2_tone_ok" };
    }

    barWidth(actual, budget) {
        if (!budget) {
            return actual ? "100%" : "0%";
        }
        return Math.min(100, Math.round((actual / budget) * 100)) + "%";
    }

    m2oName(value) {
        return value ? value[1] : "";
    }

    sheetCode(sheet) {
        return sheet.sequence || _t("Cost Sheet #%s", sheet.id);
    }

    sheetTypeLabel(type) {
        return { project: _t("Project"), stage: _t("Stage"), task: _t("Task") }[type] || type;
    }

    sheetLabel(sheet) {
        if (sheet.sheet_type === "project") {
            return _t("Project-level costs");
        }
        return sheet.sheet_type === "stage" ? _t("Stage: %s", this.m2oName(sheet.stage_id)) : this.m2oName(sheet.task_id);
    }

    stageLabel(stage) {
        return STAGE_LABELS[stage] || stage;
    }

    poStateLabel(state) {
        return PO_STATE_LABELS[state] || state;
    }

    paymentLabel(bill) {
        if (bill.state === "draft") {
            return _t("Draft");
        }
        return PAYMENT_LABELS[bill.payment_state] || bill.payment_state;
    }

    paymentTone(bill) {
        if (bill.state === "draft") {
            return "o_cd2_tone_muted";
        }
        return { paid: "o_cd2_tone_ok", in_payment: "o_cd2_tone_ok", partial: "o_cd2_tone_watch", not_paid: "o_cd2_tone_over" }[bill.payment_state] || "o_cd2_tone_muted";
    }

    inspectionLabel(state) {
        return INSPECTION_LABELS[state] || state;
    }

    txType(type) {
        return TRANSACTION_TYPES[type] || type || "";
    }

    instructionLabel(state) {
        return INSTRUCTION_LABELS[state] || state;
    }

    _isUnpaid(bill) {
        return bill.state === "posted" && bill.move_type !== "in_refund" && ["not_paid", "partial"].includes(bill.payment_state);
    }

    _ofProject(records, projectId, field = "project_id") {
        return records.filter((r) => r[field] && r[field][0] === projectId);
    }

    _sum(records, field) {
        return records.reduce((total, r) => total + (r[field] || 0), 0);
    }

    // The project's Project Budget (not rejected), if it has one
    _projectBudgetOf(projectId) {
        return this.projectBudgets.find((b) => b.project_id && b.project_id[0] === projectId && b.state !== "rejected") || null;
    }

    // Project figures as on the Project Cost Sheet: Budget = the Project Budget (else the sum
    // of the project's Cost Sheet budgets), Actual = every Cost Sheet of the project
    _projectFigures(projectId) {
        const sheets = this._ofProject(this.sheets, projectId);
        const pb = this._projectBudgetOf(projectId);
        const cats = {};
        for (const cat of CATEGORIES) {
            cats[cat] = {
                budget: pb ? (pb[`${cat}_budget`] || 0) : this._sum(sheets, `budget_${cat}`),
                actual: this._sum(sheets, `actual_${cat}`),
            };
        }
        const budget = CATEGORIES.reduce((t, c) => t + cats[c].budget, 0);
        const actual = CATEGORIES.reduce((t, c) => t + cats[c].actual, 0);
        return { pb, sheets, cats, budget, actual };
    }

    // Budget / Actual shown for a Cost Sheet: a Project Cost Sheet shows the project roll-up
    sheetFig(sheet) {
        if (sheet.sheet_type === "project" && sheet.project_id) {
            const f = this._projectFigures(sheet.project_id[0]);
            return { budget: f.budget, actual: f.actual, variance: f.budget - f.actual };
        }
        return { budget: sheet.budget_total || 0, actual: sheet.actual_total || 0, variance: sheet.variance_total || 0 };
    }

    // ------------------------------------------------------------------
    // Overview
    // ------------------------------------------------------------------

    get scopedProjects() {
        const search = this.state.search.trim().toLowerCase();
        return this.projects.filter((p) =>
            (!this.state.projectFilter || p.id === this.state.projectFilter)
            && (!search || p.name.toLowerCase().includes(search))
        );
    }

    get scopedProjectIds() {
        return new Set(this.scopedProjects.map((p) => p.id));
    }

    _inScope(records, field = "project_id") {
        const ids = this.scopedProjectIds;
        return records.filter((r) => r[field] && ids.has(r[field][0]));
    }

    get scopedSheets() {
        const scope = this.state.scope;
        return this._inScope(this.sheets).filter((s) => scope === "all" || s.sheet_type === scope);
    }

    // scope "all": per project, its Project Budget vs every sheet's actual
    _allScopeCats() {
        const out = Object.fromEntries(CATEGORIES.map((c) => [c, { budget: 0, actual: 0 }]));
        for (const p of this.scopedProjects) {
            const f = this._projectFigures(p.id);
            for (const c of CATEGORIES) {
                out[c].budget += f.cats[c].budget;
                out[c].actual += f.cats[c].actual;
            }
        }
        return out;
    }

    get kpi() {
        const sheets = this.scopedSheets;
        let budget = this._sum(sheets, "budget_total");
        let actual = this._sum(sheets, "actual_total");
        if (this.state.scope === "all") {
            const cats = this._allScopeCats();
            budget = CATEGORIES.reduce((t, c) => t + cats[c].budget, 0);
            actual = CATEGORIES.reduce((t, c) => t + cats[c].actual, 0);
        }
        const projectSheets = sheets.filter((s) => s.sheet_type === "project").length;
        return {
            budget, actual, variance: budget - actual, pct: this.pct(actual, budget),
            sheetNote: _t("%(sheets)s cost sheets · %(projects)s projects", {
                sheets: sheets.length, projects: this.scopedProjects.length,
            }),
            projectSheets, stageSheets: sheets.filter((s) => s.sheet_type === "stage").length,
            taskSheets: sheets.filter((s) => s.sheet_type === "task").length,
        };
    }

    get ops() {
        const tasks = this._inScope(this.tasks);
        const pos = this._inScope(this.pos).filter((o) => o.state !== "cancel");
        const confirmedPos = pos.filter((o) => ["purchase", "done"].includes(o.state));
        const bills = this._inScope(this.bills).filter((b) => b.state === "posted");
        const unpaid = bills.filter((b) => this._isUnpaid(b));
        const subs = this._inScope(this.subcontracts);
        const insp = this._inScope(this.inspections);
        const sheets = this._inScope(this.sheets);
        const projectSheets = sheets.filter((s) => s.sheet_type === "project").length;
        const stageSheets = sheets.filter((s) => s.sheet_type === "stage").length;
        const overProjects = this.projectRows.filter((p) => p.budget && p.actual > p.budget).length;
        return [
            { key: "projects", label: _t("Projects"), value: this.scopedProjects.length, note: _t("%s over budget", overProjects), open: () => this.openProjectsList() },
            { key: "tasks", label: _t("Tasks"), value: tasks.length, note: _t("%s open", tasks.filter((t) => !t.is_closed).length), open: () => this.openNav("tasks") },
            { key: "costsheets", label: _t("Cost sheets"), value: sheets.length, note: _t("%(p)s project · %(s)s stage · %(t)s task", { p: projectSheets, s: stageSheets, t: sheets.length - projectSheets - stageSheets }), open: () => this.openNav("costsheets") },
            { key: "po", label: _t("Purchase orders"), value: pos.length, note: _t("%s committed", this.money(this._sum(confirmedPos, "amount_total"), true)), open: () => this.openNav("po") },
            { key: "bills", label: _t("Vendor bills"), value: bills.length, note: _t("%s posted", this.money(this._sum(bills, "amount_total"), true)), open: () => this.openNav("bills") },
            { key: "unpaid", label: _t("Unpaid bills"), value: unpaid.length, note: _t("%s due", this.money(this._sum(unpaid, "amount_residual"), true)), open: () => this.openNav("bills", [["state", "=", "posted"], ["payment_state", "in", ["not_paid", "partial"]]]) },
            { key: "subcontracts", label: _t("Subcontracts"), value: subs.length, note: _t("%s active", subs.filter((s) => SUBCONTRACT_ACTIVE.includes(s.state)).length), open: () => this.openNav("subcontracts") },
            { key: "inspections", label: _t("Inspections"), value: insp.length, note: _t("%s open", insp.filter((i) => ["draft", "confirm", "process"].includes(i.state)).length), open: () => this.openNav("inspections") },
        ];
    }

    get projectRows() {
        return this.scopedProjects.map((p) => {
            const sheets = this._ofProject(this.sheets, p.id).filter((s) => this.state.scope === "all" || s.sheet_type === this.state.scope);
            let budget = this._sum(sheets, "budget_total");
            let actual = this._sum(sheets, "actual_total");
            if (this.state.scope === "all") {
                ({ budget, actual } = this._projectFigures(p.id));
            }
            const tasks = this._ofProject(this.tasks, p.id);
            const unpaid = this._ofProject(this.bills, p.id).filter((b) => this._isUnpaid(b));
            return {
                id: p.id, name: p.name, budget, actual, variance: budget - actual,
                pct: this.pct(actual, budget), bar: this.barWidth(actual, budget),
                over: (budget && actual > budget) || (!budget && actual > 0),
                health: this.health(budget, actual),
                openTasks: tasks.filter((t) => !t.is_closed).length, tasks: tasks.length,
                sheets: sheets.length,
                unpaidCount: unpaid.length, unpaidAmount: this._sum(unpaid, "amount_residual"),
            };
        }).filter((p) => p.sheets || p.tasks || p.unpaidCount)
            .sort((a, b) => Math.max(b.budget, b.actual) - Math.max(a.budget, a.actual));
    }

    get chartRows() {
        const rows = this.projectRows.filter((p) => p.budget || p.actual).slice(0, 8);
        const max = Math.max(1, ...rows.map((p) => Math.max(p.budget, p.actual)));
        return rows.map((p) => ({
            ...p,
            budgetW: ((p.budget / max) * 100).toFixed(1) + "%",
            actualW: ((p.actual / max) * 100).toFixed(1) + "%",
        }));
    }

    get categoryRows() {
        const sheets = this.scopedSheets;
        const all = this.state.scope === "all" ? this._allScopeCats() : null;
        return CATEGORIES.map((cat) => {
            const budget = all ? all[cat].budget : this._sum(sheets, `budget_${cat}`);
            const actual = all ? all[cat].actual : this._sum(sheets, `actual_${cat}`);
            return { key: cat, label: CATEGORY_LABELS[cat], budget, actual, pct: this.pct(actual, budget), bar: this.barWidth(actual, budget) };
        });
    }

    get sheetTypeSplit() {
        const sheets = this._inScope(this.sheets);
        return ["project", "stage", "task"].map((type) => {
            const list = sheets.filter((s) => s.sheet_type === type);
            const budget = this._sum(list, "budget_total");
            const actual = this._sum(list, "actual_total");
            return {
                type, count: list.length,
                label: { project: _t("Project Cost Sheets"), stage: _t("Stage Cost Sheets"), task: _t("Task Cost Sheets") }[type],
                budget, actual, bar: this.barWidth(actual, budget),
            };
        });
    }

    get alerts() {
        const out = [];
        for (const s of this._inScope(this.sheets)) {
            const f = this.sheetFig(s);
            if (f.budget && f.actual > f.budget) {
                out.push({ tag: _t("Over budget"), tone: "o_cd2_tone_over", title: `${this.sheetCode(s)} · ${s.name}`,
                    detail: _t("%(project)s · %(pct)s used · %(actual)s of %(budget)s", {
                        project: this.m2oName(s.project_id), pct: `${this.pct(f.actual, f.budget)}%`,
                        actual: this.money(f.actual, true), budget: this.money(f.budget, true),
                    }), weight: 0, open: () => this.openSheet(s.id) });
            } else if (!f.budget && f.actual) {
                out.push({ tag: _t("No budget"), tone: "o_cd2_tone_watch", title: `${this.sheetCode(s)} · ${s.name}`,
                    detail: _t("%(project)s · Actual %(actual)s with no budget", {
                        project: this.m2oName(s.project_id), actual: this.money(f.actual),
                    }), weight: 1, open: () => this.openSheet(s.id) });
            }
        }
        const today = new Date().toISOString().slice(0, 10);
        const overdue = this._inScope(this.bills).filter((b) => this._isUnpaid(b) && b.invoice_date_due && b.invoice_date_due < today);
        if (overdue.length) {
            out.push({ tag: _t("Overdue"), tone: "o_cd2_tone_watch",
                title: _t("%s vendor bills past due", overdue.length),
                detail: _t("%s still to pay", this.money(this._sum(overdue, "amount_residual"))), weight: 2,
                open: () => this.openNav("bills", [["id", "in", overdue.map((b) => b.id)]]) });
        }
        const drafts = this._inScope(this.bills).filter((b) => b.state === "draft");
        if (drafts.length) {
            out.push({ tag: _t("Draft"), tone: "o_cd2_tone_muted",
                title: _t("%s draft vendor bills", drafts.length),
                detail: _t("Not counted in Actual until confirmed"), weight: 3,
                open: () => this.openNav("bills", [["state", "=", "draft"]]) });
        }
        const openInsp = this._inScope(this.inspections).filter((i) => ["draft", "confirm", "process"].includes(i.state));
        if (openInsp.length) {
            out.push({ tag: _t("Inspections"), tone: "o_cd2_tone_muted",
                title: _t("%s open inspections", openInsp.length),
                detail: openInsp.slice(0, 3).map((i) => i.name || i.reference).join(", "), weight: 4,
                open: () => this.openNav("inspections", [["state", "in", ["draft", "confirm", "process"]]]) });
        }
        return out.sort((a, b) => a.weight - b.weight).slice(0, 8);
    }

    get materialRows() {
        return this.materialGroups
            .filter((g) => g.product_id)
            .map((g) => {
                const issued = g["issued_qty:sum"] || 0;
                const consumed = g["consumed_qty:sum"] || 0;
                return {
                    key: `${g.product_id[0]}-${g.uom_id && g.uom_id[0]}`,
                    product: g.product_id[1], uom: g.uom_id ? g.uom_id[1] : "",
                    issued, consumed, remaining: g["remaining_qty:sum"] || 0,
                    bar: this.barWidth(consumed, issued),
                };
            })
            .sort((a, b) => b.issued - a.issued)
            .slice(0, 6);
    }

    get activity() {
        const rows = [];
        for (const l of this._inScope(this.stockLines, "construction_project_id").slice(0, 10)) {
            rows.push({ key: `st${l.id}`, date: l.transaction_date, doc: this.m2oName(l.transaction_id), type: _t("Stock %s", this.txType(l.transaction_type).toLowerCase()),
                project: this.m2oName(l.construction_project_id), sheet: this.m2oName(l.task_cost_sheet_id),
                amount: l.consumed_value, status: _t("Done"), open: () => this._openForm("stock.transaction", l.transaction_id[0]) });
        }
        for (const b of this._inScope(this.bills)) {
            rows.push({ key: `b${b.id}`, date: b.invoice_date, doc: b.name || _t("Draft bill"), type: _t("Vendor bill"),
                project: this.m2oName(b.project_id), sheet: this.m2oName(b.task_cost_sheet_id) || this.m2oName(b.task_id),
                amount: b.amount_total, status: this.paymentLabel(b), open: () => this._openForm("account.move", b.id) });
        }
        for (const o of this._inScope(this.pos)) {
            rows.push({ key: `po${o.id}`, date: o.date_order, doc: o.name, type: _t("Purchase order"),
                project: this.m2oName(o.project_id), sheet: this.m2oName(o.task_cost_sheet_id) || this.m2oName(o.task_id),
                amount: o.amount_total, status: this.poStateLabel(o.state), open: () => this._openForm("purchase.order", o.id) });
        }
        for (const s of this._inScope(this.sheets)) {
            rows.push({ key: `cs${s.id}`, date: s.create_date, doc: this.sheetCode(s), type: _t("%s Cost Sheet", this.sheetTypeLabel(s.sheet_type)),
                project: this.m2oName(s.project_id), sheet: s.name, amount: false, status: this.stageLabel(s.stage), open: () => this.openSheet(s.id) });
        }
        return rows.filter((r) => r.date).sort((a, b) => (a.date < b.date ? 1 : -1)).slice(0, 8)
            .map((r) => ({ ...r, date: r.date.slice(0, 10) }));
    }

    // ------------------------------------------------------------------
    // Project detail
    // ------------------------------------------------------------------

    async openProject(projectId) {
        const project = this.projects.find((p) => p.id === projectId);
        if (!project) {
            return;
        }
        const sheets = this._ofProject(this.sheets, projectId);
        const pos = this._ofProject(this.pos, projectId).filter((o) => o.state !== "cancel");
        const bills = this._ofProject(this.bills, projectId).filter((b) => b.state !== "cancel");
        const posted = bills.filter((b) => b.state === "posted");
        const fig = this._projectFigures(projectId);
        const { budget, actual, pb } = fig;
        const billed = this._sum(posted, "amount_total");
        const due = this._sum(posted.filter((b) => this._isUnpaid(b)), "amount_residual");
        const tasks = this._ofProject(this.tasks, projectId);
        const categories = CATEGORIES.map((cat) => {
            const b = fig.cats[cat].budget;
            const a = fig.cats[cat].actual;
            return { key: cat, label: CATEGORY_LABELS[cat], budget: b, actual: a, variance: b - a, pct: this.pct(a, b) };
        });
        const taskBudgets = this.taskBudgets.filter((b) => b.project_id && b.project_id[0] === projectId && b.state !== "rejected");
        const palette = ["#0C3A3C", "#2F7F7A", "#6FAAA6", "#C2570C", "#E3A26F", "#B9CFCE"];
        const spend = sheets.filter((s) => s.actual_total > 0).sort((a, b) => b.actual_total - a.actual_total);
        const top = spend.slice(0, 5);
        const rest = spend.slice(5);
        const slices = top.map((s) => ({ label: s.sheet_type === "project" ? _t("Project Cost Sheet") : (s.sheet_type === "stage" ? _t("Stage: %s", this.m2oName(s.stage_id)) : s.name), value: s.actual_total }));
        if (rest.length) {
            slices.push({ label: _t("Other sheets"), value: this._sum(rest, "actual_total") });
        }
        this.state.project = {
            id: projectId, name: project.name,
            health: this.health(budget, actual), pct: this.pct(actual, budget),
            taskCount: tasks.length, openTasks: tasks.filter((t) => !t.is_closed).length,
            kpis: [
                { label: _t("Budget"), value: this.money(budget), note: pb ? _t("Project Budget · %s", this.budgetStateLabel(pb.state)) : _t("No Project Budget (cost sheets)") },
                { label: _t("Actual"), value: this.money(actual), note: _t("Bills + site consumption") },
                { label: _t("Variance"), value: this.money(budget - actual), note: budget - actual < 0 ? _t("Over budget") : _t("Under budget"), tone: budget - actual < 0 ? "o_cd2_text_over" : "o_cd2_text_ok" },
                { label: _t("Used"), value: `${this.pct(actual, budget)}%`, note: _t("Watch above 75%") },
                { label: _t("Committed (PO)"), value: this.money(this._sum(pos.filter((o) => ["purchase", "done"].includes(o.state)), "amount_total")), note: _t("%s orders", pos.length) },
                { label: _t("Billed"), value: this.money(billed), note: _t("%s posted bills", posted.length) },
                { label: _t("Paid"), value: this.money(billed - this._sum(posted, "amount_residual")), note: "" },
                { label: _t("Due"), value: this.money(due), note: _t("Unpaid bills"), tone: due ? "o_cd2_text_over" : "" },
            ],
            projectSheet: sheets.find((s) => s.sheet_type === "project") || null,
            projectBudget: pb,
            taskBudgetCount: taskBudgets.length,
            taskBudgetTotal: this._sum(taskBudgets, "total"),
            stageSheets: sheets.filter((s) => s.sheet_type === "stage").sort((a, b) => {
                const order = (sh) => {
                    const st = this.stages.find((x) => sh.stage_id && x.id === sh.stage_id[0]);
                    return st ? st.sequence * 100000 + st.id : 1e12;
                };
                return order(a) - order(b);
            }),
            taskSheets: sheets.filter((s) => s.sheet_type === "task"),
            taskSheetBudget: this._sum(sheets.filter((s) => s.sheet_type === "task"), "budget_total"),
            taskSheetActual: this._sum(sheets.filter((s) => s.sheet_type === "task"), "actual_total"),
            categories,
            totals: { budget, actual, variance: budget - actual, pct: this.pct(actual, budget) },
            slices: slices.map((s, i) => ({ ...s, color: palette[i % palette.length], width: actual ? ((s.value / actual) * 100).toFixed(1) + "%" : "0%", share: actual ? Math.round((s.value / actual) * 100) : 0 })),
            pos, bills,
            stock: this._ofProject(this.stockLines, projectId, "construction_project_id"),
            subcontracts: this._ofProject(this.subcontracts, projectId),
            inspections: this._ofProject(this.inspections, projectId),
            instructions: this._ofProject(this.instructions, projectId),
        };
        this.state.projectId = projectId;
        this.state.view = "project";
    }

    // ------------------------------------------------------------------
    // Cost Sheet detail
    // ------------------------------------------------------------------

    async openSheet(sheetId) {
        const [sheet] = await this.orm.read("task.cost.sheet", [sheetId], [
            "id", "sequence", "name", "sheet_type", "project_id", "task_id", "stage_id", "analytic_account_id", "stage", "company_id",
            "stage_task_count", "stage_tasks_without_sheet", "stage_tasks_budget", "stage_tasks_actual",
            "stage_total_budget", "stage_total_actual", "stage_task_sheet_ids",
            "budget_source", "task_budget_id", "create_by_id", "create_date",
            "budget_material", "budget_labour", "budget_overhead", "budget_total",
            "actual_material", "actual_labour", "actual_overhead", "actual_total",
            "variance_material", "variance_labour", "variance_overhead", "variance_total",
            "pct_material", "pct_labour", "pct_overhead", "pct_total",
            "billed_amount", "paid_amount", "due_amount",
            "material_task_cost_line_ids", "bills_line_ids", "overhead_task_cost_line_ids", "consumption_line_ids",
            "project_budget_id", "project_sheet_ids", "project_po_line_ids",
            "pb_material", "pb_labour", "pb_overhead", "pb_total",
            "pb_actual_material", "pb_actual_labour", "pb_actual_overhead", "pb_actual_total",
            "pb_remaining_material", "pb_remaining_labour", "pb_remaining_overhead", "pb_remaining_total",
        ]);
        const isProject = sheet.sheet_type === "project";
        // a Project Cost Sheet covers every Cost Sheet of its project (bills, PO lines)
        const scopeIds = isProject ? [sheetId, ...(sheet.project_sheet_ids || [])] : [sheetId];
        if (isProject) {
            for (const cat of CATEGORIES) {
                sheet[`budget_${cat}`] = sheet[`pb_${cat}`];
                sheet[`actual_${cat}`] = sheet[`pb_actual_${cat}`];
                sheet[`variance_${cat}`] = sheet[`pb_remaining_${cat}`];
                sheet[`pct_${cat}`] = sheet[`pb_${cat}`] ? (sheet[`pb_actual_${cat}`] / sheet[`pb_${cat}`]) * 100 : 0;
            }
            sheet.budget_total = sheet.pb_total;
            sheet.actual_total = sheet.pb_actual_total;
            sheet.variance_total = sheet.pb_remaining_total;
            sheet.pct_total = sheet.pb_total ? (sheet.pb_actual_total / sheet.pb_total) * 100 : 0;
        }
        const [material, labour, overhead, consumed, bills, poLines, materialFromBills] = await Promise.all([
            this.orm.read("task.cost.line", sheet.material_task_cost_line_ids,
                ["product_id", "description", "quantity", "uom_id", "unit_price", "subtotal", "billed_qty", "billed_amount"]),
            this.orm.read("task.cost.line", sheet.bills_line_ids,
                ["product_id", "description", "quantity", "hours", "total_hours", "unit_price", "subtotal", "billed_amount"]),
            this.orm.read("task.cost.overhead", sheet.overhead_task_cost_line_ids,
                ["product_id", "description", "over_head_value", "billed_amount"]),
            this.orm.read("stock.transaction.line", sheet.consumption_line_ids,
                ["transaction_date", "transaction_id", "transaction_type", "product_id", "scrap_qty", "product_uom_id", "consumed_value"]),
            this.orm.searchRead("account.move", [
                ["move_type", "in", BILL_TYPES], ["state", "!=", "cancel"],
                ["invoice_line_ids.task_cost_sheet_id", "in", scopeIds],
            ], ["name", "partner_id", "invoice_date", "amount_total", "amount_residual", "state", "payment_state"], { order: "invoice_date desc" }),
            this.orm.searchRead("purchase.order.line", isProject
                ? [["id", "in", sheet.project_po_line_ids || []]]
                : [["task_cost_sheet_id", "=", sheetId], ["order_id.state", "!=", "cancel"]],
                ["order_id", "partner_id", "product_id", "product_qty", "qty_received", "qty_invoiced", "price_subtotal"]),
            sheet.company_id
                ? this._safe(this.orm.read("res.company", [sheet.company_id[0]], ["construction_material_actual_source"])
                    .then(([c]) => c.construction_material_actual_source === "bill"), false)
                : false,
        ]);
        this.state.sheet = {
            ...sheet,
            cats: CATEGORIES.map((cat) => ({
                key: cat, label: CATEGORY_LABELS[cat],
                budget: sheet[`budget_${cat}`], actual: sheet[`actual_${cat}`], variance: sheet[`variance_${cat}`],
                pct: Math.round(sheet[`pct_${cat}`] || 0), bar: this.barWidth(sheet[`actual_${cat}`], sheet[`budget_${cat}`]),
                source: cat === "material" && !materialFromBills ? _t("Site consumption (Stock Transactions) + bills of non-stock material") : _t("Posted vendor bills"),
            })),
            material, labour, overhead, consumed, bills, poLines,
            consumedTotal: this._sum(consumed, "consumed_value"),
            stageTaskSheets: this.sheets.filter((s) => (sheet.stage_task_sheet_ids || []).includes(s.id)),
            projectTaskSheets: isProject ? this.sheets.filter((s) => (sheet.project_sheet_ids || []).includes(s.id) && s.sheet_type === "task") : [],
            taskBudgets: isProject ? this.taskBudgets.filter((b) => b.project_id && b.project_id[0] === sheet.project_id[0] && b.state !== "rejected") : [],
            paidPct: sheet.billed_amount ? Math.round((sheet.paid_amount / sheet.billed_amount) * 100) : 0,
            stages: ["draft", "confirm", "approve", "done"].map((s) => ({ key: s, label: STAGE_LABELS[s], current: s === sheet.stage })),
        };
        if (isProject) {
            const posted = bills.filter((b) => b.state === "posted");
            const billed = this._sum(posted, "amount_total");
            const due = this._sum(posted, "amount_residual");
            Object.assign(this.state.sheet, {
                billed_amount: billed, paid_amount: billed - due, due_amount: due,
                paidPct: billed ? Math.round(((billed - due) / billed) * 100) : 0,
            });
        }
        this.state.sheetId = sheetId;
        this.state.view = "costsheet";
    }

    async sheetAction(method) {
        const result = await this.orm.call("task.cost.sheet", method, [[this.state.sheetId]]);
        if (result && typeof result === "object" && result.type) {
            return this.action.doAction(result);
        }
        await this.loadAll();
    }

    // ------------------------------------------------------------------
    // Tasks list + Task detail
    // ------------------------------------------------------------------

    _matchesSearch(...texts) {
        const search = this.state.search.trim().toLowerCase();
        return !search || texts.some((t) => (t || "").toLowerCase().includes(search));
    }

    _taskFigures(taskId) {
        const sheets = this.sheets.filter((s) => s.task_id && s.task_id[0] === taskId);
        const budget = this._sum(sheets, "budget_total");
        const actual = this._sum(sheets, "actual_total");
        return { sheets, budget, actual, variance: budget - actual, pct: this.pct(actual, budget), bar: this.barWidth(actual, budget), health: this.health(budget, actual) };
    }

    _stageKey(task) {
        // stages are shared across projects by name ("FINISHING" on two projects is one row)
        return task.stage_id ? task.stage_id[1] : "";
    }

    get _taskRowsAllStages() {
        const f = this.state.taskFilter;
        return this.tasks
            .filter((t) => (!f.project || t.project_id[0] === f.project) && (!f.openOnly || !t.is_closed)
                && this._matchesSearch(t.name, this.m2oName(t.project_id)))
            .map((t) => {
                const fig = this._taskFigures(t.id);
                const budget = this.taskBudgets.find((b) => b.task_id && b.task_id[0] === t.id && b.state !== "rejected");
                return {
                    ...t, ...fig, sheetCount: fig.sheets.length, budgetState: budget ? budget.state : false,
                    sheetCodes: fig.sheets.map((s) => this.sheetCode(s)).join(", "),
                    firstSheetId: fig.sheets.length ? fig.sheets[0].id : false,
                    over: (fig.budget && fig.actual > fig.budget) || (!fig.budget && fig.actual > 0),
                };
            })
            .sort((a, b) => Math.max(b.budget, b.actual) - Math.max(a.budget, a.actual) || a.name.localeCompare(b.name));
    }

    get taskRows() {
        const stage = this.state.taskFilter.stage;
        const rows = this._taskRowsAllStages;
        return stage === false ? rows : rows.filter((t) => this._stageKey(t) === stage);
    }

    get stageRows() {
        const groups = new Map();
        const project = this.state.taskFilter.project;
        const stageOrder = new Map();
        // every stage of the shown project(s) - also the ones no task is in yet
        for (const st of this.stages) {
            if (!stageOrder.has(st.name)) {
                stageOrder.set(st.name, st.sequence * 100000 + st.id);
            }
            if (!project || st.project_ids.includes(project)) {
                if (!groups.has(st.name)) {
                    groups.set(st.name, { key: st.name, label: st.name, sequence: stageOrder.get(st.name), tasks: [] });
                }
            }
        }
        for (const t of this._taskRowsAllStages) {
            const key = this._stageKey(t);
            if (!groups.has(key)) {
                groups.set(key, { key, label: key || _t("No stage"), sequence: key ? (stageOrder.get(key) ?? 9e12) : 1e13, tasks: [] });
            }
            groups.get(key).tasks.push(t);
        }
        const stageSheets = this.sheets.filter((s) => s.sheet_type === "stage" && s.stage_id
            && (!project || s.project_id[0] === project));
        return [...groups.values()].map((g) => {
            const withSheet = g.tasks.filter((t) => t.sheetCount);
            const own = stageSheets.filter((s) => s.stage_id[1] === g.key);
            const ownBudget = this._sum(own, "budget_total");
            const ownActual = this._sum(own, "actual_total");
            const budget = this._sum(g.tasks, "budget") + ownBudget;
            const actual = this._sum(g.tasks, "actual") + ownActual;
            return {
                ...g, count: g.tasks.length, withSheet: withSheet.length, without: g.tasks.length - withSheet.length,
                stageSheets: own, stageSheetCodes: own.map((s) => this.sheetCode(s)).join(", "),
                stageSheetActual: ownActual,
                canCreateStageSheet: !!project && !own.length && !!g.key
                    && this.stages.some((st) => st.name === g.key && st.project_ids.includes(project)),
                coverage: g.tasks.length ? Math.round((withSheet.length / g.tasks.length) * 100) + "%" : "0%",
                budget, actual, pct: this.pct(actual, budget), bar: this.barWidth(actual, budget),
                over: g.tasks.some((t) => t.over), active: this.state.taskFilter.stage === g.key,
            };
        }).sort((a, b) => a.sequence - b.sequence || a.label.localeCompare(b.label));
    }

    async createStageSheets() {
        const project = this.state.taskFilter.project;
        if (!project) {
            return;
        }
        await this.orm.call("project.project", "action_create_stage_cost_sheets", [[project]]);
        await this.loadAll();
    }

    setTaskStage(key) {
        this.state.taskFilter.stage = this.state.taskFilter.stage === key ? false : key;
    }

    get taskKpi() {
        const rows = this.taskRows;
        const budget = this._sum(rows, "budget");
        const actual = this._sum(rows, "actual");
        return {
            count: rows.length, budget, actual, variance: budget - actual, pct: this.pct(actual, budget),
            withSheet: rows.filter((r) => r.sheetCount).length,
            over: rows.filter((r) => r.over).length,
            late: rows.filter((r) => !r.is_closed && r.date_deadline && r.date_deadline < new Date().toISOString().slice(0, 10)).length,
        };
    }

    openTask(taskId) {
        const task = this.tasks.find((t) => t.id === taskId);
        if (!task) {
            return;
        }
        const fig = this._taskFigures(taskId);
        const byTask = (records, field = "task_id") => records.filter((r) => r[field] && r[field][0] === taskId);
        const pos = byTask(this.pos).filter((o) => o.state !== "cancel");
        const bills = byTask(this.bills).filter((b) => b.state !== "cancel");
        const posted = bills.filter((b) => b.state === "posted");
        const billed = this._sum(posted, "amount_total");
        const due = this._sum(posted.filter((b) => this._isUnpaid(b)), "amount_residual");
        const budgets = byTask(this.taskBudgets);
        this.state.task = {
            ...task, ...fig,
            budgets,
            subtasks: this.tasks.filter((t) => t.parent_id && t.parent_id[0] === taskId),
            kpis: [
                { label: _t("Budget"), value: this.money(fig.budget), note: _t("%s cost sheets", fig.sheets.length) },
                { label: _t("Actual"), value: this.money(fig.actual), note: _t("Bills + site consumption") },
                { label: _t("Variance"), value: this.money(fig.variance), note: fig.variance < 0 ? _t("Over budget") : _t("Under budget"), tone: fig.variance < 0 ? "o_cd2_text_over" : "o_cd2_text_ok" },
                { label: _t("Used"), value: `${fig.pct}%`, note: fig.health.label },
                { label: _t("Committed (PO)"), value: this.money(this._sum(pos.filter((o) => ["purchase", "done"].includes(o.state)), "amount_total")), note: _t("%s orders", pos.length) },
                { label: _t("Billed"), value: this.money(billed), note: _t("%s posted bills", posted.length) },
                { label: _t("Due"), value: this.money(due), note: _t("Unpaid bills"), tone: due ? "o_cd2_text_over" : "" },
                { label: _t("Task Budget"), value: budgets.length ? this.money(this._sum(budgets.filter((b) => b.state !== "rejected"), "total")) : "–", note: budgets.length ? this.budgetStateLabel(budgets[0].state) : _t("No Task Budget") },
            ],
            categories: CATEGORIES.map((cat) => {
                const b = this._sum(fig.sheets, `budget_${cat}`);
                const a = this._sum(fig.sheets, `actual_${cat}`);
                return { key: cat, label: CATEGORY_LABELS[cat], budget: b, actual: a, variance: b - a, pct: this.pct(a, b), bar: this.barWidth(a, b) };
            }),
            pos, bills,
            stock: byTask(this.stockLines, "construction_task_id"),
            subcontracts: byTask(this.subcontracts),
            inspections: byTask(this.inspections),
            instructions: byTask(this.instructions),
        };
        this.state.taskId = taskId;
        this.state.view = "task";
    }

    onTaskProjectFilter(ev) {
        this.state.taskFilter.project = ev.target.value ? Number(ev.target.value) : false;
        this.state.taskFilter.stage = false;
    }

    setOpenOnly(value) {
        this.state.taskFilter.openOnly = value;
    }

    newTaskCostSheetFor(task) {
        this.action.doAction({
            type: "ir.actions.act_window", name: _t("New Task Cost Sheet"), res_model: "task.cost.sheet",
            views: [[false, "form"]], target: "current",
            context: { default_project_id: task.project_id[0], default_task_id: task.id, default_sheet_type: "task" },
        });
    }

    // ------------------------------------------------------------------
    // Cost Sheets list
    // ------------------------------------------------------------------

    get sheetRows() {
        const f = this.state.sheetFilter;
        return this.sheets
            .filter((s) => (f.type === "all" || s.sheet_type === f.type) && (!f.stage || s.stage === f.stage)
                && this._matchesSearch(s.name, s.sequence, this.m2oName(s.project_id), this.m2oName(s.task_id), this.m2oName(s.stage_id)))
            .map((s) => {
                const f = this.sheetFig(s);
                return {
                    ...s, code: this.sheetCode(s), fig: f, health: this.health(f.budget, f.actual),
                    pct: this.pct(f.actual, f.budget), bar: this.barWidth(f.actual, f.budget),
                    over: (f.budget && f.actual > f.budget) || (!f.budget && f.actual > 0),
                    taskSheetCount: s.sheet_type === "project"
                        ? this.sheets.filter((x) => x.sheet_type === "task" && x.project_id && x.project_id[0] === s.project_id[0]).length : 0,
                };
            })
            .sort((a, b) => (a.project_id[1] || "").localeCompare(b.project_id[1] || "")
                || (["project", "stage", "task"].indexOf(a.sheet_type) - ["project", "stage", "task"].indexOf(b.sheet_type)));
    }

    get sheetKpi() {
        const rows = this.sheetRows;
        // project sheets carry the whole project: summed alone, or else the other sheets' own figures
        const counted = this.state.sheetFilter.type === "project" ? rows : rows.filter((r) => r.sheet_type !== "project");
        const budget = counted.reduce((t, r) => t + (this.state.sheetFilter.type === "project" ? r.fig.budget : r.budget_total || 0), 0);
        const actual = counted.reduce((t, r) => t + (this.state.sheetFilter.type === "project" ? r.fig.actual : r.actual_total || 0), 0);
        const stages = ["draft", "confirm", "approve", "done"].map((st) => ({
            key: st, label: STAGE_LABELS[st], count: rows.filter((r) => r.stage === st).length,
        }));
        return {
            count: rows.length, budget, actual, variance: budget - actual, pct: this.pct(actual, budget),
            over: rows.filter((r) => r.over).length, stages,
            projectSheets: rows.filter((r) => r.sheet_type === "project").length,
            stageSheets: rows.filter((r) => r.sheet_type === "stage").length,
        };
    }

    setSheetType(type) {
        this.state.sheetFilter.type = type;
    }

    setSheetStage(stage) {
        this.state.sheetFilter.stage = this.state.sheetFilter.stage === stage ? "" : stage;
    }

    // ------------------------------------------------------------------
    // Budgets
    // ------------------------------------------------------------------

    get budgetData() {
        const projectRows = this.projectBudgets
            .filter((b) => this._matchesSearch(b.name, this.m2oName(b.project_id)))
            .map((b) => {
                const sheets = this._ofProject(this.sheets, b.project_id[0]);
                const actual = this._sum(sheets, "actual_total");
                const projectSheet = sheets.find((s) => s.sheet_type === "project");
                return {
                    ...b, actual, projectSheetId: projectSheet ? projectSheet.id : false,
                    taskSheetCount: sheets.filter((s) => s.sheet_type === "task").length, pct: this.pct(actual, b.total_budget), bar: this.barWidth(actual, b.total_budget),
                    allocatedBar: this.barWidth(b.task_total, b.total_budget),
                    over: b.total_budget && actual > b.total_budget,
                };
            });
        const taskRows = this.taskBudgets
            .filter((b) => this._matchesSearch(b.name, this.m2oName(b.project_id), this.m2oName(b.task_id)))
            .map((b) => {
                const fig = b.task_id ? this._taskFigures(b.task_id[0]) : { actual: 0, sheets: [] };
                return {
                    ...b, actual: fig.actual, variance: b.total - fig.actual, pct: this.pct(fig.actual, b.total),
                    bar: this.barWidth(fig.actual, b.total), over: b.total && fig.actual > b.total,
                    hasSheet: fig.sheets.length > 0,
                    sheetId: fig.sheets.length ? fig.sheets[0].id : false,
                };
            });
        const live = (rows) => rows.filter((b) => b.state !== "rejected");
        const projectTotal = this._sum(live(projectRows), "total_budget");
        const allocated = this._sum(live(projectRows), "task_total");
        return {
            projectRows, taskRows,
            kpis: [
                { label: _t("Project budgets"), value: this.money(projectTotal), note: _t("%s budgets", live(projectRows).length) },
                { label: _t("Allocated to tasks"), value: this.money(allocated), note: _t("%s of project budgets", `${this.pct(allocated, projectTotal)}%`) },
                { label: _t("Unallocated"), value: this.money(projectTotal - allocated), note: _t("Still to give to tasks"), tone: projectTotal - allocated < 0 ? "o_cd2_text_over" : "" },
                { label: _t("Over-allocated projects"), value: live(projectRows).filter((b) => b.is_overrun).length, note: _t("Task budgets above project budget"), tone: live(projectRows).some((b) => b.is_overrun) ? "o_cd2_text_over" : "" },
                { label: _t("Task budgets"), value: live(taskRows).length, note: _t("%s approved", taskRows.filter((b) => b.state === "approved").length) },
                { label: _t("Task budget total"), value: this.money(this._sum(live(taskRows), "total")), note: _t("Actual %s", this.money(this._sum(live(taskRows), "actual"))) },
                { label: _t("Tasks over budget"), value: live(taskRows).filter((b) => b.over).length, note: _t("Actual above Task Budget"), tone: live(taskRows).some((b) => b.over) ? "o_cd2_text_over" : "" },
                { label: _t("Tasks without budget"), value: this.tasks.filter((t) => !t.is_closed && !this.taskBudgets.some((b) => b.task_id && b.task_id[0] === t.id)).length, note: _t("Open tasks") },
            ],
        };
    }

    budgetStateLabel(state) {
        return { draft: _t("Draft"), confirmed: _t("Confirmed"), confirm: _t("Confirmed"), approved: _t("Approved"), rejected: _t("Rejected") }[state] || state;
    }

    budgetStateTone(state) {
        return { approved: "o_cd2_tone_ok", confirmed: "o_cd2_tone_watch", confirm: "o_cd2_tone_watch", rejected: "o_cd2_tone_over" }[state] || "o_cd2_tone_muted";
    }

    newBudget(model) {
        this.action.doAction({
            type: "ir.actions.act_window", name: model === "project.budget" ? _t("New Project Budget") : _t("New Task Budget"),
            res_model: model, views: [[false, "form"]], target: "current",
        });
    }

    // ------------------------------------------------------------------
    // Navigation
    // ------------------------------------------------------------------

    get navGroups() {
        const view = this.state.view;
        const unpaid = this.bills.filter((b) => this._isUnpaid(b)).length;
        const openInsp = this.inspections.filter((i) => ["draft", "confirm", "process"].includes(i.state)).length;
        const groups = [
            { id: "dash", label: _t("Dashboard"), items: [["overview", _t("Overview")]] },
            { id: "proj", label: _t("Projects"), items: [
                ["projects", _t("Projects"), this.projects.length],
                ["tasks", _t("Tasks"), this.tasks.filter((t) => !t.is_closed).length],
                ["costsheets", _t("Cost Sheets"), this.sheets.filter((s) => s.sheet_type === "project").length],
                ["budgets", _t("Budgets")],
            ] },
            { id: "buy", label: _t("Procurement"), items: [
                ["requisitions", _t("Material Requisitions"), this.requisitionCount],
                ["po", _t("Purchase Orders"), this.pos.filter((o) => o.state !== "cancel").length],
                ["bills", _t("Vendor Bills"), unpaid, "warn"],
            ] },
            { id: "site", label: _t("Site & Stock"), items: [
                ["issue", _t("Issue Requisitions"), this.issueCount],
                ["stock", _t("Stock Transactions")],
                ["material", _t("Site Material")],
            ] },
            { id: "exec", label: _t("Execution"), items: [
                ["subcontracts", _t("Subcontracts"), this.subcontracts.length],
                ["inspections", _t("Inspections"), openInsp, "warn"],
                ["instructions", _t("Instructions"), this.instructions.filter((i) => ["start", "pause"].includes(i.state)).length],
            ] },
            { id: "rep", label: _t("Reports"), items: [
                ["analysis", _t("Cost Analysis")],
                ["taskwise", _t("Task-wise Cost")],
                ["ledger", _t("Contractor Ledger")],
                ["poregister", _t("PO Register")],
            ] },
        ];
        const activeKey = {
            overview: "overview", project: "projects", costsheet: "costsheets", sheets: "costsheets",
            tasks: "tasks", task: "tasks", budgets: "budgets",
        }[view];
        return groups.map((g) => ({
            ...g,
            open: !this.state.closedGroups[g.id],
            items: g.items.map(([key, label, badge, tone]) => ({
                key, label, icon: ICONS[key], badge: badge || 0, warn: tone === "warn" && badge > 0,
                active: key === activeKey,
            })),
        }));
    }

    toggleGroup(id) {
        this.state.closedGroups[id] = !this.state.closedGroups[id];
    }

    onNav(key) {
        if (key === "overview") {
            this.state.view = "overview";
        } else if (key === "projects") {
            const first = this.state.projectId || this.projectRows[0]?.id || this.projects[0]?.id;
            if (first) {
                this.openProject(first);
            }
        } else if (key === "tasks") {
            this.state.view = "tasks";
        } else if (key === "costsheets") {
            this.state.view = "sheets";
        } else if (key === "budgets") {
            this.state.view = "budgets";
        } else {
            this.openNav(key);
        }
    }

    openNav(key, extraDomain = []) {
        const xmlActions = {
            costsheets: "construction_costing.action_job_cost_sheet",
            material: "construction_cost_control.action_site_material",
            analysis: "construction_cost_control.action_cost_analysis",
            taskwise: "construction_reports.action_task_cost_report",
            ledger: "construction_reports.action_contractor_ledger",
            poregister: "construction_reports.action_po_register",
        };
        if (xmlActions[key] && !extraDomain.length) {
            return this.action.doAction(xmlActions[key]);
        }
        const projectDomain = [["project_id", "!=", false]];
        const lists = {
            tasks: ["project.task", _t("Tasks"), [...projectDomain, ["is_closed", "=", false]]],
            costsheets: ["task.cost.sheet", _t("Cost Sheets"), []],
            budgets: ["project.budget", _t("Project Budgets"), []],
            requisitions: ["material.purchase.requisition", _t("Material Requisitions"), projectDomain],
            po: ["purchase.order", _t("Purchase Orders"), projectDomain],
            bills: ["account.move", _t("Vendor Bills"), [["move_type", "in", BILL_TYPES], ...projectDomain]],
            issue: ["issue.requistion", _t("Issue Requisitions"), projectDomain],
            stock: ["stock.transaction", _t("Stock Transactions"), projectDomain],
            subcontracts: ["task.subcontract", _t("Subcontracts"), []],
            inspections: ["task.inspection", _t("Inspections"), []],
            instructions: ["task.instruction.details", _t("Instructions"), []],
        };
        const [model, name, domain] = lists[key];
        this.action.doAction({
            type: "ir.actions.act_window", name, res_model: model,
            views: [[false, "list"], [false, "form"]], target: "current",
            domain: [...domain, ...extraDomain],
            context: key === "bills" ? { default_move_type: "in_invoice" } : {},
        });
    }

    openProjectsList() {
        this.action.doAction({
            type: "ir.actions.act_window", name: _t("Projects"), res_model: "project.project",
            views: [[false, "kanban"], [false, "list"], [false, "form"]], target: "current",
        });
    }

    onCreate() {
        this.action.doAction({
            type: "ir.actions.act_window", name: _t("New Cost Sheet"), res_model: "task.cost.sheet",
            views: [[false, "form"]], target: "current",
        });
    }

    async openProjectCostSheet() {
        if (this.state.project.projectSheet) {
            return this.openSheet(this.state.project.projectSheet.id);
        }
        const action = await this.orm.call("project.project", "action_open_project_cost_sheet", [[this.state.projectId]]);
        return this.action.doAction(action);
    }

    openProjectBudget() {
        const pb = this.state.project.projectBudget;
        if (pb) {
            return this._openForm("project.budget", pb.id);
        }
        this.action.doAction({
            type: "ir.actions.act_window", name: _t("New Project Budget"), res_model: "project.budget",
            views: [[false, "form"]], target: "current",
            context: { default_project_id: this.state.projectId, default_name: _t("%s Budget", this.state.project.name) },
        });
    }

    newTaskCostSheet() {
        this.action.doAction({
            type: "ir.actions.act_window", name: _t("New Task Cost Sheet"), res_model: "task.cost.sheet",
            views: [[false, "form"]], target: "current",
            context: { default_project_id: this.state.projectId, default_sheet_type: "task" },
        });
    }

    _openForm(model, id) {
        this.action.doAction({
            type: "ir.actions.act_window", res_model: model, res_id: id,
            views: [[false, "form"]], target: "current",
        });
    }

    openForm(model, id) {
        this._openForm(model, id);
    }

    onSearch(ev) {
        this.state.search = ev.target.value;
        if (!["overview", "tasks", "sheets", "budgets"].includes(this.state.view)) {
            this.state.view = "overview";
        }
    }

    onProjectFilter(ev) {
        this.state.projectFilter = ev.target.value ? Number(ev.target.value) : false;
    }

    onProjectSwitch(ev) {
        this.openProject(Number(ev.target.value));
    }

    setScope(scope) {
        this.state.scope = scope;
    }

    toggleNotifications() {
        this.state.notificationsOpen = !this.state.notificationsOpen;
    }

    onAlert(alert) {
        this.state.notificationsOpen = false;
        alert.open();
    }
}

registry.category("actions").add("construction_dashboard.dashboard", ConstructionDashboard);
