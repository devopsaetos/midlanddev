# -*- coding: utf-8 -*-
##############################################################################
#
#    OpenERP, Open Source Management Solution
#    Copyright (C) 2015 DevIntelle Consulting Service Pvt.Ltd (<http://www.devintellecs.com>).
#
#    For Module Support : devintelle@gmail.com  or Skype : devintelle
#
##############################################################################

from odoo import models, fields, api, _
from odoo.exceptions import AccessError, UserError, ValidationError

# requests that received (part of) their cash; the amounts themselves are the release lines
FUNDED_STATES = ('partial', 'paid')
# a request can still be paid (first or next instalment)
PAYABLE_STATES = ('approve', 'partial')


class petty_cash_request(models.Model):
    _name = 'petty.cash.request'
    _description = 'Petty Cash Management'
    _order = 'name desc'
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char('Name', default='/', tracking=1)
    note = fields.Text('Notes')
    # employees; the activity and notifications go to their related users
    request_to = fields.Many2one('hr.employee', string='Request To', tracking=True,
                                 domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
                                 help='Who approves the request.')
    request_by = fields.Many2one('hr.employee', string='Request By', tracking=True,
                                 default=lambda self: self.env.user.employee_id,
                                 domain="['|', ('company_id', '=', False), ('company_id', '=', company_id)]",
                                 help='Who receives the petty cash.')
    payment_journal_id = fields.Many2one(
        'account.journal', string='From (Payment Journal)', tracking=3, copy=False,
        domain="[('type', 'in', ['bank', 'cash']), ('is_petty_cash', '=', False), ('company_id', '=', company_id)]",
        help='Bank / cash journal the money is paid out of. Chosen by whoever releases the funds '
             '(Petty Cash Manager / accounts) when paying, not by the requester.')
    petty_journal_id = fields.Many2one(
        'account.journal', string='To (Petty Cash Journal)', tracking=2,
        domain="[('is_petty_cash', '=', True), ('type', 'in', ['bank', 'cash']), ('company_id', '=', company_id)]",
        help='Petty cash journal (fund) that receives the money.')
    date = fields.Date('Date', copy=False, default=fields.Datetime.now)
    request_amount = fields.Monetary('Request Amount', tracking=2)
    currency_id = fields.Many2one('res.currency', string='Currency', default=lambda self: self.env.company.currency_id)
    user_id = fields.Many2one('res.users', string='User', default=lambda self: self.env.user)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company)
    state = fields.Selection(string='State', selection=[('draft', 'Draft'),
                                                        ('request', 'Requested'),
                                                        ('approve', 'Approved'),
                                                        ('partial', 'Partially Paid'),
                                                        ('paid', 'Paid'),
                                                        ('cancel', 'Cancel'),
                                                        ('reject', 'Reject')], default='draft', tracking=4)
    payment_id = fields.Many2one('account.payment', string='Last Payment', copy=False)
    release_ids = fields.One2many('petty.cash.release', 'request_id', string='Payments', copy=False)
    release_count = fields.Integer(compute='_compute_release_count', string='Payment Count')
    paid_amount = fields.Monetary('Paid Amount', compute='_compute_paid_amount', store=True,
                                  help='Total released into the petty cash fund so far (all payments).')
    remaining_amount = fields.Monetary('Remaining', compute='_compute_paid_amount', store=True,
                                       help='Request amount still to be paid.')
    payment_amount = fields.Monetary('Amount to Pay', copy=False, tracking=6,
                                     help='Amount released by the next Pay (defaults to what is still remaining; '
                                          'pay less to release the request in parts).')
    payment_date = fields.Date('Payment Date', copy=False,
                               help='Date of the next payment (defaults to the day of Pay).')
    approved_by_id = fields.Many2one('res.users', string='Approved By', copy=False, readonly=True)
    approved_date = fields.Datetime('Approved On', copy=False, readonly=True)
    paid_by_id = fields.Many2one('res.users', string='Paid By', copy=False, readonly=True)
    can_pay = fields.Boolean(compute='_compute_can_pay')
    balance = fields.Monetary('Balance', compute='_get_balance')

    @api.depends('request_amount', 'release_ids.amount')
    def _compute_paid_amount(self):
        for request in self:
            request.paid_amount = sum(request.release_ids.mapped('amount'))
            request.remaining_amount = request.request_amount - request.paid_amount

    # separate from _compute_paid_amount: release_count is not stored, the amounts are
    @api.depends('release_ids')
    def _compute_release_count(self):
        for request in self:
            request.release_count = len(request.release_ids)

    @api.depends('request_amount')
    def _get_balance(self):
        for request in self:
            request.balance = request.request_amount

    def _user_can_pay(self):
        user = self.env.user
        return self.env.su or user.has_group('dev_petty_cash.group_petty_manager') \
            or user.has_group('account.group_account_invoice')

    @api.depends_context('uid')
    def _compute_can_pay(self):
        self.can_pay = self._user_can_pay()

    @api.constrains('payment_journal_id', 'petty_journal_id', 'company_id')
    def _check_journals(self):
        for request in self:
            if request.payment_journal_id and request.payment_journal_id == request.petty_journal_id:
                raise ValidationError(_('The payment journal and the petty cash journal must be different.'))
            for journal in request.payment_journal_id | request.petty_journal_id:
                if journal.company_id != request.company_id:
                    raise ValidationError(_('Journal %(journal)s belongs to %(journal_company)s, not to %(company)s.',
                                            journal=journal.name, journal_company=journal.company_id.name,
                                            company=request.company_id.name))

    @api.onchange('company_id')
    def _onchange_company_id(self):
        if self.payment_journal_id.company_id != self.company_id:
            self.payment_journal_id = False
        if self.petty_journal_id.company_id != self.company_id:
            self.petty_journal_id = False

    def create_payment(self):
        """Fund the petty cash: pay the amount out of the payment journal into the petty
        cash journal's account (Dr Petty Cash / Cr Bank)."""
        self.ensure_one()
        petty_account = self.petty_journal_id._petty_cash_account()
        method_lines = self.payment_journal_id.outbound_payment_method_line_ids
        payment_method_line = method_lines.filtered(lambda l: l.code == 'manual')[:1] or method_lines[:1]
        if not payment_method_line:
            raise ValidationError(_('Configure at least one outgoing payment method on the payment journal %s.',
                                    self.payment_journal_id.name))
        # Odoo 19 books no journal entry for a payment without outstanding account: credit the
        # payment method's account, else the paying journal's own cash / bank account
        outstanding_account = payment_method_line.payment_account_id or self.payment_journal_id.default_account_id
        if not outstanding_account:
            raise ValidationError(_('Set a default account on the payment journal %s.', self.payment_journal_id.name))
        partner = self.request_by.work_contact_id
        if partner.company_id and partner.company_id != self.company_id:
            partner = partner.browse()  # contact of another company: leave the payment without partner
        payment = self.env['account.payment'].sudo().create({
            'payment_type': 'outbound',
            'partner_type': 'supplier',
            'partner_id': partner.id or False,
            'company_id': self.company_id.id,
            'amount': self.payment_amount,
            'currency_id': self.currency_id.id,
            # several payments per request: number them in the memo
            'date': self.payment_date,
            'memo': '%s - %s' % (self.name, _('payment %s', len(self.release_ids) + 1)) if self.release_ids else self.name,
            'journal_id': self.payment_journal_id.id,
            'destination_account_id': petty_account.id,
            'payment_method_line_id': payment_method_line.id,
        })
        payment.outstanding_account_id = outstanding_account
        payment.action_post()
        self.payment_id = payment
        return payment

    def _notify(self, body, employees=None):
        """Log `body` in the chatter; the users of `employees` (except the one acting) also get it in their inbox."""
        for request in self:
            partners = (employees or self.env['hr.employee']).user_id.partner_id - self.env.user.partner_id
            request.message_post(body=body, partner_ids=partners.ids,
                                 subtype_xmlid='mail.mt_comment' if partners else 'mail.mt_note')

    def _close_approval_activity(self, feedback=None):
        if feedback:
            self.activity_feedback(['mail.mail_activity_data_todo'], feedback=feedback)
        else:
            self.activity_unlink(['mail.mail_activity_data_todo'])

    def action_request(self):
        for request in self:
            if request.request_amount <= 0:
                raise ValidationError(_('Request Amount must be positive.'))
            request.state = 'request'
            request.message_subscribe(partner_ids=(request.request_to | request.request_by).user_id.partner_id.ids)
            if request.request_to.user_id:
                request.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=request.request_to.user_id.id,
                    summary=_('Approve petty cash request %s', request.name),
                    note=_('%(user)s requests %(amount)s.', user=request.request_by.name,
                           amount=request.currency_id.format(request.request_amount)))
            request._notify(_('%(user)s requested %(amount)s from %(to)s.', user=request.request_by.name,
                              amount=request.currency_id.format(request.request_amount),
                              to=request.request_to.name or _('the petty cash manager')),
                            request.request_to)

    def action_approve(self):
        """Approve only: no money moves until someone with payment rights clicks Pay."""
        if not self.env.su and not self.env.user.has_group('dev_petty_cash.group_petty_manager'):
            raise AccessError(_('Only a Petty Cash Manager can approve requests.'))
        for request in self:
            if request.state != 'request':
                raise UserError(_('Only requested documents can be approved (%s).', request.name))
            request.write({
                'state': 'approve',
                'approved_by_id': self.env.user.id,
                'approved_date': fields.Datetime.now(),
                'payment_amount': request.payment_amount or request.request_amount,
            })
            request._close_approval_activity(_('Approved'))
            request._notify(_('Approved by %(user)s, waiting for payment.', user=self.env.user.name),
                            request.request_by | request.request_to)

    def action_pay(self):
        """Release (part of) the funds: pay out of the chosen payment journal into the petty cash
        fund. Paying less than what is remaining leaves the request Partially Paid; the next Pay
        releases more until nothing is left (Paid)."""
        if not self._user_can_pay():
            raise AccessError(_('Only a Petty Cash Manager or an accounting user can pay requests.'))
        for request in self:
            if request.state not in PAYABLE_STATES:
                raise UserError(_('Only approved or partially paid requests can be paid (%s).', request.name))
            if not request.payment_journal_id:
                raise UserError(_('Select the payment journal ("From") on %s before paying.', request.name))
            if not request.petty_journal_id:
                raise UserError(_('Select the petty cash journal ("To") on %s before paying.', request.name))
            currency = request.currency_id
            if currency.compare_amounts(request.payment_amount, 0) <= 0:
                raise UserError(_('Amount to Pay must be positive (%s).', request.name))
            if currency.compare_amounts(request.payment_amount, request.remaining_amount) > 0:
                raise UserError(_('Amount to Pay on %(name)s cannot be more than what is remaining (%(amount)s).',
                                  name=request.name, amount=currency.format(request.remaining_amount)))
            if not request.payment_date:
                request.payment_date = fields.Date.context_today(request)
            payment = request.create_payment()
            self.env['petty.cash.release'].sudo().create({
                'request_id': request.id,
                'date': request.payment_date,
                'amount': request.payment_amount,
                'payment_id': payment.id,
                'payment_journal_id': request.payment_journal_id.id,
                'paid_by_id': self.env.user.id,
            })
            remaining = request.remaining_amount
            request.write({
                'state': 'paid' if currency.is_zero(remaining) else 'partial',
                'paid_by_id': self.env.user.id,
                # ready for the next instalment
                'payment_amount': 0.0 if currency.is_zero(remaining) else remaining,
                'payment_date': False,
            })
            request._notify(_('Paid %(amount)s from %(journal)s (%(paid)s of %(total)s, %(left)s remaining).',
                              amount=currency.format(payment.amount), journal=request.payment_journal_id.name,
                              paid=currency.format(request.paid_amount),
                              total=currency.format(request.request_amount),
                              left=currency.format(remaining)),
                            request.request_by | request.request_to)

    def action_view_payments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Payments'),
            'res_model': 'account.payment',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.release_ids.payment_id.ids)],
        }

    def action_cancel(self):
        if self.filtered(lambda r: r.state in FUNDED_STATES):
            raise UserError(_('A paid or partially paid request cannot be cancelled: reverse its payments in '
                              'Accounting instead.'))
        self.state = 'cancel'
        self._close_approval_activity()
        for request in self:
            request._notify(_('Cancelled by %s.', self.env.user.name), request.request_by | request.request_to)

    def action_reject(self):
        if not self.env.su and not self.env.user.has_group('dev_petty_cash.group_petty_manager'):
            raise AccessError(_('Only a Petty Cash Manager can reject requests.'))
        if self.filtered(lambda r: r.state not in ('request', 'approve')):
            raise UserError(_('Only requested or approved (unpaid) requests can be rejected.'))
        self.state = 'reject'
        self._close_approval_activity(_('Rejected'))
        for request in self:
            request._notify(_('Rejected by %s.', self.env.user.name), request.request_by)

    def action_draft(self):
        self.write({'state': 'draft', 'approved_by_id': False, 'approved_date': False})
        self._close_approval_activity()
        self._notify(_('Reset to draft by %s.', self.env.user.name))
        # reset what the payer had prepared; the requester may reopen but not set it
        self.sudo().write({'payment_amount': False})

    def write(self, vals):
        # the requester doesn't pick where the money comes from, nor how much is released
        if not self._user_can_pay():
            if 'payment_journal_id' in vals and any(r.payment_journal_id.id != vals['payment_journal_id'] for r in self):
                raise AccessError(_('Only the person releasing the funds (Petty Cash Manager / accounts) '
                                    'can set the payment journal.'))
            if 'payment_amount' in vals and any(
                    r.currency_id.compare_amounts(r.payment_amount, vals['payment_amount'] or 0.0) for r in self):
                raise AccessError(_('Only the person releasing the funds (Petty Cash Manager / accounts) '
                                    'can set the payment amount.'))
        if self.filtered(lambda r: r.state == 'paid') and \
                set(vals) & {'payment_journal_id', 'petty_journal_id', 'request_amount', 'payment_date', 'payment_amount',
                             'request_by', 'company_id', 'currency_id'}:
            raise UserError(_('A paid request cannot be changed.'))
        # partly paid: only the next payment's details can still change
        if self.filtered(lambda r: r.state == 'partial') and \
                set(vals) & {'petty_journal_id', 'request_amount', 'request_by', 'company_id', 'currency_id'}:
            raise UserError(_('A partially paid request cannot be changed, only its next payment.'))
        return super().write(vals)

    def unlink(self):
        for request in self:
            if request.state != 'draft':
                raise ValidationError(_("You can delete Petty request in draft state only."))
        return super(petty_cash_request, self).unlink()

    @api.model_create_multi
    def create(self, vals_list):
        if not self._user_can_pay():
            for vals in vals_list:
                vals.pop('payment_journal_id', None)
                vals.pop('payment_amount', None)
        for vals in vals_list:
            vals.update({
                'name': self.env['ir.sequence'].next_by_code('petty.cash.request') or '/',
            })
        return super(petty_cash_request, self).create(vals_list)

