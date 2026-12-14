from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .budget_sync import SYNC_KEY, sync_budget_lines

# a change to any of these on a Task Budget is copied to its Project Budget's lines
LINE_FIELDS = ('material_ids', 'service_ids', 'labour_ids', 'overhead_ids', 'task_id', 'project_budget_id')


class TaskBudget(models.Model):
    _name = 'task.budget'
    _description = 'Task Budget'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'sequence desc'

    sequence = fields.Char(string='Code', readonly=True, copy=False, default='New')
    name = fields.Char(string='Name', required=True, tracking=True)
    task_id = fields.Many2one('project.task', string='Task')
    # the task's project: a Task Budget does not need a Project Budget
    project_id = fields.Many2one(
        'project.project', string='Project',
        compute='_compute_project_id', store=True, readonly=False,
    )
    date_from = fields.Date(string='Start Date')
    date_to = fields.Date(string='End Date')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirmed', 'Confirmed'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ], string='State', default='draft', tracking=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    project_budget_id = fields.Many2one('project.budget', string='Project Budget')
    # Tasks a Task Budget may be raised against: the Project Budget's project tasks when one is
    # linked, else every task that belongs to a project (no Project Budget needed).
    available_task_ids = fields.Many2many(
        'project.task', string='Project Tasks', compute='_compute_available_task_ids',
    )
    material_ids = fields.One2many('task.budget.material.line', 'task_budget_id', string='Materials')
    # every labour/overhead line; labour_ids / overhead_ids are the per-tab views of it
    service_ids = fields.One2many('task.budget.service.line', 'task_budget_id', string='Services')
    labour_ids = fields.One2many(
        'task.budget.service.line', 'task_budget_id', string='Labour Lines',
        domain=[('cost_type', '=', 'labour')], context={'default_cost_type': 'labour'})
    overhead_ids = fields.One2many(
        'task.budget.service.line', 'task_budget_id', string='Overhead Lines',
        domain=[('cost_type', '=', 'overhead')], context={'default_cost_type': 'overhead'})
    # this Task Budget's own totals per cost category
    material_total = fields.Float(string='Material', compute='_compute_category_totals', store=True)
    labour_total = fields.Float(string='Labour', compute='_compute_category_totals', store=True)
    overhead_total = fields.Float(string='Overhead', compute='_compute_category_totals', store=True)
    total = fields.Float(string='Total', compute='_compute_category_totals', store=True)
    overrun_message = fields.Char(string='Over Budget', compute='_compute_overrun_message')
    # Figures already planned for this task on the Project Budget's Tasks tab
    budget_material_value = fields.Float(string='Budgeted Material', compute='_compute_budget_task_values')
    budget_service_value = fields.Float(string='Budgeted Service', compute='_compute_budget_task_values')
    budget_overhead_value = fields.Float(string='Budgeted Overhead', compute='_compute_budget_task_values')
    budget_total_value = fields.Float(string='Budgeted Total', compute='_compute_budget_task_values')

    @api.depends('task_id.project_id', 'project_budget_id.project_id')
    def _compute_project_id(self):
        for rec in self:
            rec.project_id = rec.task_id.project_id or rec.project_budget_id.project_id or rec.project_id

    @api.depends('project_budget_id.project_id', 'company_id')
    def _compute_available_task_ids(self):
        Task = self.env['project.task']
        for rec in self:
            project = rec.project_budget_id.project_id
            domain = [('project_id', '=', project.id)] if project else [('project_id', '!=', False)]
            if rec.company_id:
                domain.append(('company_id', 'in', [rec.company_id.id, False]))
            rec.available_task_ids = Task.search(domain)

    def _project_budget_for_task(self, task, create=False):
        """The Project Budget of the task's project. With `create`, a project that has none
        gets one (draft, no amounts yet), so a saved Task Budget always has its Project Budget."""
        Budget = self.env['project.budget']
        budget = Budget._budget_of_project(task.project_id)
        if not budget and create and task.project_id:
            project = task.project_id
            # one Project Budget per project, rejected ones included: never a second one
            if not Budget.sudo().search_count([('project_id', '=', project.id)]):
                # a Task Budget user may not have create rights on Project Budgets
                budget = Budget.sudo().create({
                    'name': project.name,
                    'project_id': project.id,
                    'company_id': (project.company_id or task.company_id or self.env.company).id,
                }).sudo(False)
        return budget

    @api.depends('material_ids.value', 'service_ids.value', 'service_ids.cost_type')
    def _compute_category_totals(self):
        for rec in self:
            rec.material_total = sum(rec.material_ids.mapped('value'))
            rec.labour_total = sum(rec.service_ids.filtered(lambda l: l.cost_type == 'labour').mapped('value'))
            rec.overhead_total = sum(rec.service_ids.filtered(lambda l: l.cost_type == 'overhead').mapped('value'))
            rec.total = rec.material_total + rec.labour_total + rec.overhead_total

    @api.depends('material_total', 'labour_total', 'overhead_total', 'state',
                 'project_budget_id.material_budget', 'project_budget_id.labour_budget',
                 'project_budget_id.overhead_budget')
    def _compute_overrun_message(self):
        for rec in self:
            budget = rec.project_budget_id
            rec.overrun_message = '; '.join(
                budget._overrun_lines(budget._task_budget_totals(extra=rec))) if budget else False

    @api.onchange('material_ids', 'service_ids', 'labour_ids', 'overhead_ids')
    def _onchange_lines_overrun(self):
        if self.overrun_message:
            return {'warning': {
                'title': _('Over Project Budget'),
                # only a warning: going over (or having no) Project Budget does not
                # stop the Task Budget from being confirmed or approved
                'message': _('%s\n\nThe Task Budget can still be confirmed and approved.')
                           % self.overrun_message,
            }}

    @api.depends('task_id', 'project_budget_id.task_ids.task_id',
                 'project_budget_id.task_ids.material_value', 'project_budget_id.task_ids.service_value',
                 'project_budget_id.task_ids.ovherhead_value', 'project_budget_id.task_ids.total_value')
    def _compute_budget_task_values(self):
        for rec in self:
            line = rec.project_budget_id.task_ids.filtered(lambda l: l.task_id == rec.task_id)[:1] \
                if rec.task_id else self.env['project.budget.tasks']
            rec.budget_material_value = line.material_value
            rec.budget_service_value = line.service_value
            rec.budget_overhead_value = line.ovherhead_value
            rec.budget_total_value = line.total_value

    @api.constrains('task_id', 'project_budget_id', 'state')
    def _check_task_in_project_budget(self):
        for rec in self:
            if not rec.task_id.project_id:
                raise ValidationError(_('A Task Budget needs a Task that belongs to a Project.'))
            if rec.project_budget_id and rec.task_id.project_id != rec.project_budget_id.project_id:
                raise ValidationError(_(
                    'Task "%(task)s" does not belong to Project "%(project)s" of Project Budget "%(budget)s".',
                    task=rec.task_id.name, project=rec.project_budget_id.project_id.name,
                    budget=rec.project_budget_id.name,
                ))
            if rec.state != 'rejected' and self.search_count([
                    ('id', '!=', rec.id), ('task_id', '=', rec.task_id.id), ('state', '!=', 'rejected')]):
                raise ValidationError(_('Task "%s" already has a Task Budget.') % rec.task_id.name)

    @api.onchange('project_budget_id')
    def _onchange_project_budget_id(self):
        if self.task_id and self.task_id.project_id != self.project_budget_id.project_id:
            self.task_id = False
            self.material_ids = [(5, 0, 0)]
            self.service_ids = [(5, 0, 0)]
        if self.project_budget_id:
            self.date_from = self.date_from or self.project_budget_id.date_from
            self.date_to = self.date_to or self.project_budget_id.date_to

    @api.onchange('task_id')
    def _onchange_task_id(self):
        """Carry forward what is already configured for this task: its material
        lines on the Project Budget and its labour lines on the Task Cost Sheet
        (the same source the Project Budget's task totals come from)."""
        if not self.task_id:
            return
        task = self.task_id
        # the task's project's Project Budget is linked automatically
        if self.project_budget_id.project_id != task.project_id:
            self.project_budget_id = self._project_budget_for_task(task)
        budget = self.project_budget_id
        if not self.name or self.name.startswith('BFQ '):
            self.name = 'BFQ ' + task.name
        # planned_date_begin only exists with project_enterprise installed
        start = task.planned_date_begin if 'planned_date_begin' in task._fields else False
        self.date_from = start.date() if start else (budget.date_from or self.date_from)
        self.date_to = task.date_deadline.date() if task.date_deadline \
            else (budget.date_to or self.date_to)

        materials = [(5, 0, 0)]
        services = [(5, 0, 0)]
        cost_type_of = self.env['task.cost.sheet']._budget_line_cost_type
        for line in budget.material_ids.filtered(lambda l: l.task_id == task):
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
            else:
                # labour is kept on the Project Budget as Number = labours, Length = hours each
                vals.update(cost_type=cost_type, number=line.number,
                            hours=(line.length * line.width * line.height) if cost_type == 'labour' else 1)
                services.append((0, 0, vals))
        self.material_ids = materials

        # nothing planned on the Project Budget for this task's labour: take the Cost Sheet's
        cost_sheet = self.env['task.cost.sheet'].search([('task_id', '=', task.id)], limit=1)
        has_labour = any(cmd[2].get('cost_type') == 'labour' for cmd in services[1:])
        for line in cost_sheet.bills_line_ids if not has_labour else []:
            both = line.hours and line.quantity
            services.append((0, 0, {
                'cost_type': 'labour',
                'category_id': line.product_id.categ_id.id,
                'product_id': line.product_id.id,
                'name': line.description or line.reference or line.product_id.display_name,
                'uom_id': line.uom_id.id or line.product_id.uom_id.id,
                'number': line.quantity if both else line.total_hours,
                'hours': line.hours if both else 1,
                'rate': line.unit_price,
            }))
        # the form edits the Labour / Overhead tabs (labour_ids / overhead_ids), not service_ids:
        # set those, else the loaded lines are not sent on save. Both are views of service_ids,
        # so clear it once (a clear on one tab would also drop the other tab's new lines).
        Service = self.env['task.budget.service.line']
        labour = Service.browse()
        overhead = Service.browse()
        for _cmd, _id, vals in services[1:]:
            line = Service.new(dict(vals, cost_type=vals.get('cost_type', 'labour')))
            if line.cost_type == 'overhead':
                overhead |= line
            else:
                labour |= line
        self.labour_ids = labour
        self.overhead_ids = overhead

    @api.model
    def default_get(self, field_names):
        res = super().default_get(field_names)
        ctx = self.env.context
        # Only treat active_id as a task when the active record really is a task
        # (otherwise a Project / Project Budget id would be taken as a task id).
        if not res.get('task_id') and ctx.get('active_model') == 'project.task' and ctx.get('active_id'):
            res['task_id'] = ctx['active_id']
        # Opened from a task: pre-select the Project Budget that task belongs to
        if res.get('task_id') and not res.get('project_budget_id') and 'project_budget_id' in field_names:
            budget_task = self.env['project.budget.tasks'].search(
                [('task_id', '=', res['task_id'])], order='id desc', limit=1,
            )
            if budget_task:
                res['project_budget_id'] = budget_task.project_budget_id.id
            else:
                budget = self._project_budget_for_task(self.env['project.task'].browse(res['task_id']))
                if budget:
                    res['project_budget_id'] = budget.id
        return res

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('sequence', 'New') == 'New':
                vals['sequence'] = self.env['ir.sequence'].next_by_code('task.budget.seq')
            task = self.env['project.task'].browse(vals.get('task_id'))
            if not vals.get('name') and task:
                vals['name'] = 'BFQ ' + task.name
            if task and not vals.get('project_budget_id'):
                vals['project_budget_id'] = self._project_budget_for_task(task, create=True).id or False
        records = super().create(vals_list)
        if not self.env.context.get(SYNC_KEY):
            records.filtered(lambda b: b.state != 'rejected')._push_lines_to_project_budget()
        return records

    def write(self, vals):
        if vals.get('task_id') and 'project_budget_id' not in vals:
            task = self.env['project.task'].browse(vals['task_id'])
            vals = dict(vals, project_budget_id=self._project_budget_for_task(task, create=True).id or False)
        res = super().write(vals)
        # saved lines are copied to the Project Budget straight away (not only on Approve)
        if not self.env.context.get(SYNC_KEY) and any(f in vals for f in LINE_FIELDS):
            self.filtered(lambda b: b.state != 'rejected')._push_lines_to_project_budget()
        return res

    def _check_form_complete(self):
        """A Task Budget is confirmed / approved with its lines filled in. A Project Budget is not
        needed: when the task's project has one it is linked (and must not be exceeded); one
        created later picks up the project's Task Budgets when it is confirmed."""
        for rec in self:
            missing = []
            if not rec.task_id:
                missing.append(_('Task'))
            budget = rec.project_budget_id or rec._project_budget_for_task(rec.task_id, create=True)
            if budget and not rec.project_budget_id:
                rec.project_budget_id = budget
            lines = list(rec.material_ids) + list(rec.service_ids)
            if not lines:
                missing.append(_('Budget lines: add at least one Material / Labour / Overhead line'))
            for line in lines:
                label = line.name or _('a line')
                if not line.name:
                    missing.append(_('Description on a line'))
                if line.rate <= 0:
                    missing.append(_('Rate on %s', label))
                if line.quantity <= 0:
                    missing.append(_('Qty on %s', label))
            if missing:
                raise UserError(_("Please fill in before confirming %(doc)s:\n\n- %(fields)s",
                                  doc=rec.display_name, fields='\n- '.join(missing)))

    def action_confirm(self):
        self._check_form_complete()
        return self.write({'state': 'confirmed'})

    def action_approved(self):
        self._check_form_complete()
        res = self.write({'state': 'approved'})
        self._push_lines_to_project_budget()
        return res

    def _project_budget_line_vals(self):
        """This Task Budget's lines as Project Budget (Materials tab) lines of its task.
        Labour is kept as Number = labours, Length = hours each, so Qty = total hours and
        Value = Qty x Rate, as on the Task Budget."""
        self.ensure_one()
        vals_list = []
        for line in self.material_ids:
            vals_list.append({
                'category_id': line.category_id.id, 'product_id': line.product_id.id,
                'name': line.name, 'uom_id': line.uom_id.id, 'rate': line.rate, 'cost_type': 'material',
                'number': line.number, 'length': line.length, 'width': line.width, 'height': line.height,
            })
        for line in self.service_ids:
            vals_list.append({
                'category_id': line.category_id.id, 'product_id': line.product_id.id,
                'name': line.name, 'uom_id': line.uom_id.id, 'rate': line.rate, 'cost_type': line.cost_type,
                'number': line.quantity,
                'length': (line.hours or 1) if line.cost_type == 'labour' else 1,
                'width': 1, 'height': 1,
            })
        for vals in vals_list:
            vals.update(project_material_id=self.project_budget_id.id, task_id=self.task_id.id)
        return vals_list

    def _push_lines_to_project_budget(self):
        """This Task Budget's lines are its task's lines on the Project Budget's Materials tab,
        so the Project Budget always shows what each Task Budget holds."""
        Line = self.env['project.budget.material.line']
        for rec in self.filtered(lambda b: b.project_budget_id and b.task_id):
            existing = Line.search([('project_material_id', '=', rec.project_budget_id.id),
                                    ('task_id', '=', rec.task_id.id)])
            sync_budget_lines(Line, existing, rec._project_budget_line_vals())

    def action_reject(self):
        res = self.write({'state': 'rejected'})
        # a rejected Task Budget's lines leave the Project Budget
        Line = self.env['project.budget.material.line'].with_context(**{SYNC_KEY: True})
        for rec in self.filtered(lambda b: b.project_budget_id and b.task_id):
            Line.search([('project_material_id', '=', rec.project_budget_id.id),
                         ('task_id', '=', rec.task_id.id)]).unlink()
        return res

    def action_reset_to_draft(self):
        res = self.write({'state': 'draft'})
        self._push_lines_to_project_budget()
        return res


