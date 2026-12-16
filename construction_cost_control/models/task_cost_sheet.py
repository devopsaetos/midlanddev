# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.construction_budget.models.budget_sync import SYNC_KEY, sync_budget_lines

CATEGORIES = ('material', 'labour', 'overhead')
# a change to any of these on a Cost Sheet is copied to the Task / Project Budget
SHEET_SYNC_FIELDS = ('material_task_cost_line_ids', 'bills_line_ids', 'overhead_task_cost_line_ids',
                     'task_id', 'project_id', 'sheet_type')


class TaskCostSheet(models.Model):
    _inherit = 'task.cost.sheet'

    # ── Budget: the task's own non-rejected Task Budget, or - when the task has none (or it
    # is still empty) - this Cost Sheet's planned totals ─────────────────────────────────
    task_budget_id = fields.Many2one('task.budget', string='Task Budget', compute='_compute_budget_actual')
    budget_source = fields.Selection([
        ('task_budget', 'Task Budget'),
        ('cost_sheet', 'Cost Sheet Plan'),
    ], string='Budget From', compute='_compute_budget_actual')
    budget_material = fields.Monetary(string='Budget Material', compute='_compute_budget_actual')
    budget_labour = fields.Monetary(string='Budget Labour', compute='_compute_budget_actual')
    budget_overhead = fields.Monetary(string='Budget Overhead', compute='_compute_budget_actual')
    budget_total = fields.Monetary(string='Budget Total', compute='_compute_budget_actual')
    # ── Actual (posted bills for labour/overhead, site consumption for material,
    # posted Misc journal entries for any category) ──
    actual_material = fields.Monetary(string='Actual Material', compute='_compute_budget_actual')
    actual_labour = fields.Monetary(string='Actual Labour', compute='_compute_budget_actual')
    actual_overhead = fields.Monetary(string='Actual Overhead', compute='_compute_budget_actual')
    actual_total = fields.Monetary(string='Actual Total', compute='_compute_budget_actual')
    # ── Variance = Budget - Actual (negative = over budget) ────────────────────
    variance_material = fields.Monetary(string='Variance Material', compute='_compute_budget_actual')
    variance_labour = fields.Monetary(string='Variance Labour', compute='_compute_budget_actual')
    variance_overhead = fields.Monetary(string='Variance Overhead', compute='_compute_budget_actual')
    variance_total = fields.Monetary(string='Variance Total', compute='_compute_budget_actual')
    pct_material = fields.Float(string='% Material', compute='_compute_budget_actual')
    pct_labour = fields.Float(string='% Labour', compute='_compute_budget_actual')
    pct_overhead = fields.Float(string='% Overhead', compute='_compute_budget_actual')
    pct_total = fields.Float(string='% Consumed', compute='_compute_budget_actual')
    # ── Labour/overhead bills: billed / paid / due (payment never touches Actual) ──
    billed_amount = fields.Monetary(string='Billed', compute='_compute_bill_status')
    paid_amount = fields.Monetary(string='Paid', compute='_compute_bill_status')
    due_amount = fields.Monetary(string='Due', compute='_compute_bill_status')
    # ── all vendor bills (any category, not cancelled) booked on this Cost Sheet ──
    vendor_bill_count = fields.Integer(string='Vendor Bills', compute='_compute_vendor_bills')
    vendor_billed_amount = fields.Monetary(string='Billed (posted)', compute='_compute_vendor_bills')
    # ── Stage Cost Sheet: the tasks now in that stage and their own Task Cost Sheets ──
    stage_task_count = fields.Integer(string='Tasks in Stage', compute='_compute_stage_tasks')
    stage_task_sheet_ids = fields.Many2many('task.cost.sheet', string='Task Cost Sheets in Stage',
                                            compute='_compute_stage_tasks')
    stage_tasks_without_sheet = fields.Integer(string='Tasks without Cost Sheet', compute='_compute_stage_tasks')
    stage_tasks_budget = fields.Monetary(string='Tasks Budget', compute='_compute_stage_tasks')
    stage_tasks_actual = fields.Monetary(string='Tasks Actual', compute='_compute_stage_tasks')
    stage_total_budget = fields.Monetary(string='Stage Total Budget', compute='_compute_stage_tasks',
                                         help='This Stage Cost Sheet + the Task Cost Sheets of the tasks in the stage.')
    stage_total_actual = fields.Monetary(string='Stage Total Actual', compute='_compute_stage_tasks')
    # ── Project Cost Sheet: the whole project - its Project Budget (every task's approved
    # lines) and every Cost Sheet of the project (tasks, stages and this one) ──
    project_budget_id = fields.Many2one('project.budget', string='Project Budget',
                                        compute='_compute_project_rollup')
    project_budget_line_ids = fields.Many2many(
        'project.budget.material.line', string='Project Budget Lines', compute='_compute_project_rollup')
    project_sheet_ids = fields.Many2many('task.cost.sheet', 'task_cost_sheet_project_rollup_rel',
                                         'sheet_id', 'child_id', string='Cost Sheets of the Project',
                                         compute='_compute_project_rollup')
    pb_material = fields.Monetary(string='Project Budget Material', compute='_compute_project_rollup')
    pb_labour = fields.Monetary(string='Project Budget Labour', compute='_compute_project_rollup')
    pb_overhead = fields.Monetary(string='Project Budget Overhead', compute='_compute_project_rollup')
    pb_total = fields.Monetary(string='Project Budget Total', compute='_compute_project_rollup')
    pb_allocated_material = fields.Monetary(string='Task Budgets Material', compute='_compute_project_rollup')
    pb_allocated_labour = fields.Monetary(string='Task Budgets Labour', compute='_compute_project_rollup')
    pb_allocated_overhead = fields.Monetary(string='Task Budgets Overhead', compute='_compute_project_rollup')
    pb_allocated_total = fields.Monetary(string='Task Budgets Total', compute='_compute_project_rollup')
    pb_actual_material = fields.Monetary(string='Project Actual Material', compute='_compute_project_rollup')
    pb_actual_labour = fields.Monetary(string='Project Actual Labour', compute='_compute_project_rollup')
    pb_actual_overhead = fields.Monetary(string='Project Actual Overhead', compute='_compute_project_rollup')
    pb_actual_total = fields.Monetary(string='Project Actual Total', compute='_compute_project_rollup')
    pb_remaining_material = fields.Monetary(string='Remaining Material', compute='_compute_project_rollup')
    pb_remaining_labour = fields.Monetary(string='Remaining Labour', compute='_compute_project_rollup')
    pb_remaining_overhead = fields.Monetary(string='Remaining Overhead', compute='_compute_project_rollup')
    # Project Cost Sheet kanban: how many Task Cost Sheets the project has
    project_task_sheet_count = fields.Integer(string='Task Cost Sheets',
                                              compute='_compute_project_task_sheet_count')
    # every Purchase Order line of the project (any of its Cost Sheets), shown under Material
    project_po_line_ids = fields.Many2many(
        'purchase.order.line', string='Purchased Material', compute='_compute_project_po_lines')
    # every Labour / Overhead vendor bill line of the project, shown under those tabs
    project_labour_bill_line_ids = fields.Many2many(
        'account.move.line', 'task_cost_sheet_project_labour_aml_rel', 'sheet_id', 'aml_id',
        string='Labour Bills', compute='_compute_project_bill_lines')
    project_overhead_bill_line_ids = fields.Many2many(
        'account.move.line', 'task_cost_sheet_project_overhead_aml_rel', 'sheet_id', 'aml_id',
        string='Overhead Bills', compute='_compute_project_bill_lines')
    pb_remaining_total = fields.Monetary(string='Remaining Total', compute='_compute_project_rollup',
                                         help='Project Budget - Actual of every Cost Sheet of the project.')
    # ── material consumed at site (done Stock Transactions) - shown under the Material tab ──
    consumption_line_ids = fields.Many2many(
        'stock.transaction.line', string='Material Consumed', compute='_compute_consumption_line_ids')

    @api.constrains('task_id', 'project_id')
    def _check_task_project(self):
        for rec in self.filtered('task_id'):  # Project Cost Sheets have no task
            if not rec.task_id.project_id:
                raise ValidationError(_('The Cost Sheet task "%s" must belong to a Project.') % rec.task_id.name)
            if rec.project_id and rec.task_id.project_id != rec.project_id:
                raise ValidationError(_('Task "%(task)s" does not belong to Project "%(project)s".',
                                        task=rec.task_id.name, project=rec.project_id.name))

    @api.onchange('task_id')
    def _onchange_task_id_project(self):
        if self.task_id.project_id and not self.project_id:
            self.project_id = self.task_id.project_id

    # ── Sources ───────────────────────────────────────────────────────────────

    def _bill_lines(self, categories=('labour', 'overhead')):
        """Posted vendor bill / refund lines booked on these Cost Sheets in the given
        categories. Draft or cancelled bills don't count - so resetting or cancelling a
        bill takes its amount off Actual again."""
        return self.env['account.move.line'].sudo().search([
            ('task_cost_sheet_id', 'in', self.ids),
            ('parent_state', '=', 'posted'),
            ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
            ('display_type', '=', 'product'),
            ('construction_category', 'in', list(categories)),
        ] + self.env['account.move.line']._cc_not_landed_cost_domain())

    def _billed_lines(self):
        """Every posted vendor bill / refund line booked on these Cost Sheets, whatever its
        category or product: what Billed / Paid / Due are made of."""
        return self.env['account.move.line'].sudo().search([
            ('task_cost_sheet_id', 'in', self.ids),
            ('parent_state', '=', 'posted'),
            ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
            ('display_type', '=', 'product'),
        ])

    @staticmethod
    def _line_billed(line):
        """A bill line's share of what is payable to the vendor: tax included, company currency,
        signed (credit notes negative)."""
        if not line.price_subtotal:
            return line.balance
        return line.balance * line.price_total / line.price_subtotal

    def _entry_lines(self, categories=CATEGORIES):
        """Posted Misc journal entry lines booked on these Cost Sheets in the given categories
        (costs recorded by journal entry, e.g. old material, labour or overhead paid before the
        system). Reversing or resetting the entry takes the amount off Actual again."""
        return self.env['account.move.line'].sudo().search([
            ('task_cost_sheet_id', 'in', self.ids),
            ('parent_state', '=', 'posted'),
            ('move_id.move_type', '=', 'entry'),
            # a site consumption's entry: counted from its Stock Transaction (_consumption_lines)
            ('move_id.cc_consumption_entry', '=', False),
            ('display_type', '=', 'product'),
            ('construction_category', 'in', list(categories)),
        ])

    def _consumption_lines(self):
        """Done consumption lines (site -> consumption) booked on these Cost Sheets;
        cancelled consumptions leave this set."""
        return self.env['stock.transaction.line'].sudo().search([
            ('task_cost_sheet_id', 'in', self.ids),
            ('state', '=', 'confirm'),
            ('transaction_id.state', '=', 'confirm'),
        ])

    @api.depends('sheet_type', 'project_id', 'stage_id')
    def _compute_stage_tasks(self):
        for rec in self:
            tasks = self.env['project.task']
            sheets = self.env['task.cost.sheet']
            if rec.sheet_type == 'stage' and rec.project_id and rec.stage_id:
                tasks = tasks.search([('project_id', '=', rec.project_id.id), ('stage_id', '=', rec.stage_id.id)])
                sheets = sheets.search([('sheet_type', '=', 'task'), ('task_id', 'in', tasks.ids)])
            rec.stage_task_count = len(tasks)
            rec.stage_task_sheet_ids = sheets
            rec.stage_tasks_without_sheet = len(tasks - sheets.task_id)
            rec.stage_tasks_budget = sum(sheets.mapped('budget_total'))
            rec.stage_tasks_actual = sum(sheets.mapped('actual_total'))
            rec.stage_total_budget = rec.stage_tasks_budget + rec.budget_total
            rec.stage_total_actual = rec.stage_tasks_actual + rec.actual_total

    @api.depends('sheet_type', 'project_id')
    def _compute_project_rollup(self):
        Budget = self.env['project.budget']
        for rec in self:
            is_project = rec.sheet_type == 'project' and rec.project_id
            budget = Budget._budget_of_project(rec.project_id) if is_project else Budget
            sheets = self.search([('project_id', '=', rec.project_id.id)]) if is_project and rec.project_id.id \
                else self.browse()
            rec.project_budget_id = budget
            rec.project_budget_line_ids = budget.material_ids.sorted(lambda l: (l.task_id.id or 0, l.id))
            rec.project_sheet_ids = sheets - rec._origin
            if budget:
                allocated = budget._task_budget_totals()
            else:
                # no Project Budget: the project's own Task Budgets are its budget
                task_budgets = self.env['task.budget'].search([
                    ('task_id.project_id', '=', rec.project_id.id), ('state', '!=', 'rejected'),
                ]) if is_project and rec.project_id.id else self.env['task.budget']
                allocated = {cat: sum(task_budgets.mapped('%s_total' % cat)) for cat in CATEGORIES}
            # every sheet of the project, this one included (it may be unsaved)
            all_sheets = sheets | rec._origin if rec._origin else sheets
            for cat in CATEGORIES:
                ceiling = budget['%s_budget' % cat] if budget else 0.0
                actual = sum(all_sheets.mapped('actual_%s' % cat))
                rec['pb_%s' % cat] = ceiling
                rec['pb_allocated_%s' % cat] = allocated[cat]
                rec['pb_actual_%s' % cat] = actual
                # what is left: of the Project Budget, else of the Task Budgets
                rec['pb_remaining_%s' % cat] = (ceiling if budget else allocated[cat]) - actual
            rec.pb_total = sum(rec['pb_%s' % c] for c in CATEGORIES)
            rec.pb_allocated_total = sum(rec['pb_allocated_%s' % c] for c in CATEGORIES)
            rec.pb_actual_total = sum(rec['pb_actual_%s' % c] for c in CATEGORIES)
            rec.pb_remaining_total = sum(rec['pb_remaining_%s' % c] for c in CATEGORIES)

    @api.depends('sheet_type', 'project_id')
    def _compute_project_po_lines(self):
        """Project Cost Sheet: the PO lines of the project's tasks / stages / project sheet
        (cancelled orders left out), so what is ordered shows up on the project at once."""
        POL = self.env['purchase.order.line']
        for rec in self:
            if rec.sheet_type != 'project' or not rec.project_id.id:
                rec.project_po_line_ids = POL
                continue
            rec.project_po_line_ids = POL.search([
                '|', ('task_cost_sheet_id.project_id', '=', rec.project_id.id),
                ('construction_project_id', '=', rec.project_id.id),
                ('display_type', '=', False),
                ('order_id.state', '!=', 'cancel'),
            ], order='id desc')

    @api.depends('sheet_type', 'project_id')
    def _compute_project_bill_lines(self):
        """Project Cost Sheet: the Labour / Overhead lines of every vendor bill (and refund) booked
        on any Cost Sheet of the project; cancelled bills left out, drafts shown with their status."""
        AML = self.env['account.move.line']
        for rec in self:
            lines = AML
            if rec.sheet_type == 'project' and rec.project_id.id:
                lines = AML.search([
                    ('task_cost_sheet_id', 'in', rec._cc_scope_sheets().ids),
                    ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
                    ('display_type', '=', 'product'),
                    ('parent_state', '!=', 'cancel'),
                    ('construction_category', 'in', ('labour', 'overhead')),
                ] + AML._cc_not_landed_cost_domain(), order='date desc, id desc')
            rec.project_labour_bill_line_ids = lines.filtered(lambda l: l.construction_category == 'labour')
            rec.project_overhead_bill_line_ids = lines.filtered(lambda l: l.construction_category == 'overhead')

    def _compute_consumption_line_ids(self):
        sheets = self._origin.filtered('id')
        lines = sheets._consumption_lines() if sheets else self.env['stock.transaction.line']
        for rec in self:
            rec.consumption_line_ids = lines.filtered(lambda l: l.task_cost_sheet_id == rec._origin)

    def _material_from_bills(self):
        self.ensure_one()
        company = self.company_id or self.env.company
        return company.construction_material_actual_source == 'bill'

    def _actuals(self):
        """{sheet_id: {category: amount}} in company currency. Material comes from either
        the vendor bills or site consumption, per the company setting; material that is not
        tracked in stock always comes from the vendor bills."""
        result = {sheet.id: dict.fromkeys(CATEGORIES, 0.0) for sheet in self}
        material_from_bills = {sheet.id for sheet in self if sheet._material_from_bills()}
        for line in self._bill_lines(CATEGORIES):
            sheet_id = line.task_cost_sheet_id.id
            # stock-tracked material reaches Actual when consumed at site; non-stock material
            # (sand, sirki ... never received into stock) only from its bill
            if (line.construction_category == 'material' and sheet_id not in material_from_bills
                    and line._cc_material_via_stock()):
                continue
            # balance: expense debit on a bill, credit on a refund - already signed
            result[sheet_id][line.construction_category] += line.balance
        for line in self._consumption_lines():
            if line.task_cost_sheet_id.id not in material_from_bills:
                result[line.task_cost_sheet_id.id]['material'] += line.consumed_value
        # Misc journal entries count in every category, whatever the material source:
        # material booked this way never went through stock, so it can't double count.
        # balance: debit (expense) adds, a credit / reversal takes it off again
        for line in self._entry_lines():
            result[line.task_cost_sheet_id.id][line.construction_category] += line.balance
        return result

    def _cc_used_categories(self):
        """Categories this Cost Sheet plans (has lines or a budget for), in CATEGORIES order."""
        if not self:
            return []
        self.ensure_one()
        return [cat for cat in CATEGORIES if self._cc_category_items(cat) or self['budget_%s' % cat]]

    def _cc_category_items(self, category):
        self.ensure_one()
        return {
            'material': self.material_task_cost_line_ids,
            'labour': self.bills_line_ids,
            'overhead': self.overhead_task_cost_line_ids,
        }.get(category, self.env['task.cost.line'])

    def _task_budget(self):
        """The task's non-rejected Task Budget that has figures; an empty one doesn't count."""
        self.ensure_one()
        return self.env['task.budget'].search([
            ('task_id', '=', self.task_id.id), ('state', '!=', 'rejected'), ('total', '!=', 0)], limit=1)

    def _cc_planned(self, category):
        """This Cost Sheet's planned total of a category (Total Material / Labour / Overhead Cost)."""
        return sum(self.mapped('total_%s_cost' % category))

    @api.depends('task_id', 'total_material_cost', 'total_labour_cost', 'total_overhead_cost')
    def _compute_budget_actual(self):
        actuals = self.filtered('id')._actuals() if self.filtered('id') else {}
        for rec in self:
            budget = rec._task_budget() if rec.task_id else self.env['task.budget']
            actual = actuals.get(rec.id, dict.fromkeys(CATEGORIES, 0.0))
            rec.task_budget_id = budget
            rec.budget_source = 'task_budget' if budget else 'cost_sheet'
            for cat in CATEGORIES:
                b = budget['%s_total' % cat] if budget else rec._cc_planned(cat)
                a = actual[cat]
                rec['budget_%s' % cat] = b
                rec['actual_%s' % cat] = a
                rec['variance_%s' % cat] = b - a
                rec['pct_%s' % cat] = (a / b * 100.0) if b else 0.0
            rec.budget_total = sum(rec['budget_%s' % c] for c in CATEGORIES)
            rec.actual_total = sum(rec['actual_%s' % c] for c in CATEGORIES)
            rec.variance_total = rec.budget_total - rec.actual_total
            rec.pct_total = (rec.actual_total / rec.budget_total * 100.0) if rec.budget_total else 0.0

    def _compute_bill_status(self):
        for rec in self:
            lines = rec._billed_lines() if rec.id else self.env['account.move.line']
            # each line carries the unpaid share of its bill; the same figure as the reports' Balance
            rec.billed_amount = sum(self._line_billed(l) for l in lines)
            rec.due_amount = sum(
                self._line_billed(l) * (l.move_id.amount_residual / l.move_id.amount_total if l.move_id.amount_total else 1.0)
                for l in lines)
            rec.paid_amount = rec.billed_amount - rec.due_amount

    def action_view_actual_bills(self):
        self.ensure_one()
        return {
            'name': _('Labour / Overhead Bills'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self._bill_lines().move_id.ids)],
        }

    journal_entry_count = fields.Integer(string='Journal Entries', compute='_compute_journal_entry_count')

    def _compute_journal_entry_count(self):
        for rec in self:
            rec.journal_entry_count = len(rec._entry_lines().move_id) if rec.id else 0

    def action_view_journal_entries(self):
        self.ensure_one()
        return {
            'name': _('Journal Entries'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self._entry_lines().move_id.ids)],
            'context': {'default_move_type': 'entry', 'default_is_cost_sheet': True,
                        'default_task_cost_sheet_id': self.id},
        }

    def _cc_scope_sheets(self):
        """The sheets a sheet's buttons report on: a Project Cost Sheet covers every Cost Sheet
        of its project (tasks, stages and itself); any other sheet just itself."""
        sheets = self.browse()
        for rec in self:
            if rec.sheet_type == 'project' and rec.project_id:
                sheets |= self.search([('project_id', '=', rec.project_id.id)])
            sheets |= rec
        return sheets

    def _vendor_bill_lines(self):
        return self.env['account.move.line'].search([
            ('task_cost_sheet_id', 'in', self._cc_scope_sheets().ids),
            ('parent_state', '!=', 'cancel'),
            ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
            ('display_type', '=', 'product'),
        ])

    def _compute_vendor_bills(self):
        for rec in self:
            lines = rec._vendor_bill_lines() if rec.id else self.env['account.move.line']
            rec.vendor_bill_count = len(lines.move_id)
            rec.vendor_billed_amount = sum(self._line_billed(l) for l in lines.filtered(lambda l: l.parent_state == 'posted'))

    def action_view_vendor_bills(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('account.action_move_in_invoice_type')
        action.update({
            'name': _('Vendor Bills'),
            'domain': [('id', 'in', self._vendor_bill_lines().move_id.ids)],
            'context': {'default_move_type': 'in_invoice', 'default_task_cost_sheet_id': self.id},
        })
        return action

    purchase_order_count = fields.Integer(string='Purchase Orders', compute='_compute_purchase_order_count')

    def _purchase_orders(self):
        self.ensure_one()
        return self.env['purchase.order'].search([
            '|', ('task_cost_sheet_id', '=', self.id), ('order_line.task_cost_sheet_id', '=', self.id),
            ('state', '!=', 'cancel')])

    def _compute_purchase_order_count(self):
        for rec in self:
            rec.purchase_order_count = len(rec._purchase_orders()) if rec.id else 0

    def action_view_purchase_orders(self):
        self.ensure_one()
        return {
            'name': _('Purchase Orders'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self._purchase_orders().ids)],
            'context': {'default_is_cost_sheet': True, 'default_project_id': self.project_id.id,
                        'default_task_id': self.task_id.id, 'default_task_cost_sheet_id': self.id},
        }

    def action_open_sheet(self):
        self.ensure_one()
        return {
            'name': self.display_name,
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'form',
            'res_id': self.id,
        }

    # ── Cost Sheet -> Budgets: a Task Cost Sheet's lines are its Task Budget's lines (and so
    # its task's lines on the Project Budget); a Project Cost Sheet's own lines are the
    # Project Budget's lines that belong to no task ──────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        if not self.env.context.get(SYNC_KEY):
            records._cc_sync_budgets()
        return records

    def write(self, vals):
        res = super().write(vals)
        if not self.env.context.get(SYNC_KEY) and any(f in vals for f in SHEET_SYNC_FIELDS):
            self._cc_sync_budgets()
        return res

    def _cc_budget_vals(self):
        """This sheet's planned lines as budget line values:
        [(cost_type, {name, product_id, uom_id, rate, quantity, number, hours})]."""
        self.ensure_one()
        out = []
        for l in self.material_task_cost_line_ids:
            out.append(('material', {
                'name': (l.description or l.product_id.name or '').strip(),
                'product_id': l.product_id.id, 'uom_id': l.uom_id.id,
                'rate': l.unit_price, 'quantity': l.total_hours, 'number': l.total_hours,
            }))
        for l in self.bills_line_ids:
            both = bool(l.hours and l.quantity)
            out.append(('labour', {
                'name': (l.description or l.product_id.name or '').strip(),
                'product_id': l.product_id.id, 'uom_id': l.uom_id.id, 'rate': l.unit_price,
                'number': l.quantity if both else l.total_hours,
                'hours': l.hours if both else 1,
            }))
        for l in self.overhead_task_cost_line_ids:
            value = l.over_head_value
            if l.quantity and l.unit_price and abs(l.quantity * l.unit_price - value) < 0.01:
                number, rate = l.quantity, l.unit_price
            else:
                number, rate = 1, value
            out.append(('overhead', {
                'name': (l.description or l.product_id.name or '').strip(),
                'product_id': l.product_id.id, 'uom_id': l.uom_id.id,
                'rate': rate, 'number': number, 'hours': 1,
            }))
        return out

    def _cc_project_budget(self, create=True):
        """The project's Project Budget (not rejected); created in Draft when it has none."""
        self.ensure_one()
        Budget = self.env['project.budget']
        budget = Budget._budget_of_project(self.project_id)
        if budget or not create or Budget.search_count([('project_id', '=', self.project_id.id)]):
            return budget
        return Budget.with_context(**{SYNC_KEY: True}).create({
            'name': _('%s Budget', self.project_id.name),
            'project_id': self.project_id.id,
            'company_id': self.company_id.id or self.project_id.company_id.id or self.env.company.id,
        })

    @staticmethod
    def _cc_raise_draft_ceilings(budget):
        """A Draft Project Budget's Material / Labour / Overhead amounts are raised (never
        lowered) to what its lines hold, so it can be confirmed as filled from the Cost Sheets."""
        if budget.state != 'draft':
            return
        upd = {}
        for cat in CATEGORIES:
            total = sum(budget.material_ids.filtered(lambda l: (l.cost_type or 'material') == cat).mapped('value'))
            if total > budget['%s_budget' % cat] + 0.005:
                upd['%s_budget' % cat] = total
        if upd:
            budget.with_context(**{SYNC_KEY: True}).write(upd)

    def _cc_sync_budgets(self):
        Line = self.env['project.budget.material.line']
        TaskBudget = self.env['task.budget']
        MatLine = self.env['task.budget.material.line']
        SrvLine = self.env['task.budget.service.line']
        for sheet in self:
            if not sheet.project_id or sheet.sheet_type not in ('task', 'project'):
                continue
            if sheet.sheet_type == 'task' and not sheet.task_id:
                continue
            lines = sheet._cc_budget_vals()
            budget = sheet._cc_project_budget(create=bool(lines))
            if not budget:
                continue
            if sheet.sheet_type == 'project':
                vals_list = []
                for cost_type, vals in lines:
                    vals = dict(vals)
                    hours = vals.pop('hours', 1)
                    if cost_type != 'material':
                        vals['quantity'] = vals['number'] * (hours or 1)
                        vals['length'] = hours or 1
                    vals.update(cost_type=cost_type, width=1, height=1,
                                **({'length': 1} if cost_type == 'material' else {}))
                    vals_list.append(vals)
                existing = Line.search([('project_material_id', '=', budget.id), ('task_id', '=', False)])
                sync_budget_lines(Line, existing, vals_list,
                                  extra={'project_material_id': budget.id, 'task_id': False})
            else:
                tb = TaskBudget.search([('task_id', '=', sheet.task_id.id), ('state', '!=', 'rejected')], limit=1)
                if not tb:
                    if not lines:
                        continue
                    tb = TaskBudget.with_context(**{SYNC_KEY: True}).create({
                        'task_id': sheet.task_id.id,
                        'project_budget_id': budget.id,
                        'company_id': sheet.company_id.id or budget.company_id.id,
                        'date_from': budget.date_from,
                        'date_to': budget.date_to,
                    })
                elif not tb.project_budget_id:
                    tb.with_context(**{SYNC_KEY: True}).project_budget_id = budget
                mats = [dict(v, length=1, width=1, height=1) for c, v in lines if c == 'material']
                srvs = []
                for c, v in lines:
                    if c != 'material':
                        v = dict(v, cost_type=c, length=1, width=1, height=1)
                        v['quantity'] = v['number']
                        srvs.append(v)
                sync_budget_lines(MatLine, tb.material_ids, mats, extra={'task_budget_id': tb.id})
                sync_budget_lines(SrvLine, tb.service_ids, srvs, extra={'task_budget_id': tb.id})
                tb.invalidate_recordset()
                tb._push_lines_to_project_budget()
            budget.invalidate_recordset()
            self._cc_raise_draft_ceilings(budget)

    @api.depends('sheet_type', 'project_id')
    def _compute_project_task_sheet_count(self):
        projects = self.filtered(lambda r: r.sheet_type == 'project' and r.project_id).project_id
        counts = {}
        if projects:
            counts = {p.id: n for p, n in self._read_group(
                [('sheet_type', '=', 'task'), ('project_id', 'in', projects.ids)],
                ['project_id'], ['__count'])}
        for rec in self:
            rec.project_task_sheet_count = counts.get(rec.project_id.id, 0) \
                if rec.sheet_type == 'project' else 0

    def action_view_project_task_sheets(self):
        """Project Cost Sheet kanban card: the Task Cost Sheets of its project."""
        self.ensure_one()
        return {
            'name': _('Task Cost Sheets - %s', self.project_id.name),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'list,form',
            'views': [(self.env.ref('construction_costing.task_cost_sheet_list_view').id, 'list'), (False, 'form')],
            'domain': [('sheet_type', '=', 'task'), ('project_id', '=', self.project_id.id)],
            'context': {'default_sheet_type': 'task', 'default_project_id': self.project_id.id},
        }

    def action_view_consumption(self):
        self.ensure_one()
        return {
            'name': _('Material Consumption'),
            'type': 'ir.actions.act_window',
            'res_model': 'stock.transaction',
            'view_mode': 'list,form',
            'domain': [('line_ids.task_cost_sheet_id', 'in', self._cc_scope_sheets().ids)],
        }