class PettyCashRelease(models.Model):
    """One payment into the petty cash fund for a request. A request can be released in
    several parts; balances, dashboard and reports count these lines on their own dates."""
    _name = 'petty.cash.release'
    _description = 'Petty Cash Payment'
    _order = 'date, id'

    request_id = fields.Many2one('petty.cash.request', string='Request', required=True, ondelete='cascade', index=True)
    date = fields.Date('Date', required=True)
    amount = fields.Monetary('Amount', required=True)
    currency_id = fields.Many2one(related='request_id.currency_id', store=True)
    payment_id = fields.Many2one('account.payment', string='Payment', readonly=True)
    payment_journal_id = fields.Many2one('account.journal', string='From (Payment Journal)', readonly=True)
    paid_by_id = fields.Many2one('res.users', string='Paid By', readonly=True)
    # stored copies of the request's keys, so totals can be grouped / filtered like requests
    petty_journal_id = fields.Many2one(related='request_id.petty_journal_id', store=True, string='Petty Cash Journal')
    request_by = fields.Many2one(related='request_id.request_by', store=True)
    company_id = fields.Many2one(related='request_id.company_id', store=True)
    user_id = fields.Many2one(related='request_id.user_id', store=True)


# class account_payment(models.Model):
#    _inherit='account.payment'
#    
#    @api.model
#    def create(self,vals):
#        res = super(account_payment,self).create(vals)
#        return res        

# vim:expandtab:smartindent:tabstop=4:softtabstop=4:shiftwidth=4:
