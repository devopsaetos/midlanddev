# TEMPORARY: annotated (red box) screenshots for the construction flow guide - removed after use
import json

from odoo.tests import HttpCase, tagged

JS = r"""
const wait = (sel, t = 40000) => new Promise((res, rej) => { const s = Date.now(); const i = setInterval(() => {
    const e = document.querySelector(sel); if (e) { clearInterval(i); res(e); } else if (Date.now() - s > t) { clearInterval(i); rej(new Error('timeout ' + sel)); } }, 100); });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const visible = (e) => e && e.offsetParent !== null && e.getBoundingClientRect().width > 0;
const byText = (sel, text) => [...document.querySelectorAll(sel)].find((e) => visible(e) && e.textContent.trim().includes(text));
const clickText = async (sel, text) => { const el = byText(sel, text); if (!el) { throw new Error('no ' + sel + ' ' + text); } el.click(); await sleep(900); };
const setSelect = async (sel, value) => { const s = document.querySelector(sel); s.value = String(value); s.dispatchEvent(new Event('change', { bubbles: true })); await sleep(700); };
const typeIn = async (sel, value) => { const s = document.querySelector(sel); s.value = value; s.dispatchEvent(new Event('input', { bubbles: true })); await sleep(600); };
const find = (kind, a, b) => {
    if (kind === 'f') {
        const w = [...document.querySelectorAll('.o_form_view .o_field_widget[name="' + a + '"]')].find(visible);
        if (!w) { return null; }
        const cell = w.closest('.o_cell') || w;
        const prev = cell.previousElementSibling;
        return (prev && prev.querySelector('.o_form_label')) ? [prev, cell] : [cell];
    }
    if (kind === 't') { const e = byText(a, b); return e ? [e] : null; }
    if (kind === 'c') { const e = byText(a, b); return e ? [e.closest(b === '' ? '*' : 'div')] : null; }
    const e = [...document.querySelectorAll(a)].find(visible); return e ? [e] : null;
};
const missing = [];
const mark = (n, kind, a, b, label) => {
    const els = find(kind, a, b);
    if (!els) { missing.push(n + ':' + a + (b ? '|' + b : '')); return; }
    const rs = els.map((e) => e.getBoundingClientRect());
    const x1 = Math.min(...rs.map((r) => r.left)) - 4, y1 = Math.min(...rs.map((r) => r.top)) - 4;
    const x2 = Math.max(...rs.map((r) => r.right)) + 4, y2 = Math.max(...rs.map((r) => r.bottom)) + 4;
    const box = document.createElement('div');
    box.style.cssText = `position:fixed;left:${x1}px;top:${y1}px;width:${x2 - x1}px;height:${y2 - y1}px;border:3px solid #E00000;border-radius:6px;z-index:99999;pointer-events:none;box-shadow:0 0 0 2px rgba(255,255,255,.7);`;
    const tag = document.createElement('div');
    tag.textContent = n + (label ? '  ' + label : '');
    const top = y1 - 24 < 2 ? y2 + 2 : y1 - 24;
    tag.style.cssText = `position:fixed;left:${Math.max(2, x1)}px;top:${top}px;background:#E00000;color:#fff;font:700 13px Arial,sans-serif;padding:3px 8px;border-radius:4px;z-index:100000;white-space:nowrap;pointer-events:none;`;
    document.body.appendChild(box); document.body.appendChild(tag);
};
const scrollTo = async (sel, text) => { const e = text ? byText(sel, text) : [...document.querySelectorAll(sel)].find(visible); if (e) { e.scrollIntoView({ block: 'start' }); await sleep(500); } };
"""
FORM = '.o_form_view .o_form_sheet_bg'
DASH = '/odoo/action-construction_dashboard.action_construction_dashboard'

