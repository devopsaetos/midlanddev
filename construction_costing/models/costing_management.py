from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
import logging

_logger = logging.getLogger(__name__)


class TaskCostSheet(models.Model):
    _name = 'task.cost.sheet'
    _description = 'Task Cost Sheet'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence desc'

    name = fields.Char(string='Name')
    # Task sheet: the costs of one task. Stage sheet: costs of a whole task stage / phase of the
    # project (e.g. scaffolding for FINISHING) - one per project and stage, task left empty.
    # Project sheet: the project's own costs that belong to no task or stage (site office,
    # security, general material) - one per project.
    sheet_type = fields.Selection([
        ('task', 'Task'),
        ('stage', 'Stage'),
        ('project', 'Project'),
    ], string='Cost Sheet For', default='task', required=True, index=True)
    stage_id = fields.Many2one(
        'project.task.type', string='Stage', index='btree_not_null',
        domain="[('project_ids', 'in', project_id)]",
        help='For a Stage Cost Sheet: the task stage (phase) of the project it is for.')
    sequence = fields.Char(
        string='Sequence', readonly=True, copy=False, index=True,
        default=lambda self: self.env['ir.sequence'].next_by_code('task.cost.sheet'),
    )
    project_id = fields.Many2one('project.project', string='Project')
    # account_id is the analytic account field on project.project in Odoo 19
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Analytic Account',
        related='project_id.account_id',
    )
    task_issue_customer_id = fields.Many2one('res.partner', string='Job Issue Customer')
    close_date = fields.Datetime(string='Close Date', readonly=True)
    create_by_id = fields.Many2one(
        'res.users', string='Created By',
        default=lambda self: self.env.user, readonly=True,
    )

    material_task_cost_line_ids = fields.One2many(
        'task.cost.line', 'material_task_cost_sheet_id', string='Material Job Cost Lines',
    )
    bills_line_ids = fields.One2many(
        'task.cost.line', 'labour_task_cost_sheet_id', string='Labour Job Cost Lines',
    )
    overhead_task_cost_line_ids = fields.One2many(
        'task.cost.overhead', 'overhead_task_cost_sheet_id', string='Overhead Job Cost Lines',
    )

    total_material_cost = fields.Monetary(
        compute='_compute_total_material_cost', string='Total Material Cost', store=True,
        currency_field='currency_id',
    )
    total_labour_cost = fields.Monetary(
        compute='_compute_total_labour_cost', string='Total Labour Cost', store=True,
        currency_field='currency_id',
    )
    total_overhead_cost = fields.Monetary(
        compute='_compute_total_overhead_cost', string='Total Overhead Cost', store=True,
        currency_field='currency_id',
    )
    total_cost = fields.Monetary(
        compute='_compute_total_cost', string='Total Cost', store=True,
        currency_field='currency_id',
    )

    task_cost_description = fields.Text(string='Job Cost Description')
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_currency_id', string='Currency', store=True,
    )
    stage = fields.Selection([
        ('draft', 'Draft'),
        ('confirm', 'Confirmed'),
        ('approve', 'Approved'),
        ('done', 'Done'),
    ], string='Status', copy=False, default='draft', tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Company', default=lambda self: self.env.company,
    )
    sale_reference = fields.Text(string='Description Sale Reference')
    # required for Task sheets only (see _check_sheet_type)
    task_id = fields.Many2one('project.task', string='Task')

    _project_sheet_unique = models.UniqueIndex(
        '(project_id) WHERE sheet_type = \'project\'',
        'A project can have only one Project Cost Sheet.',
    )
    _stage_sheet_unique = models.UniqueIndex(
        '(project_id, stage_id) WHERE sheet_type = \'stage\'',
        'A project can have only one Cost Sheet per stage.',
    )

    @api.constrains('sheet_type', 'task_id', 'project_id', 'stage_id')
    def _check_sheet_type(self):
        for rec in self:
            if rec.sheet_type == 'task' and not rec.task_id:
                raise ValidationError(_('A Task Cost Sheet needs a Task.'))
            if rec.sheet_type == 'stage':
                if not rec.project_id or not rec.stage_id:
                    raise ValidationError(_('A Stage Cost Sheet needs a Project and a Stage.'))
                if rec.task_id:
                    raise ValidationError(_('A Stage Cost Sheet is for costs of a whole stage: leave the Task empty.'))
                if rec.project_id not in rec.stage_id.project_ids:
                    raise ValidationError(_('Stage "%(stage)s" is not a stage of Project "%(project)s".',
                                            stage=rec.stage_id.name, project=rec.project_id.name))
            if rec.sheet_type == 'project':
                if not rec.project_id:
                    raise ValidationError(_('A Project Cost Sheet needs a Project.'))
                if rec.task_id:
                    raise ValidationError(_('A Project Cost Sheet is for costs of no task: leave the Task empty.'))

    # ── which sheet a document books on ──────────────────────────────────────

    @api.model
    def _project_sheet(self, project):
        """The project's own (task-less) Cost Sheet."""
        if not project:
            return self.browse()
        return self.search([('sheet_type', '=', 'project'), ('project_id', '=', project.id)], limit=1)

    @api.model
    def _stage_sheet(self, project, stage):
        """The Cost Sheet of a stage of the project."""
        if not project or not stage:
            return self.browse()
        return self.search([('sheet_type', '=', 'stage'), ('project_id', '=', project.id),
                            ('stage_id', '=', stage.id)], limit=1)

    @api.model
    def _create_stage_sheets(self, project, stages=None):
        """Create the missing Stage Cost Sheets of a project (one per stage, or only for
        the given stages); returns them all."""
        sheets = self.browse()
        stages = project.type_ids if stages is None else (stages & project.type_ids)
        for stage in stages.sorted(lambda s: (s.sequence, s.id)):
            sheet = self._stage_sheet(project, stage)
            if not sheet:
                sheet = self.create({
                    'sheet_type': 'stage', 'project_id': project.id, 'stage_id': stage.id,
                    'name': '%s - %s Cost Sheet' % (project.name, stage.name),
                    'company_id': project.company_id.id or self.env.company.id,
                })
            sheets |= sheet
        return sheets

    @api.model
    def _sheet_for(self, project, task):
        """Cost Sheet a document of this project / task books on: the task's sheet when a
        task is given, otherwise the project's own sheet."""
        if task:
            return self.search([('sheet_type', '=', 'task'), ('task_id', '=', task.id)], limit=1)
        return self._project_sheet(project)

    # ── planned lines from the Project Budget ─────────────────────────────────

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.sheet_type == 'project':
            self._onchange_project_sheet()

    @api.onchange('sheet_type')
    def _onchange_sheet_type(self):
        if self.sheet_type != 'stage':
            self.stage_id = False
        if self.sheet_type in ('project', 'stage'):
            self.task_id = False
        if self.sheet_type == 'project':
            self._onchange_project_sheet()

    @api.onchange('stage_id')
    def _onchange_stage_id(self):
        if self.sheet_type == 'stage' and self.stage_id and self.project_id:
            if self._stage_sheet(self.project_id, self.stage_id) - self._origin:
                raise UserError(_('Project "%(project)s" already has a Cost Sheet for stage "%(stage)s".',
                                  project=self.project_id.name, stage=self.stage_id.name))
            self.name = '%s - %s Cost Sheet' % (self.project_id.name, self.stage_id.name)

    def _onchange_project_sheet(self):
        if not self.project_id:
            return
        if self._project_sheet(self.project_id) - self._origin:
            raise UserError(_('Project "%s" already has a Project Cost Sheet.', self.project_id.name))
        self.name = '%s - Project Cost Sheet' % self.project_id.name
        self._fill_from_budget_lines(self._project_budget_lines(self.project_id))

    @api.onchange('task_id')
    def _onchange_task_id(self):
        if self.task_id:
            self.sheet_type = 'task'
            existing = self.env['task.cost.sheet'].search([
                ('project_id', '=', self.project_id.id),
                ('task_id', '=', self.task_id.id),
            ])
            if existing:
                raise UserError(_('You cannot create more than one Cost Sheet for the same task.'))
            self.name = '%s - Cost Sheet' % self.task_id.name
            if 'project.budget.material.line' in self.env:
                self._fill_from_budget_lines(self.env['project.budget.material.line'].search([
                    ('task_id', '=', self.task_id.id),
                ]))

    @api.model
    def _project_budget_lines(self, project):
        """The project's Project Budget lines that belong to no task."""
        if 'project.budget.material.line' not in self.env or not project:
            return []
        return self.env['project.budget.material.line'].search([
            ('project_material_id.project_id', '=', project.id),
            ('project_material_id.state', '!=', 'rejected'),
            ('task_id', '=', False),
        ])

    def _fill_from_budget_lines(self, budget_lines):
        """Planned lines from Project Budget lines, when the sheet has none yet."""
        if self.material_task_cost_line_ids or self.bills_line_ids or self.overhead_task_cost_line_ids:
            return
        material, labour, overhead = self._budget_line_commands(budget_lines)
        self.material_task_cost_line_ids = material
        self.bills_line_ids = labour
        self.overhead_task_cost_line_ids = overhead

    @api.model
    def _budget_line_commands(self, budget_lines):
        """(material, labour, overhead) create commands for Project Budget lines."""
        material, labour, overhead = [], [], []
        for line in budget_lines:
            cost_type = self._budget_line_cost_type(line)
            if cost_type == 'overhead':
                overhead.append((0, 0, {
                    'product_id': line.product_id.id,
                    'description': line.name or line.product_id.name,
                    'quantity': line.quantity,
                    'uom_id': line.uom_id.id,
                    'unit_price': line.rate,
                    'subtotal': line.value,
                    'over_head_value': line.value,
                    'job_type': 'overhead',
                }))
                continue
            vals = {
                'product_id': line.product_id.id,
                'description': line.name or line.product_id.name,
                'quantity': line.quantity,
                'uom_id': line.uom_id.id,
                'unit_price': line.rate,
                'job_type': cost_type,
            }
            (labour if cost_type == 'labour' else material).append((0, 0, vals))
        return material, labour, overhead

    @api.model
    def _budget_line_cost_type(self, budget_line):
        """Which Cost Sheet tab a Project Budget material line belongs to.

        Expense category -> overhead, service product -> labour, goods -> material.
        """
        product = budget_line.product_id
        categ = product.categ_id or budget_line.category_id
        if 'expense' in (categ.complete_name or '').lower():
            return 'overhead'
        if product.type == 'service':
            return 'labour'
        return 'material'

    def action_create_purchase_order(self):
        self.ensure_one()
        return {
            'name': _('Purchase Order'),
            'type': 'ir.actions.act_window',
            'res_model': 'purchase.order',
            'view_mode': 'form',
            'context': {
                'default_project_id': self.project_id.id,
                'default_task_id': self.task_id.id,
                # the PO books on this very sheet (a Stage / Project sheet has no task to find it by)
                'default_task_cost_sheet_id': self.id,
            },
        }

    def purchase_order_line_button(self):
        self.ensure_one()
        return {
            'name': _('Purchase Order Lines'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'purchase.order.line',
            'domain': [('task_cost_sheet_id', '=', self.id)],
        }

    def invoice_line_button(self):
        self.ensure_one()
        return {
            'name': _('Invoice Lines'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'account.move.line',
            'domain': [('task_cost_sheet_id', '=', self.id)],
        }

    def action_confirm(self):
        return self.write({'stage': 'confirm'})

    def action_approve(self):
        return self.write({'stage': 'approve'})

    def action_done(self):
        return self.write({'stage': 'done', 'close_date': fields.Datetime.now()})

    @api.depends('material_task_cost_line_ids.subtotal')
    def _compute_total_material_cost(self):
        for rec in self:
            rec.total_material_cost = sum(rec.material_task_cost_line_ids.mapped('subtotal'))

    @api.depends('bills_line_ids.subtotal')
    def _compute_total_labour_cost(self):
        for rec in self:
            rec.total_labour_cost = sum(rec.bills_line_ids.mapped('subtotal'))

    @api.depends('overhead_task_cost_line_ids.over_head_value')
    def _compute_total_overhead_cost(self):
        # Sum the Overhead tab's own lines directly (same pattern as material/labour
        # totals), instead of re-deriving from project_id.rate. That re-derivation ignored
        # whatever the user actually entered in the Overhead tab (manually added lines, or
        # lines whose value was edited after _onchange_calc_overhead generated them), and
        # showed 0.00 whenever project_id.rate was unset even though real overhead lines existed.
        for rec in self:
            rec.total_overhead_cost = sum(rec.overhead_task_cost_line_ids.mapped('over_head_value'))

    @api.depends('total_material_cost', 'total_labour_cost', 'total_overhead_cost')
    def _compute_total_cost(self):
        for rec in self:
            rec.total_cost = rec.total_material_cost + rec.total_labour_cost + rec.total_overhead_cost

    @api.depends('company_id')
    def _compute_currency_id(self):
        for rec in self:
            rec.currency_id = rec.company_id.currency_id

    @api.onchange('bills_line_ids', 'material_task_cost_line_ids')
    def _onchange_calc_overhead(self):
        if not self.project_id.overhead_type or not self.project_id.rate:
            return
        lines = []
        source = (
            self.bills_line_ids if self.project_id.overhead_type == 'labour'
            else self.material_task_cost_line_ids
        )
        for line in source:
            lines.append((0, 0, {
                'date': line.date or False,
                'product_id': line.product_id.id or False,
                'description': line.description or False,
                'quantity': line.quantity or False,
                'uom_id': line.uom_id.id or False,
                'job_type': self.project_id.overhead_type,
                'over_head_value': line.subtotal * (self.project_id.rate / 100),
            }))
        self.overhead_task_cost_line_ids = lines


class TaskCostLine(models.Model):
    _name = 'task.cost.line'
    _description = 'Task Cost Sheet Line'

    material_task_cost_sheet_id = fields.Many2one('task.cost.sheet', string='Material Job Cost Sheet')
    labour_task_cost_sheet_id = fields.Many2one('task.cost.sheet', string='Labour Job Cost Sheet')
    date = fields.Datetime(string='Date', default=fields.Datetime.now)
    product_id = fields.Many2one('product.product', string='Product')
    description = fields.Text(string='Description')
    reference = fields.Char(string='Reference')
    quantity = fields.Float(string='Quantity')
    uom_id = fields.Many2one('uom.uom', string='UoM')
    unit_price = fields.Float(string='Cost/Unit Price', default=1.0)
    actual_purchase_qty = fields.Float(string='Actual Purchased Quantity', default=0.0)
    subtotal = fields.Monetary(
        compute='_compute_subtotal', string='Sub Total', store=True, currency_field='currency_id',
    )
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_currency_id', string='Currency', store=True,
    )
    job_type = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Job Cost Type')
    hours = fields.Float(string='Hours')
    # labour: Quantity = number of labourers, Hours = hours each; with only one of them
    # filled it is the total hours itself
    total_hours = fields.Float(string='Total Hours', compute='_compute_total_hours', store=True)
    actual_timesheet_hours = fields.Float(string='Actual Timesheet Hours')
    over_head_value = fields.Float(string='Overhead Value')
    total_over_head_value = fields.Float(string='Total Overhead')

    @api.depends('quantity', 'hours')
    def _compute_total_hours(self):
        for line in self:
            if line.hours and line.quantity:
                line.total_hours = line.quantity * line.hours
            else:
                line.total_hours = line.hours or line.quantity

    @api.depends('total_hours', 'unit_price')
    def _compute_subtotal(self):
        for line in self:
            line.subtotal = line.total_hours * line.unit_price

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if not self.product_id:
            return
        self.uom_id = self.product_id.uom_id
        self.description = self.product_id.name
        self.unit_price = self.product_id.lst_price

    @api.depends('material_task_cost_sheet_id.company_id', 'labour_task_cost_sheet_id.company_id')
    def _compute_currency_id(self):
        for line in self:
            company = (
                line.material_task_cost_sheet_id.company_id
                or line.labour_task_cost_sheet_id.company_id
                or self.env.company
            )
            line.currency_id = company.currency_id


class TaskCostOverHead(models.Model):
    _name = 'task.cost.overhead'
    _description = 'Cost Sheet Overhead Line'

    overhead_task_cost_sheet_id = fields.Many2one('task.cost.sheet', string='Overhead Job Cost Sheet')
    project_id = fields.Many2one('project.project', string='Project')
    date = fields.Datetime(string='Date', default=fields.Datetime.now)
    product_id = fields.Many2one('product.product', string='Product')
    description = fields.Text(string='Description')
    reference = fields.Char(string='Reference')
    quantity = fields.Float(string='Quantity', default=1.0)
    uom_id = fields.Many2one('uom.uom', string='UoM')
    unit_price = fields.Float(string='Cost/Unit Price', default=1.0)
    subtotal = fields.Monetary(string='Sub Total', currency_field='currency_id')
    currency_id = fields.Many2one(
        'res.currency', compute='_compute_currency_id', string='Currency', store=True,
    )
    job_type = fields.Selection([
        ('material', 'Material'),
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Job Cost Type')
    hours = fields.Float(string='Hours', default=0.0)
    actual_timesheet_hours = fields.Float(string='Actual Timesheet Hours', default=0.0)
    over_head_value = fields.Monetary(string='Overhead Value', currency_field='currency_id')
    total_over_head_value = fields.Float(string='Total Overhead')

    @api.depends('overhead_task_cost_sheet_id.company_id')
    def _compute_currency_id(self):
        for line in self:
            company = line.overhead_task_cost_sheet_id.company_id or self.env.company
            line.currency_id = company.currency_id