class TaskBudgetMaterialLine(models.Model):
    _name = 'task.budget.material.line'
    _inherit = 'construction.budget.line.mixin'
    _description = 'Task Budget Material Line'

    task_budget_id = fields.Many2one('task.budget', string='Task Budget')
    category_id = fields.Many2one('product.category', string='Product Category', ondelete='cascade')
    # the category's Default Budget Product (lines are entered by Description + Rate)
    product_id = fields.Many2one(
        'product.product', string='Product',
        compute='_compute_product_id', store=True, readonly=False, precompute=True,
    )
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

    def _cc_budget_company(self):
        return self.task_budget_id.company_id or self.env.company


class TaskBudgetServiceLine(models.Model):
    _name = 'task.budget.service.line'
    _inherit = 'construction.budget.line.mixin'
    _description = 'Task Budget Labour / Overhead Line'

    task_budget_id = fields.Many2one('task.budget', string='Task Budget')
    cost_type = fields.Selection([
        ('labour', 'Labour'),
        ('overhead', 'Overhead'),
    ], string='Cost Type', default='labour', required=True)
    category_id = fields.Many2one('product.category', string='Product Category', ondelete='cascade')
    # the category's Default Budget Product (lines are entered by Description + Rate)
    product_id = fields.Many2one(
        'product.product', string='Product',
        compute='_compute_product_id', store=True, readonly=False, precompute=True,
    )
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
    # labour: Qty = number of labourers, Hours = hours each, Rate = per hour.
    # Hours left at 0 = not paid by the hour: Value = Qty x Rate (rate per labourer / job).
    # Overhead lines keep Hours at 1 (column not shown), so their Value stays Qty x Rate.
    hours = fields.Float(string='Hours / Labour', default=1)
    total_hours = fields.Float(string='Total Hours', compute='_compute_total_hours', store=True)

    @api.depends('number', 'length', 'width', 'height')
    def _compute_quantity(self):
        for rec in self:
            rec.quantity = rec.number * rec.length * rec.width * rec.height

    def _inverse_quantity(self):
        # labour/overhead lines are entered as Qty x Rate only (no dimensions on the form)
        for rec in self:
            rec.write({'number': rec.quantity, 'length': 1, 'width': 1, 'height': 1})

    @api.depends('quantity', 'hours')
    def _compute_total_hours(self):
        for rec in self:
            rec.total_hours = rec.quantity * rec.hours

    @api.depends('quantity', 'hours', 'rate')
    def _compute_value(self):
        for rec in self:
            rec.value = rec.quantity * (rec.hours or 1) * rec.rate

    def _cc_budget_cost_type(self):
        return self.cost_type or 'labour'

    def _cc_budget_company(self):
        return self.task_budget_id.company_id or self.env.company
