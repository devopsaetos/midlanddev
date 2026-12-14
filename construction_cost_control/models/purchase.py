from odoo import api, fields, models


class PurchaseOrder(models.Model):
    _name = 'purchase.order'
    _inherit = ['purchase.order', 'construction.link.mixin']

    _cc_project_field = 'project_id'
    _cc_task_field = 'task_id'

    task_cost_sheet_id = fields.Many2one(
        'task.cost.sheet', string='Cost Sheet', check_company=True, copy=True,
        domain="[('project_id', '=?', project_id), ('task_id', '=?', task_id), "
               "('company_id', 'in', [company_id, False])]")
    project_id = fields.Many2one(check_company=True)
    task_id = fields.Many2one(check_company=True)
    construction_stage_id = fields.Many2one(
        'project.task.type', string='Stage', index='btree_not_null', copy=True,
        domain="[('project_ids', 'in', project_id)] if project_id else []")

    def _cc_use_project_sheet(self):
        return self.is_cost_sheet

    @api.onchange('task_cost_sheet_id')
    def _onchange_cc_sheet(self):
        # the Cost Sheet field drives "Is Cost Sheet" (the checkbox is hidden on the form)
        self.is_cost_sheet = bool(self.task_cost_sheet_id)
        if not self.task_cost_sheet_id:
            self.project_id = False
            self.construction_stage_id = False
            self.task_id = False
        self._cc_apply_sheet()
        self._cc_push_to_lines()

    @api.onchange('is_cost_sheet')
    def _onchange_is_cost_sheet(self):
        if not self.is_cost_sheet:
            self.task_cost_sheet_id = False
            self.project_id = False
            self.task_id = False
            for line in self.order_line:
                line.task_cost_sheet_id = False
                line.construction_project_id = False
                line.construction_task_id = False
                line.construction_category = False
                line.category_id = False

    @api.onchange('task_id')
    def _onchange_cc_task(self):
        self._cc_apply_task()
        self._cc_push_to_lines()

    @api.onchange('project_id')
    def _onchange_project_id(self):
        # replaces construction_po_bridge's, which always cleared the task
        self._cc_apply_project()
        self._cc_push_to_lines()

    @api.onchange('construction_stage_id')
    def _onchange_cc_stage(self):
        self._cc_apply_stage()
        self._cc_push_to_lines()

    _CC_HEADER = ('task_cost_sheet_id', 'project_id', 'construction_stage_id', 'task_id')
    _CC_LINE = ('task_cost_sheet_id', 'construction_project_id', 'construction_stage_id', 'construction_task_id')

    def _cc_push_to_lines(self):
        """Order lines that are empty or still carry the saved header values follow the header."""
        new = tuple(self[f] for f in self._CC_HEADER)
        old = tuple(self._origin[f] for f in self._CC_HEADER)
        for line in self.order_line.filtered(lambda l: not l.display_type):
            current = tuple(line[f] for f in self._CC_LINE)
            if current != new and (not any(current) or current == old):
                for fname, value in zip(self._CC_LINE, new):
                    line[fname] = value

    def _prepare_invoice(self):
        invoice_vals = super()._prepare_invoice()
        invoice_vals['task_cost_sheet_id'] = self.task_cost_sheet_id.id or False
        invoice_vals['construction_stage_id'] = self.construction_stage_id.id or False
        return invoice_vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('task_cost_sheet_id'):
                vals['is_cost_sheet'] = True
            self._cc_complete_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('task_cost_sheet_id'):
            vals = dict(vals, is_cost_sheet=True)
        if any(f in vals for f in ('task_cost_sheet_id', 'project_id', 'construction_stage_id', 'task_id')):
            vals = self._cc_complete_vals(dict(vals))
        return super().write(vals)

    @api.constrains('task_cost_sheet_id', 'project_id', 'construction_stage_id', 'task_id')
    def _check_construction_links(self):
        self._cc_check_links()