class TaskCostLine(models.Model):
    _inherit = 'task.cost.line'

    @api.model_create_multi
    def create(self, vals_list):
        # lines are entered by Description (Product column hidden): carry them by the
        # company's Budget Product of the tab, so the PO / Bill can be made from them
        for vals in vals_list:
            if not vals.get('product_id'):
                Sheet = self.env['task.cost.sheet']
                if vals.get('labour_task_cost_sheet_id'):
                    cost_type, sheet = 'labour', Sheet.browse(vals['labour_task_cost_sheet_id'])
                else:
                    cost_type, sheet = 'material', Sheet.browse(vals.get('material_task_cost_sheet_id'))
                product = (sheet.company_id or self.env.company)._construction_budget_product(cost_type)
                if product:
                    vals['product_id'] = product.id
                    vals.setdefault('uom_id', product.uom_id.id)
        return super().create(vals_list)

    billed_qty = fields.Float(string='Billed Qty', compute='_compute_billed')
    billed_amount = fields.Monetary(string='Billed Amount', compute='_compute_billed', currency_field='currency_id')

    @api.depends('description', 'product_id')
    def _compute_display_name(self):
        for line in self:
            line.display_name = line.description or line.product_id.display_name or _('Line %s', line.id)

    @api.depends('bill_line_ids.parent_state', 'bill_line_ids.balance', 'bill_line_ids.quantity')
    def _compute_billed(self):
        # posted bills only: Reset to Draft / Cancel takes the amount off again
        for line in self:
            posted = line.bill_line_ids.filtered(lambda l: l.parent_state == 'posted' and l.display_type == 'product')
            line.billed_qty = sum(l.quantity * (-1 if l.move_id.move_type == 'in_refund' else 1) for l in posted)
            line.billed_amount = sum(posted.mapped('balance'))


class TaskCostOverHead(models.Model):
    _inherit = 'task.cost.overhead'

    @api.model_create_multi
    def create(self, vals_list):
        # see task.cost.line: the company's Budget Overhead Product carries the line
        for vals in vals_list:
            if not vals.get('product_id'):
                sheet = self.env['task.cost.sheet'].browse(vals.get('overhead_task_cost_sheet_id'))
                product = (sheet.company_id or self.env.company)._construction_budget_product('overhead')
                if product:
                    vals['product_id'] = product.id
                    vals.setdefault('uom_id', product.uom_id.id)
        return super().create(vals_list)

    billed_amount = fields.Monetary(string='Billed Amount', compute='_compute_billed', currency_field='currency_id')

    @api.depends('description', 'product_id')
    def _compute_display_name(self):
        for line in self:
            line.display_name = line.description or line.product_id.display_name or _('Overhead %s', line.id)

    @api.depends('bill_line_ids.parent_state', 'bill_line_ids.balance')
    def _compute_billed(self):
        for line in self:
            posted = line.bill_line_ids.filtered(lambda l: l.parent_state == 'posted' and l.display_type == 'product')
            line.billed_amount = sum(posted.mapped('balance'))
