from odoo import fields, models


class MaintenanceRecoveryWizard(models.TransientModel):
    _name = 'maintenance.recovery.wizard'
    _description = 'Maintenance Recovery Report Wizard'

    society_id = fields.Many2one('society', 'Society', domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one('society', 'Phase', domain="[('society_id', '=', society_id), ('is_society', '!=', True)]")
    sector_ids = fields.Many2many('sector')
    category_id = fields.Many2one('plot.category', 'Category')
    product_id = fields.Many2one('unit.category.type', 'Product')
    date_from = fields.Date('Start Date')
    date_to = fields.Date(string='End Date')
    agent_ids = fields.Many2many(
        'res.users', string='Recovery Agent', domain="[('maintenance_recovery_agent', '=', True)]",
        help='Files assigned to these recovery agents. Empty = all files.',
    )

    def process_report(self):
        data = {
            'form': self.read([
                'society_id', 'phase_id', 'sector_ids', 'category_id',
                'product_id', 'date_from', 'date_to', 'agent_ids',
            ])[0]
        }
        return self.env.ref('society_maintenance.action_report_maintenance_recovery_report').report_action(
            self, data=data
        )