class PurchaseOrderLine(models.Model):
    _name = 'purchase.order.line'
    _inherit = ['purchase.order.line', 'construction.link.mixin']

    # untaxed amount of the posted vendor bills (minus refunds) of this PO line
    cc_billed_amount = fields.Monetary(string='Billed Amount', compute='_compute_cc_billed_amount')

    @api.depends('invoice_lines.parent_state', 'invoice_lines.price_subtotal')
    def _compute_cc_billed_amount(self):
        for line in self:
            lines = line.invoice_lines.filtered(lambda l: l.parent_state == 'posted')
            line.cc_billed_amount = sum(
                -l.price_subtotal if l.move_id.move_type == 'in_refund' else l.price_subtotal for l in lines)

    task_cost_sheet_id = fields.Many2one(
        domain="[('project_id', '=?', construction_project_id), ('task_id', '=?', construction_task_id), "
               "('company_id', 'in', [company_id, False])]")
    construction_project_id = fields.Many2one(
        'project.project', string='Project', index='btree_not_null', check_company=True)
    construction_task_id = fields.Many2one(
        'project.task', string='Task', index='btree_not_null', check_company=True)
    construction_stage_id = fields.Many2one(
        'project.task.type', string='Stage', index='btree_not_null',
        domain="[('project_ids', 'in', construction_project_id)] if construction_project_id else []")
    construction_category = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Cost Category', compute='_compute_construction_category', store=True, readonly=False,
        precompute=True)

    @api.depends('task_cost_sheet_id', 'product_id')
    def _compute_construction_category(self):
        for line in self:
            if not line.task_cost_sheet_id:
                line.construction_category = False
            elif line.product_id:
                # from the product type: goods = Material, services = Labour
                line.construction_category = line.product_id._cc_guess_category(line.company_id)
            else:
                line.construction_category = line.construction_category

    @api.onchange('task_cost_sheet_id')
    def _onchange_cc_sheet(self):
        self._cc_apply_sheet()

    @api.onchange('construction_task_id')
    def _onchange_cc_task(self):
        self._cc_apply_task()

    @api.onchange('construction_project_id')
    def _onchange_cc_project(self):
        self._cc_apply_project()

    @api.onchange('construction_stage_id')
    def _onchange_cc_stage(self):
        self._cc_apply_stage()

    def _cc_use_project_sheet(self):
        return self.order_id.is_cost_sheet

    def _prepare_account_move_line(self, move=False):
        res = super()._prepare_account_move_line(move)
        sheet, category = self.task_cost_sheet_id, self.construction_category
        res.update({
            'construction_project_id': self.construction_project_id.id or False,
            'construction_stage_id': self.construction_stage_id.id or False,
            'construction_task_id': self.construction_task_id.id or False,
            'construction_category': category or False,
        })
        if sheet and category:
            # the Cost Sheet line of the same category and product this PO line buys; budget lines
            # share one Budget Product, so the description picks the right one
            items = sheet._cc_category_items(category).filtered(lambda i: i.product_id == self.product_id)
            item = items.filtered(lambda i: (i.description or '').strip() == (self.name or '').strip())[:1] \
                or items[:1]
            # the bill line reads like the Cost Sheet line (no "Budget Product" prefix)
            if self.name:
                res['name'] = self.name
            res['task_cost_line_id'] = item.id if item and category != 'overhead' else False
            res['task_cost_overhead_id'] = item.id if item and category == 'overhead' else False
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._cc_complete_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        if any(f in vals for f in ('task_cost_sheet_id', 'construction_project_id', 'construction_stage_id', 'construction_task_id')):
            vals = self._cc_complete_vals(dict(vals))
        return super().write(vals)

    @api.constrains('task_cost_sheet_id', 'construction_project_id', 'construction_stage_id', 'construction_task_id')
    def _check_construction_links(self):
        self._cc_check_links()