# (name, url, ready selector, js before marking, [(kind, a, b, label), ...])
STEPS = [
    ('01_project', '/odoo/project.project/14', FORM, '', [
        ('s', 'button[name="action_create_stage_cost_sheets"]', '', 'Create Stage Cost Sheets'),
        ('s', '.oe_button_box', '', 'Cost Sheets, Budget, Bills, Actual / Budget'),
        ('f', 'name', '', 'Project'),
    ]),
    ('02_task_kanban', '/odoo/project', '.o_kanban_record', "await clickText('.o_kanban_record', 'DEMO Sahar Heights'); await wait('.o_kanban_group .o_kanban_record'); await sleep(800);", [
        ('t', '.o_kanban_header', 'DEMO Grey Structure', 'Stage (phase)'),
        ('t', '.o_kanban_record .badge', 'COST/0032', 'Task has a Cost Sheet'),
        ('t', '.o_kanban_record .badge', 'No Cost Sheet', 'No Cost Sheet yet'),
    ]),
    ('03_task', '/odoo/project.task/43', FORM, '', [
        ('s', '.o_form_statusbar .o_statusbar_buttons', '', 'Create requisitions, stock, subcontract, inspection'),
        ('s', '.oe_button_box', '', 'Cost Sheet, Task Budget, PO, Actual / Budget'),
        ('f', 'stage_id', '', 'Stage'),
    ]),
    ('04_project_budget', '/odoo/project.budget/4', FORM, '', [
        ('s', '.o_statusbar_status', '', 'Confirm > Approve'),
        ('f', 'total_budget', '', 'Project ceiling'),
        ('f', 'remaining_total', '', 'Not given to tasks yet'),
        ('s', 'button[name="action_generate_cost_sheets"]', '', 'Generate Cost Sheets'),
    ]),
    ('05_task_budget', '/odoo/task.budget/12', FORM, '', [
        ('s', '.o_statusbar_status', '', 'Approve = Cost Sheet is created'),
        ('f', 'task_id', '', 'Task'),
        ('f', 'total', '', 'Task budget'),
        ('s', '.o_notebook', '', 'Material / Labour lines'),
    ]),
    ('06_task_cost_sheet', '/odoo/task.cost.sheet/29', FORM, '', [
        ('f', 'sheet_type', '', 'Task / Stage / Project'),
        ('t', '.o_form_sheet table', 'Consumed', 'Budget vs Actual'),
        ('s', '.o_statusbar_status', '', 'Draft > Confirmed > Approved > Done'),
        ('s', 'button[name="action_create_purchase_order"]', '', 'Create PO'),
    ]),
    ('07_project_cost_sheet', '/odoo/task.cost.sheet/32', FORM, '', [
        ('f', 'sheet_type', '', 'For = Project (no task)'),
        ('t', '.o_form_sheet table', 'Consumed', 'Budget vs Actual'),
    ]),
    ('08_stage_form', '/odoo/project.task.type/60', FORM, '', [
        ('t', 'h5', 'Stage Cost Sheet', 'Stage Cost Sheet part'),
        ('s', '.o_field_widget[name="stage_cost_sheet_ids"] .o_data_row', '', 'Sheet of this stage'),
        ('s', 'button[name="action_create_purchase_order"]', '', 'Create PO'),
        ('s', 'button[name="action_create_bill"]', '', 'Create Bill'),
    ]),
    ('09_stage_cost_sheet', '/odoo/task.cost.sheet/63', FORM, "await clickText('.o_notebook .nav-link', 'Tasks in this Stage');", [
        ('f', 'sheet_type', '', 'For = Stage'),
        ('f', 'stage_id', '', 'Stage'),
        ('t', '.o_form_sheet table', 'Consumed', 'Budget vs Actual of the stage'),
        ('t', '.o_notebook .nav-link', 'Tasks in this Stage', 'Tasks of this stage'),
    ]),
    ('10_purchase_order', '/odoo/purchase.order/29', FORM, '', [
        ('f', 'is_cost_sheet', '', 'Tick Cost Sheet'),
        ('f', 'project_id', '', 'Project'),
        ('f', 'construction_stage_id', '', 'Stage'),
        ('f', 'task_id', '', 'Task'),
        ('f', 'task_cost_sheet_id', '', 'Cost Sheet (auto)'),
        ('s', '.o_field_widget[name="order_line"]', '', 'Lines carry the Cost Sheet'),
    ]),
    ('11_receipt', '/odoo/stock.picking/15', FORM, '', [
        ('s', '.o_statusbar_status', '', 'Validate = Done'),
        ('f', 'location_dest_id', '', 'Site warehouse'),
        ('s', '.o_field_widget[name="move_ids"]', '', 'Received quantities'),
    ]),
    ('12_material_bill', '/odoo/account.move/368', FORM, '', [
        ('f', 'project_id', '', 'Project'),
        ('f', 'construction_stage_id', '', 'Stage'),
        ('f', 'task_cost_sheet_id', '', 'Cost Sheet'),
        ('s', '.o_field_widget[name="invoice_line_ids"]', '', 'Category = Material'),
        ('s', '.ribbon', '', 'Paid'),
    ]),
    ('13_issue_requisition', '/odoo/issue.requistion/4', FORM, '', [
        ('f', 'operation_type', '', 'Operation = Consumption'),
        ('f', 'location_id', '', 'From site stock'),
        ('s', '.o_field_widget[name="line_ids"]', '', 'Items + Cost Sheet'),
        ('s', '.o_statusbar_status', '', 'Valid > Issued'),
    ]),
    ('14_stock_transaction', '/odoo/stock.transaction/27', FORM, '', [
        ('s', '.o_statusbar_status', '', 'Done'),
        ('f', 'task_id', '', 'Task'),
        ('s', '.o_field_widget[name="line_ids"]', '', 'Consumed value goes to the Cost Sheet'),
    ]),
    ('15_labour_bill', '/odoo/account.move/376', FORM, '', [
        ('f', 'task_id', '', 'Task'),
        ('f', 'task_cost_sheet_id', '', 'Cost Sheet'),
        ('s', '.o_field_widget[name="invoice_line_ids"]', '', 'Category = Labour'),
    ]),
    ('16_project_overhead_bill', '/odoo/account.move/379', FORM, '', [
        ('f', 'project_id', '', 'Only Project'),
        ('f', 'task_cost_sheet_id', '', 'Project Cost Sheet'),
        ('s', '.o_field_widget[name="invoice_line_ids"]', '', 'Category = Overhead'),
    ]),
    ('17_stage_po', '/odoo/purchase.order/33', FORM, '', [
        ('f', 'construction_stage_id', '', 'Stage'),
        ('f', 'task_id', '', 'No Task'),
        ('f', 'task_cost_sheet_id', '', 'Stage Cost Sheet'),
    ]),
    ('18_stage_bill', '/odoo/account.move/387', FORM, '', [
        ('f', 'construction_stage_id', '', 'Stage'),
        ('f', 'task_cost_sheet_id', '', 'Stage Cost Sheet'),
        ('s', '.o_field_widget[name="invoice_line_ids"]', '', 'Line on the stage'),
    ]),
    ('19_over_budget', '/odoo/task.cost.sheet/31', FORM, '', [
        ('t', '.o_form_sheet table', 'Consumed', 'Actual is more than Budget'),
    ]),
    ('20_subcontract', '/odoo/task.subcontract/3', FORM, '', [
        ('f', 'assigned_to', '', 'Sub contractor'),
        ('s', '.o_statusbar_status', '', 'Draft > Valid > Confirmed'),
        ('s', '.oe_button_box', '', 'Its Cost Sheet'),
    ]),
    ('21_inspection', '/odoo/task.inspection/3', FORM, '', [
        ('f', 'inspection_result_id', '', 'Result'),
        ('s', '.o_statusbar_status', '', 'Completed'),
    ]),
    ('22_instruction', '/odoo/task.instruction.details/2', FORM, '', [
        ('s', '.o_form_statusbar', '', 'Start / Pause / Finish'),
        ('f', 'task_id', '', 'Task'),
    ]),
    ('23_dash_overview', DASH, '.o_cd2_main h1', "await setSelect('.o_cd2_top select', 14);", [
        ('s', '.o_cd2_nav', '', 'Menu'),
        ('s', '.o_cd2_seg', '', 'All / Project / Stage / Task sheets'),
        ('s', '.o_cd2_grid_4', '', 'Budget, Actual, Variance, % used'),
    ]),
    ('24_dash_project', DASH, '.o_cd2_main h1', "await clickText('.o_cd2_table a.o_cd2_strong', 'DEMO Sahar Heights'); await wait('.o_cd2_card_accent');", [
        ('s', '.o_cd2_grid_ops', '', 'Project totals'),
        ('s', '.o_cd2_card_accent', '', 'Project Cost Sheet'),
        ('t', '.o_cd2_card', 'Task Cost Sheets', 'Task Cost Sheets'),
    ]),
    ('25_dash_project_stage', DASH, '.o_cd2_main h1', "await clickText('.o_cd2_table a.o_cd2_strong', 'DEMO Sahar Heights'); await wait('.o_cd2_card_accent'); await scrollTo('.o_cd2_card h2', 'Stage Cost Sheets');", [
        ('t', 'section.o_cd2_card', 'Stage Cost Sheets', 'Stage Cost Sheets'),
    ]),
    ('26_dash_by_stage', DASH, '.o_cd2_main h1', "await clickText('.o_cd2_item', 'Tasks'); await setSelect('.o_cd2_top select', 14); await clickText('.o_cd2_table tbody tr', 'DEMO Finishing');", [
        ('t', 'section.o_cd2_card', 'By stage', 'Tasks per stage'),
        ('t', '.o_cd2_tag', 'No Cost Sheet', 'Task without Cost Sheet'),
    ]),
    ('27_dash_cost_sheet', DASH, '.o_cd2_main h1', "await clickText('.o_cd2_item', 'Cost Sheets'); await typeIn('.o_cd2_search input', 'DEMO'); await clickText('.o_cd2_table tbody tr', 'COST/0032'); await wait('.o_cd2_stages'); await scrollTo('.o_cd2_card h2', 'Budget vs Actual');", [
        ('t', 'section.o_cd2_grid_sheets .o_cd2_card', 'Budget vs Actual', 'Where Actual comes from'),
        ('t', 'section.o_cd2_card', 'Material consumed', 'Material used at site'),
    ]),
    ('28_dash_budgets', DASH, '.o_cd2_main h1', "await clickText('.o_cd2_item', 'Budgets'); await typeIn('.o_cd2_search input', 'DEMO');", [
        ('s', '.o_cd2_grid_ops', '', 'Budget totals'),
        ('t', 'section.o_cd2_card', 'Project Budgets', 'Project Budgets'),
    ]),
    ('29_cost_analysis', '/odoo/action-construction_cost_control.action_cost_analysis', '.o_pivot, .o_list_view', '', [
        ('s', '.o_pivot table, .o_list_table', '', 'Budget / Actual / Variance per category'),
    ]),
]


@tagged('post_install', '-at_install', 'cd_guide_tmp')
class TestGuideShots(HttpCase):
    browser_size = '1440x1050'

    def setUp(self):
        super().setUp()
        self.env.ref('base.user_admin').password = 'admin'


def _make(url, ready, pre, marks):
    calls = ''.join("mark(%d, %s, %s, %s, %s);" % (i, json.dumps(k), json.dumps(a), json.dumps(b), json.dumps(lbl))
                    for i, (k, a, b, lbl) in enumerate(marks, 1))

    def test(self):
        code = JS + ("(async () => { await wait(%s); await sleep(1300); %s await sleep(400); %s"
                     " if (missing.length) { console.log('MISSING ' + missing.join(' ; ')); }"
                     " await sleep(500); console.error('SNAPSHOT_FOR_REVIEW'); })()"
                     ".catch((e) => console.error('STEP FAILED: ' + e.message));") % (json.dumps(ready), pre, calls)
        with self.assertRaises(AssertionError):
            self.browser_js(url, code, login='admin', timeout=180)
    return test


for _name, _url, _ready, _pre, _marks in STEPS:
    setattr(TestGuideShots, 'test_%s' % _name, _make(_url, _ready, _pre, _marks))
