from odoo import Command, models, fields, api, _
from odoo.exceptions import UserError


class SelectDailyBatchInvoices(models.TransientModel):
    _name = 'select.daily.batch.invoices'
    _description = 'Select Unpaid Invoices for Daily Batch'

    batch_maintenance_id = fields.Many2one('daily.maintenance.batch', required=True)
    sector_id = fields.Many2one('sector', string='Sector (Optional)')
    house_ids = fields.Many2many('plot.inventory', string='Houses', required=True)
    product_id = fields.Many2one(
        'product.product', string='Charge Type (Optional)', domain=lambda self: self._product_domain()
    )
    line_ids = fields.One2many('select.daily.batch.invoice.lines', 'batch_invoice_id', string='Unpaid Invoices')

    @api.model
    def _product_domain(self):
        return [('id', 'in', self.env['maintenance.charges.type.lines'].sudo().search([]).mapped('product_id.id'))]

    @api.onchange('sector_id')
    def _onchange_sector(self):
        if self.sector_id:
            return {'domain': {'house_ids': [('sector_id', '=', self.sector_id.id)]}}
        return {'domain': {'house_ids': []}}

    @api.onchange('house_ids', 'product_id')
    def search_invoices(self):
        for rec in self:
            rec.line_ids = [Command.clear()]
            if not rec.house_ids:
                continue
            files = self.env['file']
            for house in rec.house_ids:
                files |= house._get_maintenance_file()
            if not files:
                continue
            partners = files.mapped('membership_id.partner_id')
            domain = [
                ('file_ids', 'in', files.ids),
                ('partner_id', 'in', partners.ids),
                ('state', '=', 'posted'),
                ('payment_state', 'in', ('not_paid', 'partial')),
                ('amount_residual_signed', '>', 0.0),
                ('is_maintenance_batch', '=', False),
            ]
            if rec.product_id:
                charges_model = self.env['maintenance.charges']
                maint_prod = charges_model._get_maintenance_charges_product_id()
                soc_prod = charges_model._get_society_charges_product_id()
                if rec.product_id.id == maint_prod.id or rec.product_id.name == 'Maintenance Charges':
                    domain.append(('property_invoice_type', '=', 'maintenance_charges'))
                elif rec.product_id.id == soc_prod.id or rec.product_id.name in ('Electricity', 'Service Charges'):
                    domain.append(('property_invoice_type', '=', 'society_charges'))
                else:
                    domain.append(('property_invoice_type', 'in', ('maintenance_charges', 'society_charges')))
            else:
                domain.append(('property_invoice_type', 'in', ('maintenance_charges', 'society_charges')))

            moves = self.env['account.move'].search(domain, order='invoice_date, id')
            rec.line_ids = [
                Command.create({
                    'invoice_id': move.id,
                    'house_id': (move.file_ids[:1].inventory_id.id or False),
                    'partner_id': move.partner_id.id,
                    'invoice_date': move.invoice_date,
                    'amount_residual': move.amount_residual_signed,
                    'is_select': True,
                })
                for move in moves
            ]

    def action_select_all(self):
        self.line_ids.write({'is_select': True})
        return self._reopen_wizard()

    def action_deselect_all(self):
        self.line_ids.write({'is_select': False})
        return self._reopen_wizard()

    def _reopen_wizard(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def confirm_lines(self):
        self.ensure_one()
        selected = self.line_ids.filtered(lambda l: l.is_select and l.invoice_id)
        if not selected:
            raise UserError(_('Select at least one unpaid invoice before clicking Confirm.'))

        batch = self.batch_maintenance_id
        if batch.state != 'draft':
            raise UserError(_('Lines can only be added when the batch is in Draft state.'))

        by_house = {}
        for line in selected:
            house = line.house_id or line.invoice_id.file_ids[:1].inventory_id
            if not house:
                continue
            by_house.setdefault(house, self.env['account.move'])
            by_house[house] |= line.invoice_id

        existing_by_house = {l.house_id: l for l in batch.maintenance_line_ids}
        seq = len(batch.maintenance_line_ids) + 1
        for house, invoices in by_house.items():
            if house in existing_by_house:
                existing_line = existing_by_house[house]
                combined = existing_line.invoice_ids | invoices
                existing_line.write({
                    'invoice_ids': [Command.set(combined.ids)],
                    'paid_amount': sum(combined.mapped('amount_residual_signed')),
                })
            else:
                self.env['daily.maintenance.line'].create({
                    'batch_maintenance_id': batch.id,
                    'sequence': seq,
                    'unit_class_id': house.unit_class_id.id,
                    'house_id': house.id,
                    'product_id': self.product_id.id,
                    'invoice_ids': [Command.set(invoices.ids)],
                    'paid_amount': sum(invoices.mapped('amount_residual_signed')),
                    'payment_date': batch.date or fields.Date.context_today(self),
                })
                seq += 1
        return {'type': 'ir.actions.act_window_close'}


class SelectDailyBatchInvoiceLines(models.TransientModel):
    _name = 'select.daily.batch.invoice.lines'
    _description = 'Select Daily Batch Invoice Lines'

    batch_invoice_id = fields.Many2one('select.daily.batch.invoices', ondelete='cascade')
    is_select = fields.Boolean(default=True, string='Select')
    house_id = fields.Many2one('plot.inventory', string='House', readonly=True)
    partner_id = fields.Many2one('res.partner', string='Member', readonly=True)
    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True)
    invoice_date = fields.Date(string='Bill Month / Date', readonly=True)
    amount_residual = fields.Float(string='Amount Due', readonly=True)
