from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import is_html_empty


class QualityChecklist(models.Model):
    _name = 'quality.checklist'
    _description = 'Quality Checklist'
    _order = 'name'

    name = fields.Char(string='Name', required=True)
    code = fields.Char(string='Code')
    active = fields.Boolean(default=True)


class TaskInstruction(models.Model):
    _name = 'task.instruction'
    _description = 'Task Instruction'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string='Name', required=True, tracking=True)
    code = fields.Char(string='Code', tracking=True)
    active = fields.Boolean(default=True)
    description = fields.Html(string='Description')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'task_instruction_attachment_rel', 'instruction_id', 'attachment_id',
        string='Reference Documents',
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._link_attachments()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'attachment_ids' in vals:
            self._link_attachments()
        return res

    def _link_attachments(self):
        # Files uploaded through many2many_binary on an unsaved record come in with
        # res_id=0; attach them to this record so access rules follow it.
        for rec in self:
            rec.attachment_ids.filtered(lambda a: not a.res_id).write({
                'res_model': self._name,
                'res_id': rec.id,
            })


class TaskInstructionDetails(models.Model):
    _name = 'task.instruction.details'
    _description = 'Task Instruction Details'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Reference', readonly=True, copy=False, default=lambda self: _('New'))
    task_instruction_id = fields.Many2one('task.instruction', string='Instruction', tracking=True)
    project_id = fields.Many2one(
        'project.project', string='Project', tracking=True,
        compute='_compute_project_id', store=True, readonly=False,
    )
    task_id = fields.Many2one(
        'project.task', string='Task', tracking=True,
        domain="[('project_id', '=?', project_id)]",
    )
    quality_checklist_ids = fields.Many2many('quality.checklist', string='Quality Checklist')
    date = fields.Date(string='Date', default=fields.Date.context_today)
    user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user, tracking=True)
    supervisor_id = fields.Many2one('res.users', string='Supervisor', tracking=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    description = fields.Html(string='Description')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'task_instruction_details_attachment_rel', 'instruction_details_id', 'attachment_id',
        string='Instruction Photos',
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('start', 'Started'),
        ('pause', 'Paused'),
        ('finished', 'Finished'),
    ], string='State', default='draft', copy=False, tracking=True)

    @api.depends('task_id')
    def _compute_project_id(self):
        for rec in self:
            if rec.task_id:
                rec.project_id = rec.task_id.project_id

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.task_id and self.task_id.project_id != self.project_id:
            self.task_id = False

    @api.onchange('task_instruction_id')
    def _onchange_task_instruction_id(self):
        if self.task_instruction_id.description and not self.description:
            self.description = self.task_instruction_id.description

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('task.instruction.details') or _('New')
        records = super().create(vals_list)
        records._link_attachments()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'attachment_ids' in vals:
            self._link_attachments()
        return res

    def _link_attachments(self):
        for rec in self:
            rec.attachment_ids.filtered(lambda a: not a.res_id).write({
                'res_model': self._name,
                'res_id': rec.id,
            })

    def _check_form_complete(self, step):
        for rec in self:
            missing = [rec._fields[f].string for f in ('task_instruction_id', 'project_id', 'task_id', 'supervisor_id')
                       if not rec[f]]
            if is_html_empty(rec.description):
                missing.append(rec._fields['description'].string)
            if missing:
                raise UserError(_("Please fill in before %(step)s %(doc)s:\n\n- %(fields)s",
                                  step=step, doc=rec.display_name, fields='\n- '.join(missing)))

    def action_start(self):
        self._check_form_complete(_('starting'))
        self.write({'state': 'start'})

    def action_pause(self):
        self.write({'state': 'pause'})

    def action_finish(self):
        self.write({'state': 'finished'})

    def action_set_to_draft(self):
        self.write({'state': 'draft'})
