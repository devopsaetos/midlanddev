import base64
from dateutil.relativedelta import relativedelta
from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from .file_ext import METER_PHASES

DEFAULT_BANK = 'ALLIED BANK LIMITED A/C: 0010046647830014 BRANCH CODE: 0988 (MIDLAND DEVELOPERS PVT LTD)'
DEFAULT_NOTE = (
    'In case of online payment please use the above bank account and share the '
    'payment screenshot on WhatsApp, or submit the receipt at the society office.'
)


BILL_TYPES = [
    ('utility', 'Utility / Maintenance'),
    ('electricity', 'Electricity'),
    ('combined', 'Utility + Electricity (old)'),
]


class MaintenanceBill(models.Model):
    """One monthly bill per house/client: Utility or Electricity (plus legacy combined) + arrears.
    Generated in Draft at start of month (or via wizard/Excel), then posted to create invoices
    and maintenance ledger history rows."""
    _name = 'maintenance.bill'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _description = 'Maintenance Monthly Bill'
    _order = 'bill_month desc, society_id, unit_number, id'

    name = fields.Char(default=lambda self: _('New'), readonly=True, copy=False, index=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, tracking=True, copy=False)

    bill_type = fields.Selection(
        BILL_TYPES, string='Bill Type', required=True, index=True, tracking=True,
        default=lambda self: self.env.context.get('default_bill_type') or 'utility',
    )
    file_id = fields.Many2one('file', string='House / File', index=True, tracking=True)
    partner_id = fields.Many2one('res.partner', related='file_id.membership_id.partner_id', store=True)
    member_name = fields.Char(related='file_id.membership_id.name', string='Member')
    unit_number = fields.Char(related='file_id.unit_number', store=True, string='Plot / House')
    society_id = fields.Many2one('society', string='Society', domain="[('is_society', '=', True)]", store=True)
    phase_id = fields.Many2one(
        'society', string='Phase',
        domain="[('is_society', '!=', True), ('society_id', '=', society_id)]",
        store=True,
    )
    sector_id = fields.Many2one(
        'sector', string='Sector',
        domain="[('society_id', '=', society_id), ('phase_id', '=', phase_id)]",
        store=True,
    )
    journal_id = fields.Many2one(
        'account.journal', required=True, domain="[('type', '=', 'sale')]",
        default=lambda self: self._default_journal_id(),
    )
    company_id = fields.Many2one('res.company', related='journal_id.company_id', store=True)
    currency_id = fields.Many2one('res.currency', related='company_id.currency_id')

    bill_month = fields.Date(
        required=True, tracking=True, help='First day of the billed month.',
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    issue_date = fields.Date(default=fields.Date.context_today)
    due_date = fields.Date(
        required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1) + relativedelta(days=9),
    )

    maintenance_charges_type_id = fields.Many2one(
        'maintenance.charges.type', string='Charge Type', tracking=True,
        help='Maintenance Charges type of the house (by size), e.g. 5 Marla.',
    )
    utility_product_id = fields.Many2one(
        'product.product',
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
        default=lambda self: self.env['maintenance.charges']._get_maintenance_charges_product_id(),
    )
    utility_amount = fields.Monetary(string='Utility Charges', tracking=True)

    electricity_product_id = fields.Many2one(
        'product.product',
        domain="[('type', '=', 'service'), ('is_maintenance_product', '=', True)]",
        default=lambda self: self.env['maintenance.charges']._get_society_charges_product_id(),
    )
    meter_no = fields.Char()
    meter_phase = fields.Selection(METER_PHASES, string='Meter Phase', tracking=True)
    previous_reading = fields.Float(digits=(16, 0))
    current_reading = fields.Float(digits=(16, 0), tracking=True)
    units = fields.Float(compute='_compute_amounts', store=True, digits=(16, 0))
    unit_rate = fields.Float(string='Rate / Unit', digits=(16, 2))
    electricity_amount = fields.Monetary(compute='_compute_amounts', store=True, string='Electricity Charges')

    arrears_utility = fields.Monetary(string='Utility Arrears')
    arrears_electricity = fields.Monetary(string='Electricity Arrears')
    arrears = fields.Monetary(compute='_compute_amounts', store=True)
    current_amount = fields.Monetary(compute='_compute_amounts', store=True, string='Current Month')
    due_amount = fields.Monetary(compute='_compute_amounts', store=True, string='Due Amount')
    surcharge_percent = fields.Float(default=10.0, string='Late Surcharge %')
    surcharge = fields.Monetary(compute='_compute_amounts', store=True, string='Surcharge on Late Payment')
    payable_after_due = fields.Monetary(compute='_compute_amounts', store=True, string='Payable After Due Date')

    bank_note = fields.Char(string='Bank Account Line', default=DEFAULT_BANK)
    payment_note = fields.Text(default=DEFAULT_NOTE)

    invoice_id = fields.Many2one('account.move', string='Invoice', readonly=True, copy=False)
    utility_invoice_id = fields.Many2one('account.move', readonly=True, copy=False)
    electricity_invoice_id = fields.Many2one('account.move', readonly=True, copy=False)

    paid_amount = fields.Monetary(compute='_compute_payment', store=True, string='Paid')
    payment_state = fields.Selection([
        ('none', 'Not Posted'),
        ('not_paid', 'Not Paid'),
        ('partial', 'Partly Paid'),
        ('paid', 'Paid'),
    ], compute='_compute_payment', store=True, string='Payment')

    @api.depends(
        'state', 'invoice_id.amount_residual', 'invoice_id.amount_total',
        'utility_invoice_id.amount_residual', 'electricity_invoice_id.amount_residual',
        'utility_invoice_id.amount_total', 'electricity_invoice_id.amount_total',
    )
    def _compute_payment(self):
        for rec in self:
            invoices = rec._invoices()
            total = sum(invoices.mapped('amount_total'))
            due = sum(invoices.mapped('amount_residual'))
            rec.paid_amount = total - due
            if rec.state != 'posted' or not invoices:
                rec.payment_state = 'none'
            elif not due:
                rec.payment_state = 'paid'
            elif due < total:
                rec.payment_state = 'partial'
            else:
                rec.payment_state = 'not_paid'

    def _default_journal_id(self):
        company = self.env.company
        if company.account_journal_id and company.account_journal_id.type == 'sale':
            return company.account_journal_id
        return self.env['account.journal'].search(
            [('type', '=', 'sale'), ('company_id', '=', company.id)], limit=1
        )

    @api.model
    def _default_rate_for_phase(self, meter_phase):
        params = self.env['ir.config_parameter'].sudo()
        key = (
            'society_maintenance.electricity_rate_double'
            if meter_phase == 'double'
            else 'society_maintenance.electricity_rate_single'
        )
        try:
            return float(params.get_param(key) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @api.model
    def _electricity_tariff_for(self, file_rec, meter_phase=False):
        """Return unit_rate from Electricity Charges rules or Settings fallback."""
        rule = self.env['electricity.charges']._rule_for(file_rec, meter_phase=meter_phase)
        if rule and rule.unit_rate:
            return rule.unit_rate
        return self._default_rate_for_phase(meter_phase)

    @api.onchange('meter_phase')
    def _onchange_meter_phase(self):
        if self.state != 'draft' or not self.meter_phase:
            return
        rate = self._electricity_tariff_for(self.file_id, self.meter_phase)
        if rate:
            self.unit_rate = rate

    @api.model
    def _previous_reading_for(self, file_rec, month=False, exclude_id=False):
        """Return (meter_no, previous_reading, last_bill) from the latest prior electricity bill or file opening."""
        domain = [
            ('file_id', '=', file_rec.id),
            ('state', '!=', 'cancel'),
            ('bill_type', 'in', ('electricity', 'combined')),
        ]
        if month:
            domain.append(('bill_month', '<', month))
        if exclude_id:
            domain.append(('id', '!=', exclude_id))
        last = self.search(domain, order='bill_month desc, id desc', limit=1)
        meter_no = last.meter_no or file_rec.meter_no
        prev = last.current_reading if last else file_rec.opening_meter_reading
        return meter_no, prev, last

    @api.onchange('society_id')
    def _onchange_society_id(self):
        if self.state != 'draft':
            return
        if self.society_id:
            _company, journal = self.env['maintenance.bill.generate']._society_journal(self.society_id)
            if journal:
                self.journal_id = journal
            if self.phase_id and self.phase_id.society_id != self.society_id:
                self.phase_id = False
            if self.sector_id and self.sector_id.society_id != self.society_id:
                self.sector_id = False
            if self.file_id and self.file_id.society_id != self.society_id:
                self.file_id = False
        else:
            self.phase_id = False
            self.sector_id = False
            self.file_id = False

    @api.onchange('phase_id')
    def _onchange_phase_id(self):
        if self.state != 'draft':
            return
        if self.phase_id:
            if not self.society_id:
                self.society_id = self.phase_id.society_id
            if self.sector_id and self.sector_id.phase_id != self.phase_id:
                self.sector_id = False
            if self.file_id and self.file_id.phase_id != self.phase_id:
                self.file_id = False
        else:
            self.sector_id = False
            self.file_id = False

    @api.onchange('sector_id')
    def _onchange_sector_id(self):
        if self.state != 'draft':
            return
        if self.sector_id:
            if not self.society_id:
                self.society_id = self.sector_id.society_id
            if not self.phase_id:
                self.phase_id = self.sector_id.phase_id
            if self.file_id and self.file_id.sector_id != self.sector_id:
                self.file_id = False

    @api.onchange('file_id', 'bill_month', 'bill_type')
    def _onchange_file_bill_month(self):
        if not self.file_id or self.state != 'draft':
            return
        if self.file_id.society_id:
            self.society_id = self.file_id.society_id
            _company, journal = self.env['maintenance.bill.generate']._society_journal(self.file_id.society_id)
            if journal:
                self.journal_id = journal
        if self.file_id.phase_id:
            self.phase_id = self.file_id.phase_id
        if self.file_id.sector_id:
            self.sector_id = self.file_id.sector_id
        month = fields.Date.to_date(self.bill_month).replace(day=1) if self.bill_month else False
        if month:
            self.bill_month = month
        if self._has_electricity():
            meter_no, prev, last = self._previous_reading_for(
                self.file_id, month=month, exclude_id=self._origin.id
            )
            self.meter_no = meter_no
            self.previous_reading = prev
            self.meter_phase = self.file_id.meter_phase or self.file_id._default_meter_phase() or 'single'
            cfg_rate = self._electricity_tariff_for(self.file_id, self.meter_phase)
            if cfg_rate:
                self.unit_rate = cfg_rate
            elif not self.unit_rate and last.unit_rate:
                self.unit_rate = last.unit_rate
        if self._has_utility():
            u_rule = self.env['utility.charges']._rule_for(self.file_id)
            if u_rule and u_rule.amount:
                self.utility_amount = u_rule.amount
        if month:
            self.arrears_utility = self.file_id._maintenance_arrears('utility', month) if self._has_utility() else 0.0
            self.arrears_electricity = self.file_id._maintenance_arrears('electricity', month) if self._has_electricity() else 0.0

    @api.onchange('maintenance_charges_type_id')
    def _onchange_maintenance_charges_type(self):
        lines = self.maintenance_charges_type_id.maintenance_charges_type_line_ids
        charge = lines.filtered(lambda l: l.product_id == self.utility_product_id)[:1] or lines[:1]
        if charge:
            self.utility_product_id = charge.product_id
            self.utility_amount = charge.amount

    def _has_utility(self):
        return self.bill_type in ('utility', 'combined')

    def _has_electricity(self):
        return self.bill_type in ('electricity', 'combined')

    @api.depends(
        'bill_type', 'previous_reading', 'current_reading', 'unit_rate', 'utility_amount',
        'arrears_utility', 'arrears_electricity', 'surcharge_percent',
    )
    def _compute_amounts(self):
        for rec in self:
            electricity = rec._has_electricity()
            rec.units = max(rec.current_reading - rec.previous_reading, 0.0) if electricity and rec.current_reading else 0.0
            rec.electricity_amount = round(rec.units * rec.unit_rate)
            utility_amount = rec.utility_amount if rec._has_utility() else 0.0
            rec.arrears = (rec.arrears_utility if rec._has_utility() else 0.0) + (
                rec.arrears_electricity if electricity else 0.0
            )
            rec.current_amount = utility_amount + rec.electricity_amount
            rec.due_amount = rec.current_amount + rec.arrears
            rec.surcharge = round(rec.due_amount * rec.surcharge_percent / 100.0)
            rec.payable_after_due = rec.due_amount + rec.surcharge

    @api.constrains('previous_reading', 'current_reading')
    def _check_readings(self):
        for rec in self:
            if rec.current_reading and rec.current_reading < rec.previous_reading:
                raise ValidationError(
                    _('%(unit)s: current reading (%(cur)s) is lower than previous reading (%(prev)s).',
                      unit=rec.unit_number, cur=rec.current_reading, prev=rec.previous_reading)
                )

    @api.constrains('file_id', 'bill_month', 'state', 'bill_type')
    def _check_one_bill_per_month(self):
        overlapping = {
            'utility': ['utility', 'combined'],
            'electricity': ['electricity', 'combined'],
            'combined': ['utility', 'electricity', 'combined'],
        }
        for rec in self.filtered(lambda r: r.state != 'cancel' and r.file_id):
            dup = self.search_count([
                ('id', '!=', rec.id),
                ('file_id', '=', rec.file_id.id),
                ('bill_month', '=', rec.bill_month),
                ('state', '!=', 'cancel'),
                ('bill_type', 'in', overlapping[rec.bill_type]),
            ])
            if dup:
                raise ValidationError(
                    _('%(unit)s already has a %(type)s bill for %(month)s.',
                      unit=rec.unit_number, month=rec.bill_month.strftime('%b %Y'),
                      type=dict(BILL_TYPES)[rec.bill_type])
                )

    @api.constrains('file_id', 'bill_type', 'state')
    def _check_constructed_unit_for_bill(self):
        for rec in self.filtered(lambda r: r.state != 'cancel' and r.file_id):
            if not rec.file_id.is_constructed_unit:
                raise ValidationError(
                    _('%(unit)s is a plain Plot. Utility and Electricity bills can only be created '
                      'for constructed units (House, Shop, Apartment, etc.).',
                      unit=rec.unit_number or rec.file_id.name)
                )

    @api.model_create_multi
    def create(self, vals_list):
        File = self.env['file']
        for vals in vals_list:
            if vals.get('file_id'):
                file_rec = File.browse(vals['file_id'])
                vals.setdefault('society_id', file_rec.society_id.id)
                vals.setdefault('phase_id', file_rec.phase_id.id)
                vals.setdefault('sector_id', file_rec.sector_id.id)
                if not vals.get('meter_phase') and file_rec.meter_phase:
                    vals['meter_phase'] = file_rec.meter_phase
                btype = vals.get('bill_type', self.env.context.get('default_bill_type', 'utility'))
                if btype in ('utility', 'combined') and not vals.get('utility_amount'):
                    u_rule = self.env['utility.charges']._rule_for(file_rec)
                    if u_rule and u_rule.amount:
                        vals['utility_amount'] = u_rule.amount
                if btype in ('electricity', 'combined'):
                    phase = vals.get('meter_phase') or file_rec.meter_phase or file_rec._default_meter_phase() or 'single'
                    if not vals.get('unit_rate'):
                        cfg_rate = self._electricity_tariff_for(file_rec, phase)
                        if cfg_rate:
                            vals['unit_rate'] = cfg_rate
            if vals.get('bill_month'):
                vals['bill_month'] = fields.Date.to_date(vals['bill_month']).replace(day=1)
            if vals.get('name', _('New')) == _('New'):
                vals['name'] = self.env['ir.sequence'].next_by_code('maintenance.bill') or _('New')
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('file_id'):
            file_rec = self.env['file'].browse(vals['file_id'])
            vals.setdefault('society_id', file_rec.society_id.id)
            vals.setdefault('phase_id', file_rec.phase_id.id)
            vals.setdefault('sector_id', file_rec.sector_id.id)
        return super().write(vals)

    def unlink(self):
        if self.filtered(lambda r: r.state == 'posted'):
            raise UserError(_('Posted bills cannot be deleted.'))
        return super().unlink()

    def _arrears_for(self, charge_type):
        self.ensure_one()
        return self.file_id._maintenance_arrears(charge_type, self.bill_month)

    def action_recompute_arrears(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_('Arrears can only be recomputed on draft bills.'))
            rec.write({
                'arrears_utility': rec._arrears_for('utility') if rec._has_utility() else 0.0,
                'arrears_electricity': rec._arrears_for('electricity') if rec._has_electricity() else 0.0,
            })

    def _invoice_lines(self):
        self.ensure_one()
        month = self.bill_month.strftime('%b %Y')
        lines = []
        if self._has_utility() and self.utility_amount > 0:
            if not self.utility_product_id:
                raise UserError(_('%s: set the Utility product first.') % self.name)
            lines.append(('utility', {
                'product_id': self.utility_product_id.id,
                'name': _('%(charge)s %(month)s', charge=self.maintenance_charges_type_id.name, month=month)
                if self.maintenance_charges_type_id else _('Utility / Maintenance Charges %s') % month,
                'quantity': 1,
                'price_unit': self.utility_amount,
                'tax_ids': [(6, 0, [])],
            }))
        if self._has_electricity() and self.electricity_amount > 0:
            if not self.electricity_product_id:
                raise UserError(_('%s: set the Electricity product first.') % self.name)
            desc = _(
                'Electricity %(month)s: %(units)s units (%(prev)s to %(cur)s) @ %(rate)s',
                month=month, units=int(self.units), prev=int(self.previous_reading),
                cur=int(self.current_reading), rate=self.unit_rate,
            )
            lines.append(('electricity', {
                'product_id': self.electricity_product_id.id,
                'name': desc,
                'quantity': 1,
                'price_unit': self.electricity_amount,
                'tax_ids': [(6, 0, [])],
            }))
        return lines

    def _make_invoice(self, lines):
        self.ensure_one()
        kinds = [kind for kind, _vals in lines]
        move = self.env['account.move'].with_company(self.company_id).create({
            'move_type': 'out_invoice',
            'partner_id': self.partner_id.id,
            'journal_id': self.journal_id.id,
            'invoice_date': self.bill_month,
            'invoice_date_due': self.due_date,
            'property_invoice_type': 'maintenance_charges' if 'utility' in kinds else 'society_charges',
            'ref': self.name,
            'invoice_line_ids': [(0, 0, vals) for _kind, vals in lines],
        })
        move.file_ids = self.file_id
        move.action_post()
        return move

    def _add_history(self, invoice, charge_type, amount):
        last = self.file_id.maintenance_history_ids.sorted(lambda h: h.installment_number)[-1:]
        self.env['maintenance.charges.history'].create({
            'file_id': self.file_id.id,
            'date': self.bill_month,
            'charge_type': charge_type,
            'installment_number': (last.installment_number or 0) + 1,
            'amount': amount,
            'invoice_created': True,
            'invoice_id': invoice.id,
        })

    def action_post(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if not rec.file_id:
                raise UserError(_('%s: select a House / File (or use Phase Electricity Batch) before posting.') % rec.name)
            if not rec.partner_id:
                raise UserError(_('%s: the file has no member / accounting partner.') % rec.unit_number)
            if rec.journal_id.type != 'sale':
                raise UserError(
                    _('%(bill)s: pick a Sales journal, not "%(journal)s" (%(type)s).',
                      bill=rec.name, journal=rec.journal_id.name, type=rec.journal_id.type)
                )
            if rec._has_electricity() and rec.bill_type == 'electricity':
                if not rec.current_reading:
                    raise UserError(
                        _('%(bill)s (%(unit)s): enter the Current Reading before posting.',
                          bill=rec.name, unit=rec.unit_number)
                    )
                if rec.unit_rate <= 0:
                    raise UserError(
                        _('%(bill)s (%(unit)s): set the Rate / Unit before posting.',
                          bill=rec.name, unit=rec.unit_number)
                    )
            if rec.bill_type == 'utility' and rec.utility_amount <= 0:
                raise UserError(
                    _('%(bill)s (%(unit)s): Utility Charges are 0. Enter the amount, or cancel the bill '
                      'if the house pays nothing this month.', bill=rec.name, unit=rec.unit_number)
                )
            lines = rec._invoice_lines()
            vals = {'state': 'posted'}
            if lines:
                invoice = rec._make_invoice(lines)
                for kind, line in lines:
                    rec._add_history(invoice, kind, line['price_unit'] * line['quantity'])
                vals['invoice_id'] = invoice.id
                if any(kind == 'utility' for kind, _line in lines):
                    vals['utility_invoice_id'] = invoice.id
                if any(kind == 'electricity' for kind, _line in lines):
                    vals['electricity_invoice_id'] = invoice.id
            rec.write(vals)
        return True

    def _invoices(self):
        self.ensure_one()
        return self.invoice_id | self.utility_invoice_id | self.electricity_invoice_id

    def action_cancel(self):
        self.filtered(lambda r: r.state == 'posted')._undo_posting()
        empty = self.filtered(lambda r: not r.file_id)
        real = self - empty
        if real:
            real.write({'state': 'cancel'})
        if empty:
            empty.unlink()
            if not real:
                return {'type': 'ir.actions.client', 'tag': 'history_back'}
        return True

    def action_draft(self):
        posted = self.filtered(lambda r: r.state == 'posted')
        posted._undo_posting()
        (posted | self.filtered(lambda r: r.state == 'cancel')).write({'state': 'draft'})

    def _check_can_undo_posting(self):
        self.ensure_one()
        invoices = self._invoices()
        if any(inv.state == 'posted' and inv.amount_residual != inv.amount_total for inv in invoices) \
                or invoices.line_ids.filtered(lambda l: l.matched_credit_ids or l.matched_debit_ids):
            raise UserError(_(
                '%(bill)s (%(unit)s): a payment or credit note is recorded against this bill. Cancel it first.',
                bill=self.name, unit=self.unit_number))
        if any(invoices.mapped('is_maintenance_batch')):
            raise UserError(_(
                '%(bill)s (%(unit)s): this bill is selected on a Counter Payment or a Daily Recovery Batch. '
                'Remove it from there first.', bill=self.name, unit=self.unit_number))
        types = [t for t, wanted in (('utility', self._has_utility()), ('electricity', self._has_electricity())) if wanted]
        later = self.search([
            ('file_id', '=', self.file_id.id), ('state', '=', 'posted'),
            ('bill_month', '>', self.bill_month), ('bill_type', 'in', types + ['combined']),
            ('id', 'not in', self.env.context.get('undo_bill_ids', [])),
        ], limit=1)
        if later:
            raise UserError(_(
                '%(bill)s (%(unit)s): the later bill %(later)s already carries this bill in its arrears. '
                'Reset or cancel that one first.', bill=self.name, unit=self.unit_number, later=later.name))

    def _undo_posting(self):
        """Cancel the invoice of posted bills and take them out of the house
        ledger, so that a bill can be corrected and posted again."""
        if not self:
            return
        if not self.env.user.has_group('society_maintenance.group_maintenance_manager') and not self.env.su:
            raise UserError(_('Only a Maintenance Manager can reset or cancel a posted bill.'))
        for rec in self.with_context(undo_bill_ids=self.ids):
            rec._check_can_undo_posting()
        for rec in self:
            invoices = rec._invoices()
            names = ', '.join(invoices.filtered('name').mapped('name'))
            invoices.filtered(lambda m: m.state == 'posted').button_draft()
            invoices.filtered(lambda m: m.state == 'draft').button_cancel()
            history = self.env['maintenance.charges.history'].search([('invoice_id', 'in', invoices.ids)])
            history.write({'invoice_created': False})
            history.unlink()
            rec.write({'invoice_id': False, 'utility_invoice_id': False, 'electricity_invoice_id': False})
            if names:
                rec.message_post(body=_('Posting undone. Cancelled invoice: %s', names))
        # A batch whose bill is open again can post it again.
        for model in ('utility.bill.batch', 'electricity.bill.batch'):
            self.env[model].search([
                ('state', '=', 'posted'), ('line_ids.bill_id', 'in', self.ids),
            ]).write({'state': 'generated'})

    def action_receive_payment(self):
        self.ensure_one()
        invoices = self._invoices().filtered(lambda m: m.amount_residual > 0)
        if self.state != 'posted':
            raise UserError(_('Post the bill first.'))
        if not invoices:
            raise UserError(_('This bill is already paid.'))
        plot = self.file_id.inventory_id or self.env['plot.inventory'].search(
            [('name', '=', self.unit_number), ('society_id', '=', self.society_id.id)], limit=1
        )
        return {
            'type': 'ir.actions.act_window',
            'name': _('Receive Payment'),
            'res_model': 'maintenance.charges.payment',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
            'context': {
                'default_inventory_id': plot.id,
                'default_file_id': self.file_id.id,
                'default_unit_class_id': plot.unit_class_id.id or self.file_id.unit_class_id.id,
                'default_invoice_ids': [(6, 0, invoices.ids)],
                'default_remarks': _('Monthly bill %s') % self.name,
            },
        }

    def action_print(self):
        return self.env.ref('society_maintenance.action_report_maintenance_bill').report_action(self, config=False)

    def action_open_phase_utility_batch(self):
        self.ensure_one()
        ctx = {
            'default_bill_month': self.bill_month or fields.Date.context_today(self).replace(day=1),
            'default_due_date': self.due_date,
            'default_default_utility_amount': self.utility_amount,
            'default_surcharge_percent': self.surcharge_percent,
        }
        if self.society_id:
            ctx['default_society_id'] = self.society_id.id
        if self.phase_id:
            ctx['default_phase_id'] = self.phase_id.id
        if self.sector_id:
            ctx['default_sector_id'] = self.sector_id.id
        if self.journal_id:
            ctx['default_journal_id'] = self.journal_id.id
        if self.utility_product_id:
            ctx['default_utility_product_id'] = self.utility_product_id.id
        if self.bank_note:
            ctx['default_bank_note'] = self.bank_note
        if self.payment_note:
            ctx['default_payment_note'] = self.payment_note
        if not self.file_id:
            self.unlink()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Phase Utility Batch'),
            'res_model': 'utility.bill.batch',
            'view_mode': 'form',
            'views': [(self.env.ref('society_maintenance.utility_bill_batch_form').id, 'form')],
            'target': 'main',
            'context': ctx,
        }

    def action_open_phase_batch(self):
        self.ensure_one()
        ctx = {
            'default_bill_month': self.bill_month or fields.Date.context_today(self).replace(day=1),
            'default_due_date': self.due_date,
            'default_unit_rate': self.unit_rate,
            'default_surcharge_percent': self.surcharge_percent,
        }
        if self.society_id:
            ctx['default_society_id'] = self.society_id.id
        if self.phase_id:
            ctx['default_phase_id'] = self.phase_id.id
        if self.sector_id:
            ctx['default_sector_id'] = self.sector_id.id
        if self.journal_id:
            ctx['default_journal_id'] = self.journal_id.id
        if self.electricity_product_id:
            ctx['default_electricity_product_id'] = self.electricity_product_id.id
        if self.bank_note:
            ctx['default_bank_note'] = self.bank_note
        if self.payment_note:
            ctx['default_payment_note'] = self.payment_note
        if not self.file_id:
            self.unlink()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Phase Electricity Batch'),
            'res_model': 'electricity.bill.batch',
            'view_mode': 'form',
            'views': [(self.env.ref('society_maintenance.electricity_bill_batch_form').id, 'form')],
            'target': 'main',
            'context': ctx,
        }

    def _qr_data_uri(self):
        self.ensure_one()
        try:
            png = self.env['ir.actions.report'].barcode('QR', self.name or '', width=140, height=140)
        except Exception:
            return False
        return 'data:image/png;base64,%s' % base64.b64encode(png).decode()

    def _bill_lines(self):
        self.ensure_one()
        lines = []
        if self._has_utility():
            lines.append((
                _('Utility Charges (%s)', self.maintenance_charges_type_id.name)
                if self.maintenance_charges_type_id else _('Utility Charges'),
                self.utility_amount,
            ))
        if self._has_electricity():
            lines.append((
                _('Electricity (%(units)s units @ %(rate)s)', units=int(self.units), rate=self.unit_rate),
                self.electricity_amount,
            ))
        return lines

    def _arrears_lines(self):
        self.ensure_one()
        lines = []
        if self._has_utility():
            lines.append((_('Arrears (Utility)'), self.arrears_utility))
        if self._has_electricity():
            lines.append((_('Arrears (Electricity)'), self.arrears_electricity))
        return lines

    def _bill_title(self):
        self.ensure_one()
        return {'utility': _('Utility Bill'), 'electricity': _('Electricity Bill')}.get(
            self.bill_type, _('Monthly Bill')
        )
