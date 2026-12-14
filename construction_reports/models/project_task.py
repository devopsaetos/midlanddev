from odoo import api, models


class ProjectTask(models.Model):
    _inherit = 'project.task'

    @api.depends('project_id')
    @api.depends_context('construction_task_with_project')
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get('construction_task_with_project'):
            for task in self:
                if task.project_id:
                    task.display_name = '%s / %s' % (task.project_id.display_name, task.display_name)
