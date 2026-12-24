from odoo import Command, models, fields, api, _
from odoo.exceptions import ValidationError


class DailyMaintenanceBatch(models.Model):
    _name = 'daily.maintenance.batch'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'portal.mixin']
    _description = 'Daily Maintenance Recovery Batch'
    _order = 'date desc, id desc'

    name = fields.Char(
        'Number', required=True, copy=False, readonly=True, index=True,
        default=lambda self: _('New'), tracking=True,
    )
    date = fields.Date('Date', default=fields.Date.context_today, tracking=True)
    company_id = fields.Many2one(
        'res.company', default=lambda self: self.env.company.id, string='Company', tracking=True
    )
    user_id = fields.Many2one(
        'res.users', required=True, string='Collector',
        domain="[('maintenance_recovery_agent', '=', True)]", tracking=True,
    )
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submit', 'Submitted'),
        ('approved', 'Approved'),
    ], string='Status', required=True, readonly=True, copy=False, tracking=True, default='draft')
    maintenance_line_ids = fields.One2many(
        'daily.maintenance.line', 'batch_maintenance_id', string='Recovery Lines', tracking=True
    )
    payment_created = fields.Boolean(string='Approved', default=False, copy=False)
    journal_id = fields.Many2one(
        'account.journal', string='Payment Journal', required=True,
        default=lambda self: self.env['maintenance.charges.payment']._default_maintenance_journal(),
        domain="[('type', 'in', ('cash', 'bank')), ('show_in_maintenance', '=', True)]",
    )
    total_records = fields.Float(string='Line Count', compute='_compute_total_records', store=True)
    total_collected = fields.Monetary(
        string='Total Collected', compute='_compute_total_collected', store=True, currency_field='currency_id'
    )
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')
    account_payment_id = fields.Many2many('account.payment', string='Payments', tracking=True, copy=False)
    payment_approved = fields.Boolean(string='Payment Approved', default=False, copy=False)
    payment_submit = fields.Boolean(string='Payment Submit', default=False, copy=False)

    @api.onchange('name')
    def _onchange_name(self):
        for rec in self:
            if self.env.user.maintenance_recovery_agent and not rec.user_id:
                rec.user_id = self.env.user.id

    def unlink(self):
        is_mgr = self.env.user.has_group('society_maintenance.group_maintenance_manager') or self.env.user.has_group('base.group_erp_manager')
        for rec in self:
            if rec.state != 'draft':
                raise ValidationError(_('You cannot delete a batch that is not in Draft state!'))
            if not is_mgr:
                raise ValidationError(_('Only Maintenance Managers can delete batches!'))
        return super().unlink()

    @api.depends('maintenance_line_ids')
    def _compute_total_records(self):
        for record in self:
            record.total_records = len(record.maintenance_line_ids)

    @api.depends('maintenance_line_ids.paid_amount')
    def _compute_total_collected(self):
        for record in self:
            record.total_collected = sum(record.maintenance_line_ids.mapped('paid_amount'))

    def action_open_select_invoices(self):
        """Open popup wizard to pick unpaid invoices across multiple houses at once."""
        self.ensure_one()
        if self.state != 'draft':
            raise ValidationError(_('You can only pick invoices while the batch is in Draft state.'))
        return {
            'type': 'ir.actions.act_window',
            'name': _('Select Unpaid Invoices for Batch'),
            'res_model': 'select.daily.batch.invoices',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_batch_maintenance_id': self.id},
        }

    def submit_to_manager(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if not rec.maintenance_line_ids:
                raise ValidationError(_('Add at least one house line before submitting to the manager.'))
            if not rec.journal_id:
                raise ValidationError(_('Select a Payment Journal before submitting.'))
            account_payment_record = []
            for line in rec.maintenance_line_ids:
                if not line.paid_amount or line.paid_amount <= 0.0:
                    raise ValidationError(_('Every line must have a Paid Amount > 0 before submitting.'))
                if not line.partner_id:
                    raise ValidationError(_('House %s has no member accounting partner.') % line.house_id.display_name)
                payment_lines = []
                file = line.house_id._get_maintenance_file()
                move_records = self.env['account.move'].search(
                    [('id', 'in', line.invoice_ids.ids)], order='invoice_date, id'
                )
                remaining = line.paid_amount
                for invoice in move_records:
                    if remaining <= 0.0:
                        break
                    payment_amount = min(invoice.amount_residual, remaining)
                    remaining -= payment_amount
                    payment_lines.append(Command.create({
                        'invoice_id': invoice.id,
                        'payment_id': False,
                        'payment_due': invoice.amount_residual,
                        'payment_amount': payment_amount,
                    }))
                memo_target = file.name if file else line.house_id.name
                payment = self.env['account.payment'].sudo().create({
                    'date': line.payment_date or rec.date or fields.Date.context_today(rec),
                    'payment_type': 'inbound',
                    'partner_type': 'customer',
                    'payment_category': 'multi_inv_payment',
                    'partner_id': line.partner_id.id,
                    'file_id': file.id,
                    'amount': line.paid_amount,
                    'journal_id': rec.journal_id.id,
                    'company_id': rec.company_id.id or rec.env.company.id,
                    'currency_id': (rec.company_id or rec.env.company).currency_id.id,
                    'memo': 'Received Maintenance Charges For %s' % memo_target,
                    'multi_invoice_ids': payment_lines,
                })
                line.payment_id = payment.id
                account_payment_record.append(payment.id)
            rec.write({
                'account_payment_id': [Command.set(account_payment_record)],
                'state': 'submit',
                'payment_approved': True,
                'payment_submit': True,
            })

    def set_to_draft(self):
        for rec in self:
            if rec.state == 'approved':
                raise ValidationError(_('Approved batches cannot be reset to Draft.'))
            draft_payments = rec.account_payment_id.filtered(lambda p: p.state == 'draft')
            rec.maintenance_line_ids.write({'payment_id': False})
            draft_payments.unlink()
            rec.write({
                'state': 'draft',
                'payment_submit': False,
                'payment_approved': False,
                'account_payment_id': [Command.clear()],
            })

    def approved(self):
        for rec in self:
            if rec.state != 'submit':
                raise ValidationError(_('Submit batch first before approval!'))
            for payment_id in rec.account_payment_id:
                payment_id.post()
                payment_id._maintenance_reconcile_invoices()
            rec.write({
                'state': 'approved',
                'payment_created': True,
            })

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', _('New')) == _('New'):
                prefix = 'MNT/REC/'
                if vals.get('journal_id'):
                    journal_code = self.env['account.journal'].sudo().browse(vals['journal_id']).code
                    if journal_code == 'MC':
                        prefix = 'MNT/CSH/'
                    elif journal_code == 'HBM-M':
                        prefix = 'MNT/HBM/'
                if vals.get('date'):
                    date_obj = fields.Date.from_string(vals['date'])
                    seq = self.env['ir.sequence'].next_by_code('daily.maintenance.batch.sequence') or ''
                    tail = seq.rsplit('/', 1)[-1] if '/' in seq else seq
                    vals['name'] = '%s%s/%s' % (prefix, date_obj.strftime('%d/%b/%Y').upper(), tail)
                else:
                    raise ValidationError(_('Date must be provided for creating a batch.'))
        return super().create(vals_list)

    def account_payment_created(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Payments'),
            'view_mode': 'list,form',
            'target': 'current',
            'res_model': 'account.payment',
            'domain': [('id', 'in', self.account_payment_id.ids)],
        }


class DailyMaintenanceLines(models.Model):
    _name = 'daily.maintenance.line'
    _description = 'Daily Maintenance Recovery Line'

    unit_class_id = fields.Many2one('unit.class', default=lambda self: self._default_unit_class())
    house_id = fields.Many2one('plot.inventory', string='House', required=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company.id, string='Company')
    sector_id = fields.Many2one('sector', string='Sector', related='house_id.sector_id')
    street_id = fields.Many2one('street', string='Street', related='house_id.street_id')
    category_id = fields.Many2one('plot.category', string='Category', related='house_id.category_id')
    batch_maintenance_id = fields.Many2one('daily.maintenance.batch', string='Batch', ondelete='cascade')
    due_amount = fields.Float(string='Due Amount', compute='_compute_amounts', store=True)
    paid_amount = fields.Float(string='Paid Amount')
    balance = fields.Float(string='Balance', compute='_compute_amounts', store=True)
    journal_id = fields.Many2one('account.journal', string='Journal')
    sequence = fields.Integer(string='Sr.No', default=1)
    discount = fields.Float(string='Discount %')
    payment_id = fields.Many2one('account.payment', string='Payment', copy=False)
    partner_id = fields.Many2one('res.partner', string='Member', compute='_compute_partner')
    invoice_ids = fields.Many2many('account.move', string='Invoices')
    is_inv_select = fields.Boolean(compute='_compute_inv_select')
    product_id = fields.Many2one('product.product', string='Charge Type')
    payment_date = fields.Date(default=fields.Date.context_today)

    @api.depends('invoice_ids')
    def _compute_inv_select(self):
        for rec in self:
            rec.is_inv_select = bool(rec.invoice_ids)

    @api.constrains('paid_amount', 'due_amount')
    def _constrains_paid_amount(self):
        for rec in self:
            if rec.paid_amount <= 0.0:
                raise ValidationError(_('Please enter Paid Amount as it cannot be 0.0'))
            if rec.due_amount and rec.paid_amount > rec.due_amount:
                raise ValidationError(_('Paid Amount cannot be greater than total amount due of invoices'))

    def _default_unit_class(self):
        house = self.env['unit.class'].search([('name', '=', 'House')], limit=1)
        return house.id if house else False

    @api.onchange('unit_class_id')
    def _domain_house(self):
        for rec in self:
            if rec.unit_class_id:
                return {'domain': {'house_id': [('unit_class_id', '=', rec.unit_class_id.id)]}}

    def unlink(self):
        for rec in self:
            if rec.batch_maintenance_id and rec.batch_maintenance_id.state != 'draft':
                raise ValidationError(_('You cannot delete a line once the batch is submitted or approved!'))
        invoices = self.mapped('invoice_ids')
        res = super().unlink()
        invoices.filtered('is_maintenance_batch').write({'is_maintenance_batch': False})
        return res

    @api.onchange('house_id', 'product_id', 'partner_id')
    def _invoices_domain(self):
        for rec in self:
            file = rec.house_id._get_maintenance_file() if rec.house_id else self.env['file']
            if not (rec.partner_id and rec.house_id and file):
                continue
            domain = [
                ('partner_id', '=', rec.partner_id.id),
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

    @api.onchange('sector_id')
    def _product_domain(self):
        return {
            'domain': {
                'product_id': [
                    ('id', 'in', self.env['maintenance.charges.type.lines'].sudo().search([]).mapped('product_id.id'))
                ],
            }
        }

    @api.onchange('invoice_ids', 'paid_amount', 'due_amount')
    def _validation_invoices(self):
        for rec in self:
            if rec.invoice_ids and rec.paid_amount and rec.due_amount < rec.paid_amount:
                raise ValidationError(_('Paid Amount cannot be greater than total amount due of invoices'))

    def _sync_maintenance_batch_flag(self, before=None):
        selected = self.mapped('invoice_ids')
        selected.filtered(lambda m: not m.is_maintenance_batch).write({'is_maintenance_batch': True})
        if before:
            (before - selected).filtered('is_maintenance_batch').write({'is_maintenance_batch': False})

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._sync_maintenance_batch_flag()
        return lines

    def write(self, vals):
        before = self.mapped('invoice_ids') if 'invoice_ids' in vals else None
        res = super().write(vals)
        if before is not None:
            self._sync_maintenance_batch_flag(before)
        return res

    @api.depends('invoice_ids', 'invoice_ids.amount_residual_signed', 'paid_amount', 'batch_maintenance_id.state')
    def _compute_amounts(self):
        for record in self:
            if record.batch_maintenance_id.state in ('submit', 'approved'):
                # Keep the due amount as submitted: posting the payment lowers the
                # invoice residual, and the paid amount must not be deducted twice.
                record.due_amount = record.due_amount
                record.balance = record.due_amount - record.paid_amount
            elif record.invoice_ids:
                record.due_amount = sum(record.invoice_ids.mapped('amount_residual_signed'))
                record.balance = record.due_amount - record.paid_amount
            else:
                record.due_amount = 0.0
                record.balance = 0.0

    def print_receipt(self):
        payments = self.mapped('payment_id')
        if not payments:
            raise ValidationError(_('This line has no payment yet: submit the batch first.'))
        return self.env.ref('society_maintenance.action_maintenance_payment_receipt').report_action(payments)

    @api.depends('house_id')
    def _compute_partner(self):
        for rec in self:
            file = rec.house_id._get_maintenance_file() if rec.house_id else False
            rec.partner_id = file.membership_id.partner_id.id if file else False
