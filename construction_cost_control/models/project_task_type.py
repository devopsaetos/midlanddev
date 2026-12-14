# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ProjectTaskType(models.Model):
    """Task stage (phase): its Stage Cost Sheet per project, with PO / Bill shortcuts."""
    _inherit = 'project.task.type'

    stage_cost_sheet_ids = fields.One2many(
        'task.cost.sheet', 'stage_id', string='Stage Cost Sheets', domain=[('sheet_type', '=', 'stage')])
    stage_task_total = fields.Integer(string='Tasks in Stage', compute='_compute_stage_cost_info')
    stage_sheet_missing = fields.Boolean(compute='_compute_stage_cost_info')

    def _stage_projects(self):
        """Projects this stage is used on - only the one it was opened from, when known."""
        self.ensure_one()
        project_id = self.env.context.get('default_project_id')
        if project_id and project_id in self.project_ids.ids:
            return self.env['project.project'].browse(project_id)
        return self.project_ids

    @api.depends('project_ids', 'stage_cost_sheet_ids')
    def _compute_stage_cost_info(self):
        for stage in self:
            if not stage._origin.id:
                stage.stage_task_total = 0
                stage.stage_sheet_missing = False
                continue
            projects = stage._stage_projects()
            stage.stage_task_total = self.env['project.task'].search_count(
                [('stage_id', '=', stage._origin.id), ('project_id', 'in', projects.ids)])
            stage.stage_sheet_missing = bool(projects - stage.stage_cost_sheet_ids.project_id)

    def action_create_stage_cost_sheet(self):
        self.ensure_one()
        projects = self._stage_projects()
        if not projects:
            raise UserError(_('Stage "%s" is not used on any project yet.', self.name))
        Sheet = self.env['task.cost.sheet']
        sheets = Sheet.browse()
        for project in projects:
            sheets |= Sheet._create_stage_sheets(project, self)
        if len(sheets) == 1:
            return sheets.action_open_sheet()
        return {
            'name': _('Stage Cost Sheets'),
            'type': 'ir.actions.act_window',
            'res_model': 'task.cost.sheet',
            'view_mode': 'list,form',
            'domain': [('id', 'in', sheets.ids)],
        }
