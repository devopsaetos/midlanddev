from datetime import datetime, timedelta
from odoo import models, fields


class MaintenanceCollectionWizard(models.TransientModel):
    _name = 'maintenance.collection.report'
    _description = 'Maintenance Collection Report'

    def filter_category_ids(self):
        return [('id', 'in', self.env['file'].search([]).mapped('category_id').ids)]

    def filter_unit_category_type_ids(self):
        return [('id', 'in', self.env['file'].search([]).mapped('unit_category_type_id').ids)]

    category_ids = fields.Many2many('plot.category', string='Category', domain=lambda self: self.filter_category_ids())
    unit_category_type_ids = fields.Many2many(
        'unit.category.type', string='Product', domain=lambda self: self.filter_unit_category_type_ids()
    )
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company.id, string='Company')
    society_ids = fields.Many2many('society', string='Society', domain="[('is_society', '=', True)]")
    sector_id = fields.Many2many('sector', string='Sector', domain="[('society_id.company_id', '=', company_id)]")
    date_from = fields.Date(default=lambda self: (datetime.now() - timedelta(days=30)).strftime('%Y-%m-%d'))
    date_to = fields.Date(string='Date To', default=fields.Date.context_today)
    invoice_type = fields.Selection(
        string='Invoice Type',
        selection=[
            ('maintenance_charges', 'Utility / Maintenance Charges'),
            ('electricity', 'Electricity'),
            ('society_charges', 'Society / Service Charges'),
        ],
        help='Empty = all collections (utility, electricity and service charges).',
    )

    def print(self):
        return self.env.ref('society_maintenance.action_maintenance_collection_report').report_action(self)
