from odoo import api, fields, models, _
from odoo.exceptions import UserError


class TaskInspection(models.Model):
    _name = 'task.inspection'
    _description = 'Task Inspection'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    reference = fields.Char(string='Reference', readonly=True, copy=False, default=lambda self: _('New'))
    name = fields.Char(string='Name', required=True, tracking=True)
    project_id = fields.Many2one('project.project', string='Project', tracking=True)
    task_id = fields.Many2one(
        'project.task', string='Task', tracking=True,
        domain="[('project_id', '=?', project_id)]",
    )
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Analytic Account',
        compute='_compute_analytic_account_id', store=True, readonly=False,
    )
    inspection_type_id = fields.Many2one('inspection.type', string='Inspection Type', tracking=True)
    inspection_result_id = fields.Many2one('inspection.result', string='Inspection Result', tracking=True)
    inspection_date = fields.Date(string='Date', default=fields.Date.context_today)
    inspection_start_date = fields.Datetime(string='Inspection Start Date', default=fields.Datetime.now)
    inspection_end_date = fields.Datetime(string='End Date')
    inspection_location = fields.Char(string='Inspection Location')
    responsible_user_id = fields.Many2one('res.users', string='Responsible', default=lambda self: self.env.user)
    inspection_responsible_id = fields.Many2one('res.partner', string='Inspection Responsible')
    subcontractor_id = fields.Many2one('res.partner', string='Subcontractor')
    reference_specification = fields.Char(string='Reference Specification')
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    notes = fields.Text(string='Notes')
    result_description = fields.Text(string='Result Description')
    attachment_ids = fields.Many2many(
        'ir.attachment', 'task_inspection_attachment_rel', 'inspection_id', 'attachment_id',
        string='Inspection Photos',
    )
    line_ids = fields.One2many('task.inspection.line', 'inspection_id', string='Inspection Lines')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('confirm', 'Confirmed'),
        ('process', 'In Process'),
        ('complete', 'Completed'),
        ('cancel', 'Cancelled'),
    ], string='State', default='draft', copy=False, tracking=True)

    confirmed_by_id = fields.Many2one('res.users', string='Confirmed By', readonly=True, copy=False)
    processed_by_id = fields.Many2one('res.users', string='Processed By', readonly=True, copy=False)
    completed_by_id = fields.Many2one('res.users', string='Completed By', readonly=True, copy=False)
    cancelled_by_id = fields.Many2one('res.users', string='Cancelled By', readonly=True, copy=False)
    confirm_date = fields.Datetime(string='Confirm Date', readonly=True, copy=False)
    process_date = fields.Datetime(string='Process Date', readonly=True, copy=False)
    complete_date = fields.Datetime(string='Complete Date', readonly=True, copy=False)
    cancel_date = fields.Datetime(string='Cancel Date', readonly=True, copy=False)

    @api.depends('project_id')
    def _compute_analytic_account_id(self):
        for rec in self:
            rec.analytic_account_id = rec.project_id.account_id

    @api.onchange('project_id')
    def _onchange_project_id(self):
        if self.task_id and self.task_id.project_id != self.project_id:
            self.task_id = False

    @api.onchange('task_id')
    def _onchange_task_id(self):
        if self.task_id and not self.project_id:
            self.project_id = self.task_id.project_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('reference', _('New')) == _('New'):
                vals['reference'] = self.env['ir.sequence'].next_by_code('task.inspection') or _('New')
        records = super().create(vals_list)
        records._link_attachments()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'attachment_ids' in vals:
            self._link_attachments()
        return res

    def _link_attachments(self):
        # Photos uploaded through many2many_binary are created unlinked (res_id=0 on a
        # new record); attach them to the inspection so access rules follow the record.
        for rec in self:
            rec.attachment_ids.filtered(lambda a: not a.res_id).write({
                'res_model': self._name,
                'res_id': rec.id,
            })

    def _check_form_complete(self, step):
        for rec in self:
            missing = []
            for fname in ('name', 'project_id', 'task_id', 'inspection_type_id', 'inspection_location',
                          'inspection_responsible_id'):
                if not rec[fname]:
                    missing.append(rec._fields[fname].string)
            if not rec.line_ids:
                missing.append(_('Inspection Lines: add at least one line'))
            for line in rec.line_ids.filtered(lambda l: not l.inspection_value_id):
                missing.append(_('Inspection Value on line %s', line.description or line.sequence))
            if step == _('completing'):
                if not rec.inspection_result_id:
                    missing.append(rec._fields['inspection_result_id'].string)
                if not rec.inspection_end_date:
                    missing.append(rec._fields['inspection_end_date'].string)
                for line in rec.line_ids.filtered(lambda l: not l.inspection_result_id):
                    missing.append(_('Inspection Result on line %s',
                                     line.inspection_value_id.display_name or line.description or line.sequence))
            if missing:
                raise UserError(_("Please fill in before %(step)s %(doc)s:\n\n- %(fields)s",
                                  step=step, doc=rec.display_name, fields='\n- '.join(missing)))

    def action_confirm(self):
        self._check_form_complete(_('confirming'))
        self.write({
            'state': 'confirm',
            'confirmed_by_id': self.env.uid,
            'confirm_date': fields.Datetime.now(),
        })

    def action_process(self):
        self.write({
            'state': 'process',
            'processed_by_id': self.env.uid,
            'process_date': fields.Datetime.now(),
        })

    def action_complete(self):
        self._check_form_complete(_('completing'))
        self.write({
            'state': 'complete',
            'completed_by_id': self.env.uid,
            'complete_date': fields.Datetime.now(),
        })

    def action_cancel(self):
        self.write({
            'state': 'cancel',
            'cancelled_by_id': self.env.uid,
            'cancel_date': fields.Datetime.now(),
        })

    def action_set_to_draft(self):
        self.write({'state': 'draft'})


class TaskInspectionLine(models.Model):
    _name = 'task.inspection.line'
    _description = 'Task Inspection Line'

    inspection_id = fields.Many2one('task.inspection', string='Inspection', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    inspection_value_id = fields.Many2one('inspection.value', string='Inspection Value')
    inspection_result_id = fields.Many2one('inspection.result', string='Inspection Result')
    description = fields.Char(string='Description')
