import calendar
import re
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError

MONTHS = [(str(m), calendar.month_name[m]) for m in range(1, 13)]


class MaintenanceChargesReportWizard(models.TransientModel):
    _name = 'maintenance.charges.report.wizard'
    _inherit = 'maintenance.report.filter.mixin'
    _description = 'Maintenance Charges Report'

    MONEY_KEYS = ('arrears', 'current', 'payable', 'after_due')

    society_id = fields.Many2one(
        'society', string='Society', required=True, domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one(
        'society', string='Phase',
        domain="[('is_society', '!=', True), ('society_id', '=', society_id)]", help='Empty = all phases.')
    sector_id = fields.Many2one(
        'sector', string='Sector',
        domain="phase_id and [('phase_id', '=', phase_id)] or [('society_id', '=', society_id)]",
        help='Empty = all sectors.')
    month = fields.Selection(
        MONTHS, string='Bill Month', required=True,
        default=lambda self: str(fields.Date.context_today(self).month))
    year = fields.Integer(required=True, default=lambda self: fields.Date.context_today(self).year)

    @api.constrains('year')
    def _check_year(self):
        for rec in self:
            if not 2000 <= rec.year <= 2100:
                raise UserError(_('Please enter a valid year.'))

    @api.onchange('society_id')
    def _onchange_society_id(self):
        if self.phase_id.society_id != self.society_id:
            self.phase_id = False
        if self.sector_id.society_id != self.society_id:
            self.sector_id = False

    @api.onchange('phase_id')
    def _onchange_phase_id(self):
        if self.phase_id and self.sector_id.phase_id != self.phase_id:
            self.sector_id = False

    def _report_title(self):
        self.ensure_one()
        return _('%s (Maintenance Charges)', self.society_id.name)

    def _month_label(self):
        self.ensure_one()
        return '%s %s' % (calendar.month_name[int(self.month)], self.year)

    @staticmethod
    def _natural_key(value):
        """'9' before '10': plot numbers and sizes are text."""
        return [int(p) if p.isdigit() else p.lower() for p in re.split(r'(\d+)', value or '')]

    def _bills(self):
        """Posted maintenance bills of the month. Electricity-only bills are left
        out: they are separate bills of the same house."""
        self.ensure_one()
        domain = [
            ('state', '=', 'posted'),
            ('bill_type', 'in', ('utility', 'combined')),
            ('bill_month', '=', date(self.year, int(self.month), 1)),
            ('society_id', '=', self.society_id.id),
        ]
        if self.phase_id:
            domain.append(('phase_id', '=', self.phase_id.id))
        if self.sector_id:
            domain.append(('sector_id', '=', self.sector_id.id))
        # Bills are searched with the user's own record rules; only the owner /
        # size / payment details behind them are read with sudo.
        return self._report_env()['maintenance.bill'].search(domain).sudo()

    @staticmethod
    def _bill_payment_date(bill):
        """Date of the last payment received against the bill's invoice.
        Credit notes also settle an invoice but are not a payment."""
        invoice = bill.utility_invoice_id or bill.invoice_id
        receivable = invoice.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')
        dates = []
        for line in receivable.matched_credit_ids.credit_move_id:
            if line.move_id.move_type in ('out_refund', 'out_invoice'):
                continue
            payment = line.payment_id or line.move_id.origin_payment_id
            dates.append(payment.date if payment else line.date)
        return max(dates) if dates else False

    def _rows(self):
        rows = []
        for bill in self._bills():
            # Maintenance part only; on a utility bill these are the bill's own totals.
            payable = bill.arrears_utility + bill.utility_amount
            rows.append({
                'plot': bill.unit_number or '',
                'owner': bill.member_name or '',
                'size': bill.file_id.unit_category_type_id.name or bill.file_id.sudo().size_id.name or '',
                'arrears': bill.arrears_utility,
                'current': bill.utility_amount,
                'payable': payable,
                'due_date': bill.due_date,
                'percent': bill.surcharge_percent,
                'after_due': payable + round(payable * bill.surcharge_percent / 100.0),
                'payment_date': self._bill_payment_date(bill),
                'partial': bill.payment_state == 'partial',
            })
        rows.sort(key=lambda r: (self._natural_key(r['plot']), r['owner']))
        return rows

    def _totals(self, rows):
        return {key: sum(r[key] for r in rows) for key in self.MONEY_KEYS}

    def _size_summary(self, rows):
        by_size = {}
        for row in rows:
            by_size.setdefault(row['size'], []).append(row)
        return [
            dict(self._totals(by_size[size]), size=size or _('Not set'), plots=len(by_size[size]))
            for size in sorted(by_size, key=self._natural_key)
        ]

    def _surcharge_note(self, rows):
        percents = {r['percent'] for r in rows}
        if len(percents) == 1:
            return _('After the due date, %s%% is added to the total payable.', '%g' % percents.pop())
        return _('After the due date, the late surcharge % set on each bill is added to the total payable.')

    def print_report(self):
        self.ensure_one()
        if not self._bills():
            raise UserError(_(
                'No posted maintenance bills found for %(society)s, %(month)s with the selected filters.',
                society=self.society_id.name, month=self._month_label()))
        return self.env.ref('society_maintenance.action_maintenance_charges_report').report_action(self, config=False)
