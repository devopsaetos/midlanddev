from odoo import fields, models


class ResUsersExt(models.Model):
    _inherit = 'res.users'

    maintenance_recovery_agent = fields.Boolean(string='Maintenance Recovery Agent')
