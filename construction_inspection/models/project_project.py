from odoo import fields, models, _


class ProjectProject(models.Model):
    _inherit = 'project.project'

    inspection_count = fields.Integer(string='# Inspections', compute='_compute_inspection_count')

    def _compute_inspection_count(self):
        data = self.env['task.inspection']._read_group(
            [('project_id', 'in', self.ids)], ['project_id'], ['__count'],
        )
        counts = {project.id: count for project, count in data}
        for rec in self:
            rec.inspection_count = counts.get(rec.id, 0)

    def button_view_inspection(self):
        self.ensure_one()
        return {
            'name': _('Inspections'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'task.inspection',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }
