import json
from dateutil.relativedelta import relativedelta
from odoo import Command, models, fields, api, _
from odoo.exceptions import ValidationError


class MaintenanceChargesPayment(models.Model):
    _name = 'maintenance.charges.payment'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _description = 'Maintenance Counter Payment'

    name = fields.Char(
        required=True, copy=False, readonly=True, index=True,
        default=lambda self: _('New'), tracking=True,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('in_payment', 'In Payment'),
        ('paid', 'Paid'),
    ], default='draft', tracking=True)
    file_id = fields.Many2one('file', string='House / File')
    unit_class_id = fields.Many2one('unit.class', default=lambda self: self._default_unit_class())
    inventory_id = fields.Many2one('plot.inventory', string='Plot / House')
    sector_id = fields.Many2one('sector', related='inventory_id.sector_id', store=True)
    membership_id = fields.Many2one('res.member', related='file_id.membership_id')
    category_id = fields.Many2one('plot.category', string='Category', related='inventory_id.category_id')
    size_id = fields.Many2one('unit.size', 'Size', related='inventory_id.size_id')
    unit_category_type_id = fields.Many2one('unit.category.type', related='inventory_id.unit_category_type_id')
    date = fields.Date(tracking=True, default=fields.Date.context_today)
    product_id = fields.Many2one('product.product', string='Charge Type')

    journal_id = fields.Many2one(
        'account.journal', 'Payment Journal',
        default=lambda self: self._default_maintenance_journal(),
        domain="[('type', 'in', ('cash', 'bank')), ('show_in_maintenance', '=', True)]",
        tracking=True,
    )
    mode_of_payments = fields.Selection([
        ('cash', 'Cash'),
        ('cheque', 'Cheque'),
        ('payorder', 'Pay Order'),
        ('online', 'Online'),
    ], default='cash', tracking=True)
    remarks = fields.Char()
    payment_ref = fields.Char(readonly=True, copy=False)
    from_app = fields.Boolean()
    maintenance_recovery_agent_id = fields.Many2one(
        'res.users', string='Recovery Agent', domain="[('maintenance_recovery_agent', '=', True)]"
    )

    invoice_ids = fields.Many2many('account.move', string='Unpaid Invoices')
    is_advance_payment = fields.Boolean(default=False, string='Advance Multi-Month Payment')
    payment_id = fields.Many2one('account.payment', readonly=True, copy=False)
    maintenance_advance_payment_ids = fields.One2many(
        'maintenance.advance.payment.lines', 'maintenance_charges_payment_id', string='Advance Periods'
    )

    @api.onchange('name')
    def _onchange_name(self):
        for rec in self:
            if self.env.user.maintenance_recovery_agent:
                rec.maintenance_recovery_agent_id = self.env.user.id

    def _default_unit_class(self):
        house = self.env['unit.class'].search([('name', '=', 'House')], limit=1)
        return house.id if house else False

    def _default_maintenance_journal(self):
        journal = self.env.company.maintenance_payment_journal_id
        if journal and journal.type in ('cash', 'bank'):
            return journal
        return self.env['account.journal'].search([
            ('type', 'in', ('cash', 'bank')),
            ('show_in_maintenance', '=', True),
            ('company_id', '=', self.env.company.id),
        ], limit=1)

    @api.onchange('sector_id')
    def _product_domain(self):
        return {
            'domain': {
                'product_id': [
                    ('id', 'in', self.env['maintenance.charges.type.lines'].sudo().search([]).mapped('product_id.id'))
                ],
            }
        }

    @api.onchange('unit_class_id')
    def _domain_inventory(self):
        for rec in self:
            if rec.unit_class_id:
                return {'domain': {'inventory_id': [('unit_class_id', '=', rec.unit_class_id.id)]}}

    @api.onchange('inventory_id', 'product_id', 'membership_id')
    def _invoices_domain(self):
        for rec in self:
            file = self.env['file']
            if rec.inventory_id:
                file = rec.inventory_id._get_maintenance_file()
                rec.file_id = file.id
            if not (rec.membership_id and rec.inventory_id and file):
                continue
            domain = [
                ('partner_id', '=', rec.membership_id.partner_id.id),
                ('file_ids', '=', file.id),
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
            return {'domain': {'invoice_ids': domain}}

    def _sync_maintenance_batch_flag(self, before=None):
        selected = self.mapped('invoice_ids')
        selected.filtered(lambda m: not m.is_maintenance_batch).write({'is_maintenance_batch': True})
        if before:
            (before - selected).filtered('is_maintenance_batch').write({'is_maintenance_batch': False})

    def receive_payment(self):
        charges_model = self.env['maintenance.charges']
        maintenance_product = charges_model._get_maintenance_charges_product_id()
        society_product = charges_model._get_society_charges_product_id()
        for rec in self:
            pay_date = rec.date or fields.Date.context_today(rec)
            if not rec.journal_id:
                raise ValidationError(_('Select a Payment Journal first.'))
            if not rec.membership_id.partner_id:
                raise ValidationError(_('Selected house has no member accounting partner.'))

            if not rec.is_advance_payment:
                if not rec.invoice_ids:
                    raise ValidationError(_('Please select invoices.'))
                invoices = []
                total_amount = 0.0
                for invoice in rec.invoice_ids:
                    total_amount += invoice.amount_residual
                    invoices.append(Command.create({
                        'invoice_id': invoice.id,
                        'payment_id': False,
                        'payment_due': invoice.amount_residual,
                        'payment_amount': invoice.amount_residual,
                    }))
                payment = self.env['account.payment'].create({
                    'date': pay_date,
                    'payment_type': 'inbound',
                    'partner_type': 'customer',
                    'payment_category': 'multi_inv_payment',
                    'partner_id': rec.membership_id.partner_id.id,
                    'file_id': rec.file_id.id,
                    'amount': total_amount,
                    'journal_id': rec.journal_id.id,
                    'company_id': rec.env.company.id,
                    'currency_id': rec.env.company.currency_id.id,
                    'memo': rec.remarks,
                    'multi_invoice_ids': invoices,
                })
                payment.post()
                payment._maintenance_reconcile_invoices(rec.invoice_ids)
                rec.payment_ref = payment.name
                rec.payment_id = payment.id
                rec.state = 'paid' if not any(rec.invoice_ids.mapped('amount_residual')) else 'in_payment'
            else:
                if not rec.maintenance_advance_payment_ids:
                    raise ValidationError(_('Add at least one Advance Payment period line.'))
                if not rec.product_id or rec.product_id.id not in (maintenance_product.id, society_product.id):
                    raise ValidationError(_('Select the Maintenance or Electricity/Service Charge Type for advance payment.'))
                if not rec.env.company.account_journal_id:
                    raise ValidationError(_(
                        'No invoicing journal is configured for company %s. '
                        'Please set Settings > Maintenance Invoice Journal first.'
                    ) % rec.env.company.name)

                multi_invoices = []
                linked_invoices = self.env['account.move']
                total_advance_amount = 0.0
                for line in rec.maintenance_advance_payment_ids:
                    if not (line.from_date and line.to_date) or line.to_date < line.from_date:
                        raise ValidationError(_('Enter valid From Date and To Date on advance payment lines.'))
                    total_advance_amount += line.net_amount
                    total_invoices = ((line.to_date.year - line.from_date.year) * 12 + line.to_date.month - line.from_date.month) + 1
                    start_date = line.from_date

                    for _idx in range(total_invoices):
                        last_hist = rec.file_id.maintenance_history_ids.sorted(lambda h: h.installment_number)[-1:]
                        installment_number = (last_hist.installment_number or 0) + 1 if last_hist else 1

                        matching_hist = rec.file_id.maintenance_history_ids.filtered(
                            lambda l: l.date and l.date.month == start_date.month and l.date.year == start_date.year
                            and l.payment_status != 'paid' and l.residual > 0.0 and l.invoice_id
                        )[:1]
                        if matching_hist:
                            inv = matching_hist.invoice_id
                            linked_invoices |= inv
                            disc = (
                                line.discount_amount / total_invoices
                                if line.discount_amount and line.discount_type == 'fixed_amount'
                                else (inv.amount_residual / 100.0 * line.discount_amount if line.discount_amount and line.discount_type == 'percentage' else 0.0)
                            )
                            multi_invoices.append(Command.create({
                                'invoice_id': inv.id,
                                'payment_id': False,
                                'payment_due': inv.amount_residual,
                                'payment_amount': max(inv.amount_residual - disc, 0.0),
                                'discount_amount': disc,
                                'writeoff_account_id': self.env.company.discount_allowed_account_id.id if line.discount_amount else False,
                            }))
                        else:
                            line_vals = {
                                'product_id': rec.product_id.id,
                                'name': '%s (%s)' % (rec.product_id.name, start_date.strftime('%b %Y')),
                                'price_unit': line.amount / total_invoices,
                                'tax_ids': [(6, 0, [])],
                            }
                            income_acc = (
                                rec.product_id.property_account_income_id
                                or rec.product_id.categ_id.property_account_income_categ_id
                                or rec.env.company.account_journal_id.default_account_id
                            )
                            if income_acc:
                                line_vals['account_id'] = income_acc.id
                            inv_line_vals = [(0, 0, line_vals)]
                            inv = self.env['account.move'].with_company(rec.env.company).create({
                                'partner_id': rec.membership_id.partner_id.id,
                                'move_type': 'out_invoice',
                                'invoice_date': start_date,
                                'journal_id': rec.env.company.account_journal_id.id,
                                'invoice_line_ids': inv_line_vals,
                                'property_invoice_type': 'maintenance_charges' if rec.product_id.id == maintenance_product.id else 'society_charges',
                            })
                            inv.file_ids = rec.file_id.id
                            inv.action_post()
                            linked_invoices |= inv
                            disc = (
                                line.discount_amount / total_invoices
                                if line.discount_amount and line.discount_type == 'fixed_amount'
                                else (inv.amount_residual / 100.0 * line.discount_amount if line.discount_amount and line.discount_type == 'percentage' else 0.0)
                            )
                            multi_invoices.append(Command.create({
                                'invoice_id': inv.id,
                                'payment_id': False,
                                'payment_due': inv.amount_residual,
                                'payment_amount': max(inv.amount_residual - disc, 0.0),
                                'discount_amount': disc,
                                'writeoff_account_id': self.env.company.discount_allowed_account_id.id if line.discount_amount else False,
                            }))
                            self.env['maintenance.charges.history'].create({
                                'date': start_date,
                                'charge_type': 'utility' if rec.product_id.id == maintenance_product.id else 'electricity',
                                'installment_number': installment_number,
                                'amount': inv.amount_total,
                                'invoice_created': True,
                                'invoice_id': inv.id,
                                'file_id': rec.file_id.id,
                            })
                        start_date = start_date + relativedelta(months=1)

                payment = self.env['account.payment'].create({
                    'date': pay_date,
                    'payment_type': 'inbound',
                    'partner_type': 'customer',
                    'payment_category': 'multi_inv_payment',
                    'partner_id': rec.membership_id.partner_id.id,
                    'file_id': rec.file_id.id,
                    'amount': total_advance_amount,
                    'journal_id': rec.journal_id.id,
                    'company_id': rec.env.company.id,
                    'currency_id': rec.env.company.currency_id.id,
                    'memo': rec.remarks,
                    'multi_invoice_ids': multi_invoices,
                })
                payment.post()
                payment._maintenance_reconcile_invoices(linked_invoices)
                rec.write({
                    'payment_ref': payment.name,
                    'payment_id': payment.id,
                    'state': 'paid',
                    'invoice_ids': [Command.link(i.id) for i in linked_invoices],
                })

    # ------------------------------------------------------------------ Mobile App RPC APIs
    @api.model
    def receive_payment_from_app(self, **kwargs):
        app_invoices = [rec['invoice_id'] for rec in kwargs['invoice_ids']]
        maintenance_invoices = self.env['account.move'].sudo().browse(app_invoices)
        if not maintenance_invoices:
            raise ValidationError(_('No Invoices found against this plot/file.'))

        maintenance_journal = self._default_maintenance_journal()
        if not maintenance_journal:
            raise ValidationError(_(
                'No maintenance payment journal is configured for company %s. '
                'Please configure a Cash/Bank journal with "Show in Maintenance" enabled.'
            ) % self.env.company.name)

        amount_residual = -1
        for rec in kwargs['invoice_ids']:
            inv = self.env['account.move'].sudo().browse(rec['invoice_id'])
            file = self.env['file'].sudo().browse(rec['file_id'])
            if inv.file_ids == file:
                maintenance_payment = self.create({
                    'from_app': True,
                    'file_id': file.id,
                    'inventory_id': file.inventory_id.id,
                    'membership_id': file.membership_id.id,
                    'category_id': file.category_id.id,
                    'unit_category_type_id': file.unit_category_type_id.id,
                    'unit_class_id': file.unit_class_id.id,
                    'size_id': file.size_id.id,
                    'date': fields.Date.today(),
                    'journal_id': maintenance_journal.id,
                    'mode_of_payments': 'cash',
                    'remarks': 'Payment Created From Maintenance App',
                    'maintenance_recovery_agent_id': rec.get('uid', False),
                    'invoice_ids': inv.ids,
                })
                payment = self.env['account.payment'].sudo().create({
                    'date': fields.Date.today(),
                    'payment_type': 'inbound',
                    'partner_type': 'customer',
                    'payment_category': 'multi_inv_payment',
                    'partner_id': maintenance_payment.membership_id.partner_id.id,
                    'file_id': file.id,
                    'amount': rec['payment_amount'],
                    'journal_id': maintenance_payment.journal_id.id,
                    'company_id': self.env.company.id,
                    'currency_id': self.env.company.currency_id.id,
                    'memo': maintenance_payment.remarks,
                    'multi_invoice_ids': [Command.create({
                        'invoice_id': inv.id,
                        'payment_id': False,
                        'payment_due': inv.amount_residual,
                        'payment_amount': rec['payment_amount'],
                    })],
                })
                payment.post()
                payment._maintenance_reconcile_invoices(inv)
                maintenance_payment.write({
                    'payment_ref': payment.name,
                    'payment_id': payment.id,
                })
                amount_residual = sum(maintenance_payment.invoice_ids.mapped('amount_residual_signed'))
                maintenance_payment.state = 'paid' if amount_residual == 0 else 'in_payment'

        if amount_residual < 0:
            return json.dumps({'error': 'Amount Not Paid', 'status': 400})
        return json.dumps({'Success': 'Amount Successfully Paid', 'status': 200})

    @api.model
    def get_recent_records(self, **kwargs):
        recent_payments = self.env['maintenance.charges.payment'].search(
            [('state', '!=', 'draft')], limit=4, order='create_date desc'
        )
        data = []
        for rec in recent_payments:
            payment = rec.payment_id or self.env['account.payment'].search([('name', '=', rec.payment_ref)], limit=1)
            if payment:
                data.append({
                    'name': rec.name,
                    'date': str(payment.date),
                    'amount': payment.amount,
                    'payment_ref': payment.name,
                })
        if data:
            return json.dumps(data)
        return json.dumps({'error': 'No record found', 'status': 400})

    @api.model
    def get_today_maintenance_payments(self, **kwargs):
        user = kwargs['uid']
        today = fields.Date.today()
        payments_today = self.env['maintenance.charges.payment'].search([
            ('state', '!=', 'draft'),
            ('date', '=', today),
            ('maintenance_recovery_agent_id', '=', user),
        ])
        amount = 0.0
        for rec in payments_today:
            payment = rec.payment_id or self.env['account.payment'].search(
                [('name', '=', rec.payment_ref), ('date', '=', today)], limit=1
            )
            if payment:
                amount += payment.amount
        return json.dumps(amount)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('maintenance.charges.payment') or _('New')
        records = super().create(vals_list)
        records._sync_maintenance_batch_flag()
        return records

    def write(self, vals):
        before = self.mapped('invoice_ids') if 'invoice_ids' in vals else None
        res = super().write(vals)
        if before is not None:
            self._sync_maintenance_batch_flag(before)
        return res

    def unlink(self):
        is_mgr = self.env.user.has_group('society_maintenance.group_maintenance_manager') or self.env.user.has_group('base.group_erp_manager')
        for rec in self:
            if rec.state == 'draft' and not is_mgr:
                raise ValidationError(_('Only Maintenance Managers can delete payment drafts.'))
            if rec.state != 'draft':
                raise ValidationError(_('You cannot delete record when payment is received!'))
        invoices = self.mapped('invoice_ids')
        res = super().unlink()
        invoices.filtered('is_maintenance_batch').write({'is_maintenance_batch': False})
        return res

    def print_receipt(self):
        payments = self.mapped('payment_id')
        if not payments:
            raise ValidationError(_('Receive the payment first: there is no payment to print a receipt for.'))
        return self.env.ref('society_maintenance.action_maintenance_payment_receipt').report_action(payments)

    def payment_receipt(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Payment'),
            'view_mode': 'list,form',
            'target': 'current',
            'res_model': 'account.payment',
            'domain': [('id', 'in', self.payment_id.ids)],
        }


class MaintenanceAdvancePaymentLines(models.Model):
    _name = 'maintenance.advance.payment.lines'
    _description = 'Maintenance Advance Payment Lines'

    maintenance_charges_payment_id = fields.Many2one('maintenance.charges.payment', ondelete='cascade')
    from_date = fields.Date()
    to_date = fields.Date()
    amount = fields.Float()
    discount_type = fields.Selection([
        ('percentage', 'Percentage'),
        ('fixed_amount', 'Fixed Amount'),
    ])
    discount_amount = fields.Float()
    net_amount = fields.Float(compute='_compute_net_amount')

    @api.depends('discount_type', 'discount_amount', 'amount')
    def _compute_net_amount(self):
        for rec in self:
            if rec.amount and rec.discount_type == 'percentage' and rec.discount_amount:
                rec.net_amount = rec.amount / 100.0 * (100.0 - rec.discount_amount)
            elif rec.amount and rec.discount_type == 'fixed_amount' and rec.discount_amount:
                rec.net_amount = rec.amount - rec.discount_amount
            else:
                rec.net_amount = rec.amount

    def unlink(self):
        is_mgr = self.env.user.has_group('society_maintenance.group_maintenance_manager') or self.env.user.has_group('base.group_erp_manager')
        for rec in self:
            if rec.maintenance_charges_payment_id.state == 'draft' and not is_mgr:
                raise ValidationError(_('Only Maintenance Managers can delete advance payment lines.'))
            if rec.maintenance_charges_payment_id.state != 'draft':
                raise ValidationError(_('You cannot delete record when payment is received!'))
        return super().unlink()
