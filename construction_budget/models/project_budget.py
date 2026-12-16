from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

from .budget_sync import SYNC_KEY

# Cost categories budgeted per Project and per Task (label, task.budget total field)
BUDGET_CATEGORIES = [
    ('material', 'Material'),
    ('labour', 'Labour'),
    ('overhead', 'Overhead'),
]


class ProjectBudget(models.Model):
    _name = 'project.budget'
    _description = 'Project Budget'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence desc'

    sequence = fields.Char(string='Code', readonly=True, copy=False, default='New')
    name = fields.Char(string='Name', required=True, tracking=True)
    project_id = fields.Many2one('project.project', string='Project', required=True)
    customer_id = fields.Many2one(
        'res.partner', string='Customer',
        related='project_id.partner_id', readonly=True,
    )
    date_from = fields.Date(string='Start Date')
    date_to = fields.Date(string='End Date')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ], string='State', default='draft', tracking=True)
    budget_from_task = fields.Selection([
        ('yes', 'Yes'),
        ('no', 'No'),
    ], string='Get Budget from Task', default='no')
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    task_budget_ids = fields.One2many('task.budget', 'project_budget_id', string='Task Budgets')
    material_ids = fields.One2many(
        'project.budget.material.line', 'project_material_id', string='Materials',
    )
    task_ids = fields.One2many('project.budget.tasks', 'project_budget_id', string='Tasks')

    # Project-level budget per cost category - the ceiling the Task Budgets are held to
    material_budget = fields.Float(string='Material Budget', tracking=True)
    labour_budget = fields.Float(string='Labour Budget', tracking=True)
    overhead_budget = fields.Float(string='Overhead Budget', tracking=True)
    total_budget = fields.Float(string='Total Budget', compute='_compute_total_budget', store=True)
    # What the project's Task Budgets add up to (rejected ones left out)
    task_material_total = fields.Float(string='Task Budgets: Material', compute='_compute_task_rollup')
    task_labour_total = fields.Float(string='Task Budgets: Labour', compute='_compute_task_rollup')
    task_overhead_total = fields.Float(string='Task Budgets: Overhead', compute='_compute_task_rollup')
    task_total = fields.Float(string='Task Budgets: Total', compute='_compute_task_rollup')
    remaining_material = fields.Float(string='Unallocated Material', compute='_compute_task_rollup')
    remaining_labour = fields.Float(string='Unallocated Labour', compute='_compute_task_rollup')
    remaining_overhead = fields.Float(string='Unallocated Overhead', compute='_compute_task_rollup')
    remaining_total = fields.Float(string='Unallocated Total', compute='_compute_task_rollup')
    is_overrun = fields.Boolean(string='Over Budget', compute='_compute_task_rollup')
    overrun_message = fields.Char(compute='_compute_task_rollup')

    _project_uniq = models.Constraint(
        'unique(project_id)', 'You cannot create more than one Budget for the same Project.')

    @api.depends('material_budget', 'labour_budget', 'overhead_budget')
    def _compute_total_budget(self):
        for rec in self:
            rec.total_budget = rec.material_budget + rec.labour_budget + rec.overhead_budget

    def _task_budget_totals(self, extra=None):
        """{category: amount} summed over this budget's non-rejected Task Budgets.
        `extra` (a task.budget, possibly unsaved) is counted with its current
        values instead of its stored ones."""
        self.ensure_one()
        budgets = self.task_budget_ids.filtered(lambda b: b.state != 'rejected')
        if extra:
            budgets = budgets.filtered(lambda b: b.id != extra._origin.id)
        totals = {key: sum(budgets.mapped('%s_total' % key)) for key, _label in BUDGET_CATEGORIES}
        if extra and extra.state != 'rejected':
            for key, _label in BUDGET_CATEGORIES:
                totals[key] += extra['%s_total' % key]
        return totals

    def _overrun_lines(self, totals):
        """Human-readable 'Category: allocated X > budget Y' for each category over budget."""
        self.ensure_one()
        lines = []
        if not (self.material_budget or self.labour_budget or self.overhead_budget):
            # no amounts entered yet (e.g. created on its own from a Task Budget): no ceiling to go over
            return lines
        for key, label in BUDGET_CATEGORIES:
            budget = self['%s_budget' % key]
            if totals[key] > budget + 0.005:
                lines.append(_('%(cat)s: Task Budgets %(alloc).2f exceed Project Budget %(budget).2f',
                               cat=label, alloc=totals[key], budget=budget))
        return lines

    @api.depends('material_budget', 'labour_budget', 'overhead_budget',
                 'task_budget_ids.state', 'task_budget_ids.material_total',
                 'task_budget_ids.labour_total', 'task_budget_ids.overhead_total')
    def _compute_task_rollup(self):
        for rec in self:
            totals = rec._task_budget_totals()
            rec.task_material_total = totals['material']
            rec.task_labour_total = totals['labour']
            rec.task_overhead_total = totals['overhead']
            rec.task_total = sum(totals.values())
            rec.remaining_material = rec.material_budget - totals['material']
            rec.remaining_labour = rec.labour_budget - totals['labour']
            rec.remaining_overhead = rec.overhead_budget - totals['overhead']
            rec.remaining_total = rec.total_budget - rec.task_total
            lines = rec._overrun_lines(totals)
            rec.is_overrun = bool(lines)
            rec.overrun_message = '; '.join(lines)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('sequence', 'New') == 'New':
                vals['sequence'] = self.env['ir.sequence'].next_by_code('project.budget.seq')
        records = super().create(vals_list)
        # Task Budgets raised before the Project Budget existed join it straight away
        records._link_task_budgets()
        return records

    @api.model
    def default_get(self, field_names):
        res = super().default_get(field_names)
        ctx = self.env.context
        # only an active Project is taken as the budget's project (not a task / budget id)
        if ctx.get('active_model') == 'project.project' and ctx.get('active_id'):
            res['project_id'] = ctx['active_id']
        return res

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.project_id:
            count = self.env['project.budget'].search_count(
                [('project_id', '=', self.project_id.id)]
            )
            if count > 0:
                raise UserError(_('You cannot create more than one Budget for the same Project.'))

    @api.onchange('budget_from_task')
    def _onchange_budget_from_task(self):
        # Pulls from task.cost.sheet (actual costed material/labour/overhead per task),
        # not the separate task.budget model — task.budget is a distinct, disconnected
        # budgeting concept that in practice never gets created/approved, so this always
        # produced empty rows. Cost Sheet is the record that's actually kept up to date.
        if self.budget_from_task == 'yes':
            cost_sheets = self.env['task.cost.sheet'].search([
                ('project_id', '=', self.project_id.id),
            ])
            materials = []
            tasks = []
            for cs in cost_sheets:
                for line in cs.material_task_cost_line_ids:
                    materials.append((0, 0, {
                        'task_id': cs.task_id.id,
                        'product_id': line.product_id.id,
                        'uom_id': line.uom_id.id,
                        'number': line.quantity,
                        'rate': line.unit_price,
                    }))
                tasks.append((0, 0, {
                    'task_id': cs.task_id.id,
                    'material_value': cs.total_material_cost,
                    'service_value': cs.total_labour_cost,
                    'ovherhead_value': cs.total_overhead_cost,
                    'total_value': cs.total_cost,
                }))
            self.material_ids = materials
            self.task_ids = tasks
        else:
            self.material_ids = False
            self.task_ids = False

    @api.model
    def _budget_of_project(self, project):
        """The project's (single) Project Budget that is not rejected."""
        if not project:
            return self.browse()
        return self.search([('project_id', '=', project.id), ('state', '!=', 'rejected')], limit=1)

    def _check_form_complete(self):
        for rec in self:
            missing = []
            if not rec.name:
                missing.append(_('Name'))
            if not rec.project_id:
                missing.append(_('Project'))
            if not (rec.material_budget or rec.labour_budget or rec.overhead_budget):
                missing.append(_('Material / Labour / Overhead Budget (at least one amount)'))
            if missing:
                raise UserError(_("Please fill in before confirming %(doc)s:\n\n- %(fields)s",
                                  doc=rec.display_name, fields='\n- '.join(missing)))

    def _link_task_budgets(self):
        """Task Budgets of this project's tasks raised before the Project Budget existed
        (or never linked) join it, so every task budget of the project counts here: their
        lines go to the Project Budget's Materials tab (rejected ones are linked only)."""
        TaskBudget = self.env['task.budget'].with_context(**{SYNC_KEY: True})
        for rec in self.filtered(lambda b: b.project_id and b.state != 'rejected'):
            budgets = TaskBudget.search([
                ('task_id.project_id', '=', rec.project_id.id),
                ('project_budget_id', '=', False),
            ])
            if budgets:
                budgets.write({'project_budget_id': rec.id})
                budgets.filtered(lambda b: b.state != 'rejected')._push_lines_to_project_budget()

    @api.model
    def _task_budget_line_commands(self, lines):
        """(material_ids, service_ids) create commands of a Task Budget from Project Budget lines
        of its task: the reverse of task.budget._project_budget_line_vals (labour is kept here as
        Number = labours, Length x Width x Height = hours each)."""
        cost_type_of = self.env['task.cost.sheet']._budget_line_cost_type
        materials, services = [], []
        for line in lines:
            vals = {
                'category_id': line.category_id.id or line.product_id.categ_id.id,
                'product_id': line.product_id.id,
                'name': line.name,
                'uom_id': line.uom_id.id or line.product_id.uom_id.id,
                'rate': line.rate,
            }
            cost_type = cost_type_of(line)
            if cost_type == 'material':
                vals.update(number=line.number, length=line.length, width=line.width, height=line.height)
                materials.append((0, 0, vals))
            elif cost_type == 'labour':
                vals.update(cost_type='labour', number=line.number,
                            hours=line.length * line.width * line.height)
                services.append((0, 0, vals))
            else:
                vals.update(cost_type='overhead', number=line.quantity, hours=1)
                services.append((0, 0, vals))
        return materials, services

    def _create_task_budgets(self):
        """Every task with lines on this Project Budget gets its (draft) Task Budget holding
        those lines, so the data is kept on the Task Budget too."""
        TaskBudget = self.env['task.budget'].with_context(**{SYNC_KEY: True})
        created = TaskBudget
        for rec in self:
            for task in rec.material_ids.task_id:
                if TaskBudget.search_count([('task_id', '=', task.id), ('state', '!=', 'rejected')]):
                    continue
                materials, services = self._task_budget_line_commands(
                    rec.material_ids.filtered(lambda l: l.task_id == task))
                created |= TaskBudget.create({
                    'task_id': task.id,
                    'project_budget_id': rec.id,
                    'date_from': rec.date_from,
                    'date_to': rec.date_to,
                    'company_id': rec.company_id.id,
                    'material_ids': materials,
                    'service_ids': services,
                })
        return created

    def action_confirm(self):
        self._check_form_complete()
        res = self.write({'state': 'confirmed'})
        self._link_task_budgets()
        self._create_task_budgets()
        return res

    def action_approved(self):
        self._check_form_complete()
        res = self.write({'state': 'approved'})
        self._link_task_budgets()
        self._create_task_budgets()
        return res

    def action_reject(self):
        return self.write({'state': 'rejected'})

    def action_reset_to_draft(self):
        return self.write({'state': 'draft'})


