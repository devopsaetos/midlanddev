from odoo import fields, models


class ResCompanyExt(models.Model):
    _inherit = 'res.company'

    maintenance_payment_journal_id = fields.Many2one('account.journal', string='Maintenance Journal')
