from odoo import models, fields, api, _


class MaintenanceInquiryWizard(models.TransientModel):
    _name = 'maintenance.inquiry.wizard'
    _description = 'House Statement / Maintenance Inquiry Wizard'

    society_id = fields.Many2one('society', 'Society', domain="[('is_society', '=', True)]")
    phase_id = fields.Many2one('society', 'Phase', domain="[('society_id', '=', society_id), ('is_society', '!=', True)]")
    sector_id = fields.Many2one('sector')
    street_id = fields.Many2one('street', string='Street', domain="[('sector_id', '=', sector_id)]")
    house_id = fields.Many2one(
        'plot.inventory', string='House',
        domain="[('sector_id', '=?', sector_id), ('street_id', '=?', street_id)]",
    )
    category_id = fields.Many2one('plot.category', 'Category')
    unit_category_type_id = fields.Many2one('unit.category.type', string='Product')
    size_id = fields.Many2one('unit.size', 'Size')
    unit_class_id = fields.Many2one('unit.class', string='Type')
    file_id = fields.Many2one('file', string='File')
    partner_id = fields.Many2one('res.partner', string='Member')
    maintenance_inquiry_line_ids = fields.One2many(
        'maintenance.inquiry.line', 'maintenance_inquiry_wizard_id', string='Statement Lines'
    )
    has_streets = fields.Boolean(compute='_compute_has_streets')

    @api.depends('society_id', 'sector_id')
    def _compute_has_streets(self):
        Street = self.env['street'].sudo()
        for rec in self:
            if rec.sector_id:
                domain = [('sector_id', '=', rec.sector_id.id)]
            elif rec.society_id:
                domain = [('sector_id.society_id', '=', rec.society_id.id)]
            else:
                domain = []
            rec.has_streets = bool(Street.search_count(domain, limit=1))

    @api.onchange('house_id')
    def onchange_house_id(self):
        for rec in self:
            if not rec.house_id:
                rec.partner_id = False
                rec.category_id = False
                rec.unit_category_type_id = False
                rec.size_id = False
                rec.unit_class_id = False
                rec.file_id = False
                continue
            file = rec.house_id._get_maintenance_file()
            rec.partner_id = file.membership_id.partner_id.id
            rec.category_id = (file.category_id or rec.house_id.category_id).id
            rec.unit_category_type_id = (file.unit_category_type_id or rec.house_id.unit_category_type_id).id
            rec.size_id = (file.size_id or rec.house_id.size_id).id
            rec.unit_class_id = (file.unit_class_id or rec.house_id.unit_class_id).id
            rec.file_id = file.id

    def get_maintenance_inquiry(self):
        for rec in self:
            if rec.house_id and not rec.file_id:
                rec.onchange_house_id()
            rec.maintenance_inquiry_line_ids.unlink()
            if rec.house_id and rec.file_id:
                set_date = '2023-11-01'
                history = rec.file_id.maintenance_history_ids.filtered(lambda l: str(l.date) >= set_date)
                invoice_ids = [i for i in history.invoice_id.ids if i]
                bills = {}
                if invoice_ids:
                    for bill in self.env['maintenance.bill'].sudo().search([
                        '|', '|', ('invoice_id', 'in', invoice_ids),
                        ('utility_invoice_id', 'in', invoice_ids),
                        ('electricity_invoice_id', 'in', invoice_ids),
                    ]):
                        for inv in (bill.invoice_id, bill.utility_invoice_id, bill.electricity_invoice_id):
                            if inv:
                                bills[inv.id] = bill
                for line in history.sorted(lambda l: (l.date, l.id), reverse=True):
                    bill = bills.get(line.invoice_id.id) if line.invoice_id else None
                    self.env['maintenance.inquiry.line'].sudo().create({
                        'date': line.date,
                        'amount': line.amount,
                        'installment_number': line.installment_number,
                        'invoice_created': line.invoice_created,
                        'invoice_id': line.invoice_id.id if line.invoice_id else False,
                        'payment_date': line.payment_date or self._invoice_payment_date(line.invoice_id),
                        'description': self._line_description(line, bill),
                        'amount_paid': line.amount_paid,
                        'residual': line.residual,
                        'payment_status': line.payment_status,
                        'state': line.state,
                        'maintenance_inquiry_wizard_id': rec.id,
                    })
        return {
            'name': _('House Statement Inquiry'),
            'context': self.env.context,
            'view_mode': 'form',
            'res_model': self._name,
            'res_id': self.id,
            'type': 'ir.actions.act_window',
            'target': 'new',
        }

    @api.model
    def _line_description(self, history, bill):
        kind = dict(history._fields['charge_type']._description_selection(self.env)).get(history.charge_type)
        return ' - '.join(filter(None, [kind, history.date and history.date.strftime('%b-%Y'), bill.name if bill else '']))

    @api.model
    def _invoice_payment_date(self, invoice):
        if not invoice or invoice.payment_state not in ('paid', 'in_payment', 'partial'):
            return False
        receivable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type in ('asset_receivable', 'liability_payable')
        )
        counterparts = (
            receivable.matched_credit_ids.credit_move_id | receivable.matched_debit_ids.debit_move_id
        ) - receivable
        return max(counterparts.mapped('date')) if counterparts else False

    def _report_company(self):
        self.ensure_one()
        return (
            self.maintenance_inquiry_line_ids.invoice_id.company_id[:1]
            or self.society_id.company_id
            or self.env.company
        )

    def _report_totals(self):
        self.ensure_one()
        far_future = fields.Date.to_date('9999-12-31')
        total_due = (
            sum(self.file_id.sudo()._maintenance_arrears(t, far_future) for t in ('utility', 'electricity'))
            if self.file_id else sum(self.maintenance_inquiry_line_ids.mapped('residual'))
        )
        return {
            'amount': sum(self.maintenance_inquiry_line_ids.mapped('amount')),
            'paid': sum(self.maintenance_inquiry_line_ids.mapped('amount_paid')),
            'due': total_due,
        }

    def print_pdf(self):
        self.ensure_one()
        return self.env.ref('society_maintenance.action_maintenance_inquiry_report').report_action(self)


class MaintenanceInquiryLines(models.TransientModel):
    _name = 'maintenance.inquiry.line'
    _description = 'Maintenance Inquiry Lines'

    maintenance_inquiry_wizard_id = fields.Many2one('maintenance.inquiry.wizard', ondelete='cascade')
    date = fields.Date(string='Date')
    amount = fields.Float(string='Amount')
    installment_number = fields.Integer(string='Sr. No')
    invoice_created = fields.Boolean(default=False)
    invoice_id = fields.Many2one('account.move', string='Invoice#')
    description = fields.Char()
    state = fields.Char(string='Invoice Status')
    payment_date = fields.Date('Payment Date')
    amount_paid = fields.Float('Amount Paid')
    residual = fields.Float('Amount Due')
    payment_status = fields.Selection(
        selection=[
            ('not_paid', 'Not Paid'),
            ('in_payment', 'In Payment'),
            ('paid', 'Paid'),
            ('cancel', 'Cancelled'),
            ('partial', 'Partially Paid'),
            ('reversed', 'Reversed'),
            ('blocked', 'Blocked'),
            ('invoicing_legacy', 'Invoicing App Legacy'),
        ],
        string='Status',
    )