class ProjectBudgetTasks(models.Model):
    _name = 'project.budget.tasks'
    _description = 'Project Budget Task Line'

    project_budget_id = fields.Many2one('project.budget', string='Project Budget')
    task_id = fields.Many2one('project.task', string='Task')
    material_value = fields.Float(string='Material')
    service_value = fields.Float(string='Service')
    ovherhead_value = fields.Float(string='Overhead')  # keep original spelling — avoids DB column rename
    total_value = fields.Float(string='Total')

    @api.onchange('task_id')
    def _onchange_task_id(self):
        if self.task_id:
            cost_sheet = self.env['task.cost.sheet'].search(
                [('task_id', '=', self.task_id.id)], limit=1,
            )
            if cost_sheet:
                self.material_value = cost_sheet.total_material_cost
                self.service_value = cost_sheet.total_labour_cost
                self.ovherhead_value = cost_sheet.total_overhead_cost
                self.total_value = cost_sheet.total_cost

    def detail_task_budgeting(self):
        self.ensure_one()
        cost_sheet = self.env['task.cost.sheet'].search(
            [('task_id', '=', self.task_id.id)], limit=1,
        )
        return {
            'name': _('Task Cost Sheet'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'task.cost.sheet',
            'target': 'new',
            'res_id': cost_sheet.id,
            'context': {'default_task_id': self.task_id.id},
        }


class ProjectBudgetProjectExt(models.Model):
    _inherit = 'project.project'

    budget_count = fields.Integer(string='# Budgets', compute='_compute_budget_count')
    project_budget_id = fields.Many2one('project.budget', compute='_compute_budget_count')
    budget_material = fields.Float(string='Material Budget', compute='_compute_budget_count')
    budget_labour = fields.Float(string='Labour Budget', compute='_compute_budget_count')
    budget_overhead = fields.Float(string='Overhead Budget', compute='_compute_budget_count')
    budget_total = fields.Float(string='Total Budget', compute='_compute_budget_count')
    budget_task_material = fields.Float(string='Task Budgets: Material', compute='_compute_budget_count')
    budget_task_labour = fields.Float(string='Task Budgets: Labour', compute='_compute_budget_count')
    budget_task_overhead = fields.Float(string='Task Budgets: Overhead', compute='_compute_budget_count')
    budget_task_total = fields.Float(string='Task Budgets: Total', compute='_compute_budget_count')
    budget_is_overrun = fields.Boolean(string='Over Budget', compute='_compute_budget_count')
    budget_overrun_message = fields.Char(string='Over Budget Message', compute='_compute_budget_count')

    def _compute_budget_count(self):
        data = self.env['project.budget']._read_group(
            [('project_id', 'in', self.ids)], ['project_id'], ['__count'],
        )
        counts = {project.id: count for project, count in data}
        budgets = {b.project_id.id: b for b in self.env['project.budget'].search([('project_id', 'in', self.ids)])}
        for rec in self:
            rec.budget_count = counts.get(rec.id, 0)
            budget = budgets.get(rec.id, self.env['project.budget'])
            rec.project_budget_id = budget
            rec.budget_material = budget.material_budget
            rec.budget_labour = budget.labour_budget
            rec.budget_overhead = budget.overhead_budget
            rec.budget_total = budget.total_budget
            rec.budget_task_material = budget.task_material_total
            rec.budget_task_labour = budget.task_labour_total
            rec.budget_task_overhead = budget.task_overhead_total
            rec.budget_task_total = budget.task_total
            rec.budget_is_overrun = budget.is_overrun
            rec.budget_overrun_message = budget.overrun_message

    def action_create_project_budget(self):
        self.ensure_one()
        if self.budget_count > 0:
            raise UserError(_('You cannot create more than one Budget for the same Project.'))
        view_id = self.env.ref('construction_budget.project_budget_view_form').id
        return {
            'name': _('Project Budget'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'views': [(view_id, 'form')],
            'res_model': 'project.budget',
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    def button_view_project_budget(self):
        self.ensure_one()
        return {
            'name': _('Project Budget'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'project.budget',
            'domain': [('project_id', '=', self.id)],
            'context': dict(self.env.context),
        }
