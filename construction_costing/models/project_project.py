from odoo import _, fields, models
from odoo.exceptions import UserError


class ProjectProject(models.Model):
    _inherit = 'project.project'

    overhead_type = fields.Selection([
        ('labour', 'Labour'),
        ('material', 'Material'),
    ], string='Overhead Application Basis')
    rate = fields.Float(string='Absorption Rate (%)')
    # all the project's Cost Sheets: its own Project Cost Sheet and the Task Cost Sheets
    cost_sheet_count = fields.Integer(string='Cost Sheets', compute='_compute_cost_sheet_count')
    has_project_cost_sheet = fields.Boolean(compute='_compute_cost_sheet_count')

    def _compute_cost_sheet_count(self):
        sheets = self.env['task.cost.sheet']
        counts = dict(sheets._read_group([('project_id', 'in', self.ids)], ['project_id'], ['__count']))
        with_own = sheets.search([('sheet_type', '=', 'project'), ('project_id', 'in', self.ids)]).project_id
        for project in self:
            project.cost_sheet_count = counts.get(project._origin, 0)
            project.has_project_cost_sheet = project._origin in with_own

    def action_open_project_cost_sheet(self):
        """Open the project's own Cost Sheet, or a new one filled from the Project Budget."""
        self.ensure_one()
        view_id = self.env.ref('construction_costing.task_cost_sheet_form_view').id
        action = {
            'name': _('Project Cost Sheet'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'form',
            'views': [(view_id, 'form')],
        }
        sheet = self.env['task.cost.sheet']._project_sheet(self)
        if sheet:
            action['res_id'] = sheet.id
        else:
            action['context'] = {
                'default_sheet_type': 'project',
                'default_project_id': self.id,
                'default_company_id': self.company_id.id or self.env.company.id,
                'from_project': True,
            }
        return action

    def action_create_stage_cost_sheets(self):
        """One Cost Sheet per task stage of the project (the missing ones are created)."""
        self.ensure_one()
        if not self.type_ids:
            raise UserError(_('Project "%s" has no task stages yet. Add stages to its tasks first.', self.name))
        sheets = self.env['task.cost.sheet']._create_stage_sheets(self)
        return {
            'name': _('Stage Cost Sheets'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'list,form',
            'domain': [('id', 'in', sheets.ids)],
            'context': {'default_project_id': self.id, 'default_sheet_type': 'stage'},
        }

    def action_view_cost_sheets(self):
        self.ensure_one()
        return {
            'name': _('Cost Sheets'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id, 'search_default_group_type': 1},
        }
