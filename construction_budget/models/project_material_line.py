from odoo import api, fields, models


class ProjectBudgetMaterialLine(models.Model):
    _name = 'project.budget.material.line'
    _inherit = 'construction.budget.line.mixin'
    _description = 'Project Budget Material Line'

    project_material_id = fields.Many2one('project.budget', string='Project Budget')
    task_id = fields.Many2one('project.task', string='Task')
    category_id = fields.Many2one('product.category', string='Product Category', ondelete='cascade')
    # The Project Budget has a single line table for everything planned on the
    # project (material, labour, expenses), so services are allowed here too;
    # the Task Budget splits them into its Materials / Services tabs.
    # the category's Default Budget Product (lines are entered by Description + Rate)
    product_id = fields.Many2one(
        'product.product', string='Product',
        compute='_compute_product_id', store=True, readonly=False, precompute=True,
    )
    # Material / Labour / Overhead: which Task Budget / Cost Sheet tab the line belongs to
    cost_type = fields.Selection(
        [('material', 'Material'), ('labour', 'Labour'), ('overhead', 'Overhead')],
        string='Cost Type', compute='_compute_cost_type', store=True, readonly=False, precompute=True)
    name = fields.Char(string='Description')
    rate = fields.Float(string='Rate')
    value = fields.Float(string='Value', compute='_compute_value', store=True)
    number = fields.Float(string='Number', default=1)
    length = fields.Float(string='Length', default=1)
    width = fields.Float(string='Width', default=1)
    height = fields.Float(string='Height', default=1)
    uom_id = fields.Many2one(
        'uom.uom', string='UoM', compute='_compute_uom_id', store=True, readonly=False, precompute=True)
    quantity = fields.Float(
        string='Qty', compute='_compute_quantity', inverse='_inverse_quantity', store=True,
    )
    # the line belongs to a task that has its own Task Budget: it is kept from there
    # (read-only on the Project Budget)
    task_budget_locked = fields.Boolean(compute='_compute_task_budget_locked')

    @api.depends('task_id', 'project_material_id.task_budget_ids.state',
                 'project_material_id.task_budget_ids.task_id')
    def _compute_task_budget_locked(self):
        for line in self:
            line.task_budget_locked = bool(line.task_id) and line.task_id in \
                line.project_material_id.task_budget_ids.filtered(lambda b: b.state != 'rejected').task_id

    @api.depends('category_id', 'product_id')
    def _compute_cost_type(self):
        for line in self:
            line.cost_type = line.category_id.construction_cost_type or line.cost_type or (
                'labour' if line.product_id.type == 'service' else 'material')

    def _cc_budget_cost_type(self):
        return self.cost_type or 'material'

    def _cc_budget_company(self):
        return self.project_material_id.company_id or self.env.company

    @api.depends('number', 'length', 'width', 'height')
    def _compute_quantity(self):
        for rec in self:
            rec.quantity = rec.number * rec.length * rec.width * rec.height

    def _inverse_quantity(self):
        for rec in self:
            rec.number = rec.quantity

    @api.depends('quantity', 'rate')
    def _compute_value(self):
        for rec in self:
            rec.value = rec.quantity * rec.rate



class TaskCostSheet(models.Model):
    _inherit = 'task.cost.sheet'

    @api.model
    def _budget_line_cost_type(self, budget_line):
        """The line's Cost Type (else its category's) decides the Cost Sheet tab; without one the
        old guess applies (expense category = overhead, service = labour, goods = material)."""
        cost_type = budget_line.cost_type if 'cost_type' in budget_line._fields else False
        cost_type = cost_type or (budget_line.category_id or budget_line.product_id.categ_id).construction_cost_type
        return cost_type or super()._budget_line_cost_type(budget_line)
