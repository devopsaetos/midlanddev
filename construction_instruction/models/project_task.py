from odoo import fields, models, _


class ProjectTask(models.Model):
    _inherit = 'project.task'

    instruction_ids = fields.One2many('task.instruction.details', 'task_id', string='Instructions')
    instruction_count = fields.Integer(string='# Instructions', compute='_compute_instruction_count')

    def _compute_instruction_count(self):
        data = self.env['task.instruction.details']._read_group(
            [('task_id', 'in', self.ids)], ['task_id'], ['__count'],
        )
        counts = {task.id: count for task, count in data}
        for rec in self:
            rec.instruction_count = counts.get(rec.id, 0)

    def action_create_instruction(self):
        self.ensure_one()
        return {
            'name': _('Instruction'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'task.instruction.details',
            'context': {
                'default_project_id': self.project_id.id,
                'default_task_id': self.id,
                'default_company_id': self.company_id.id,
            },
        }

    def button_view_instruction(self):
        self.ensure_one()
        return {
            'name': _('Instructions'),
            'type': 'ir.actions.act_window',
            'view_mode': 'list,form',
            'res_model': 'task.instruction.details',
            'domain': [('task_id', '=', self.id)],
            'context': {
                'default_project_id': self.project_id.id,
                'default_task_id': self.id,
            },
        }
