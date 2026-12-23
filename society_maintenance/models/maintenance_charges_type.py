from odoo import fields, models, api, _
from odoo.exceptions import ValidationError


class MaintenanceChargesType(models.Model):
    _name = 'maintenance.charges.type'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _description = 'Maintenance Charges Type'

    name = fields.Char(required=True, tracking=True)
    society_id = fields.Many2one('society', 'Society', required=True, domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one('society', 'Phase', required=True, domain="[('is_society', '!=', True)]")
    sector_ids = fields.Many2many('sector')

    date_from = fields.Date(required=True, tracking=True)
    date_to = fields.Date(required=True, tracking=True)
    unit_type = fields.Selection([
        ('marla', 'Marla'),
        ('sq_feet', 'Sq. Feet'),
    ], default='marla', tracking=True)

    maintenance_charges_type_line_ids = fields.One2many(
        'maintenance.charges.type.lines', 'maintenance_charges_type_id', string='Charge Lines'
    )

    @api.onchange('society_id', 'phase_id')
    def _phase_domain(self):
        return {
            'domain': {
                'phase_id': [('is_society', '!=', True), ('society_id', '=', self.society_id.id)],
                'sector_ids': [('phase_id', '=', self.phase_id.id)],
            }
        }


class MaintenanceChargesTypeLine(models.Model):
    _name = 'maintenance.charges.type.lines'
    _description = 'Maintenance Charges Type Lines'

    product_id = fields.Many2one(
        'product.product', required=True,
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
    )
    basis_on = fields.Selection([
        ('fix', 'Fix'),
        ('percentage', 'Percentage'),
    ], default='fix')
    value = fields.Float()
    amount = fields.Float(required=True)

    maintenance_charges_type_id = fields.Many2one('maintenance.charges.type', ondelete='cascade')

    @api.constrains('amount')
    def _check_amount(self):
        for rec in self:
            if rec.amount <= 0:
                raise ValidationError(
                    _('Amount must be greater than 0 for charge type line "%s".') % rec.product_id.display_name
                )
