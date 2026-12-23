from odoo import models, fields, api, _
from odoo.exceptions import ValidationError


class MaintenanceCharges(models.Model):
    _name = 'maintenance.charges'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _description = 'Maintenance Tariff Rules'

    name = fields.Char(required=True, tracking=True)
    file_id = fields.Many2one('file')
    society_id = fields.Many2one('society', 'Society', required=True, domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one('society', 'Phase', required=True, domain="[('is_society', '!=', True)]")
    sector_ids = fields.Many2many('sector')

    date_from = fields.Date(required=True, tracking=True)
    date_to = fields.Date(required=True, tracking=True)
    applicable_from = fields.Selection([
        ('1st_ins', 'First Installment'),
        ('last_ins', 'Last Installment'),
    ], default='last_ins', tracking=True)

    maintenance_charges_line_ids = fields.One2many(
        'maintenance.charges.line', 'maintenance_charges_id', string='Tariff Lines'
    )

    @api.onchange('society_id', 'phase_id')
    def _phase_domain(self):
        return {
            'domain': {
                'phase_id': [('is_society', '!=', True), ('society_id', '=', self.society_id.id)],
                'sector_ids': [('phase_id', '=', self.phase_id.id)],
            }
        }

    @api.model
    def _get_maintenance_charges_product_id(self):
        """Return configured Maintenance / Utility product, falling back to legacy param key or name."""
        params = self.env['ir.config_parameter'].sudo()
        param = params.get_param('society_maintenance.maintenance_product_id') or params.get_param(
            'maintenance_charges.maintenance_product_id'
        )
        product = self.env['product.product'].browse(int(param)) if param else self.env['product.product']
        if product.exists():
            return product
        return self.env['product.product'].search(
            [('name', '=', 'Maintenance Charges'), ('type', '=', 'service')], limit=1
        )

    @api.model
    def _get_society_charges_product_id(self):
        """Return configured Electricity / Service product, falling back to legacy param key or name."""
        params = self.env['ir.config_parameter'].sudo()
        param = params.get_param('society_maintenance.society_product_id') or params.get_param(
            'maintenance_charges.society_product_id'
        )
        product = self.env['product.product'].browse(int(param)) if param else self.env['product.product']
        if product.exists():
            return product
        return self.env['product.product'].search(
            [('name', '=', 'Electricity'), ('type', '=', 'service')], limit=1
        )


class MaintenanceChargesLine(models.Model):
    _name = 'maintenance.charges.line'
    _description = 'Maintenance Tariff Line'

    category_id = fields.Many2one('plot.category', string='Category')
    unit_class_id = fields.Many2one('unit.class', string='Unit Type')
    from_no = fields.Integer(string='From (Marla)')
    to_no = fields.Integer(string='To (Marla)')

    maintenance_charges_id = fields.Many2one('maintenance.charges', ondelete='cascade')
    maintenance_charges_type_id = fields.Many2one('maintenance.charges.type', string='Charge Type')


class MaintenanceChargesHistory(models.Model):
    _name = 'maintenance.charges.history'
    _description = 'Maintenance Charges History'

    date = fields.Date(required=True)
    charge_type = fields.Selection([
        ('utility', 'Utility'),
        ('electricity', 'Electricity'),
    ], default='utility', required=True, index=True)
    amount = fields.Float()
    installment_number = fields.Integer(readonly=False)
    invoice_created = fields.Boolean(default=False)
    invoice_id = fields.Many2one('account.move')
    state = fields.Char(string='Status', readonly=False, related='invoice_id.invoice_way_type')
    file_id = fields.Many2one('file', index=True)

    payment_date = fields.Date('Payment Date', store=True, compute='_payment_date', readonly=False)
    amount_paid = fields.Float('Amount Paid', store=True, compute='_invoice_id_data', readonly=False)
    residual = fields.Float('Amount Due', store=True, compute='_invoice_id_data', readonly=False)
    payment_status = fields.Selection(
        string='Payment', store=True, readonly=False, copy=False, related='invoice_id.payment_state'
    )
    double_check_paid_amount = fields.Boolean(compute='_double_check_paid_amount')

    @api.depends('invoice_created', 'invoice_id', 'amount_paid')
    def _payment_date(self):
        for rec in self:
            if rec.invoice_created and rec.invoice_id:
                payment = rec.env['account.payment'].search([
                    ('state', '=', 'posted'),
                    ('multi_invoice_ids.invoice_id', '=', rec.invoice_id.id),
                ], limit=1, order='id desc')
                rec.payment_date = payment.date if payment else False
            else:
                rec.payment_date = False

    def _invoice_share(self):
        """Return (paid, due) for this history row's charge on its invoice."""
        self.ensure_one()
        invoice = self.invoice_id
        parts = invoice._maintenance_parts_map().get(invoice.id) or []
        if len(parts) <= 1:
            return invoice.amount_total - invoice.amount_residual, invoice.amount_residual
        split = invoice._maintenance_split(parts, 0.0, invoice.amount_total - invoice.amount_residual)
        paid = split.get(self.charge_type, 0.0)
        return paid, dict(parts).get(self.charge_type, self.amount) - paid

    def _double_check_paid_amount(self):
        for rec in self:
            if rec.invoice_id and abs(rec.amount_paid - rec._invoice_share()[0]) > 0.005:
                rec._invoice_id_data()
            rec.double_check_paid_amount = True

    @api.depends('invoice_id', 'invoice_id.amount_residual')
    def _invoice_id_data(self):
        # Recomputed only when the linked invoice changes so imported Excel rows keep imported balances.
        for rec in self:
            if rec.invoice_id:
                rec.amount_paid, rec.residual = rec._invoice_share()
            else:
                rec.amount_paid, rec.residual = 0.0, 0.0

    def unlink(self):
        for rec in self:
            if rec.invoice_created:
                raise ValidationError(_('You cannot delete record when invoice is created!'))
        return super().unlink()
