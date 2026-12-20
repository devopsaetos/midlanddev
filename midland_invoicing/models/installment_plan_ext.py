# -*- coding: utf-8 -*-
from odoo import api, fields, models


class InstallmentPlanExt(models.Model):
    _inherit = 'installment.plan'

    midland_document_no = fields.Char(
        string='Document No.', compute='_compute_midland_document_no',
        help="Legacy invoice number, or the posted midland invoice number(s) "
             "for lines invoiced through midland_invoicing (which leave "
             "invoice_id/invoice empty).")

    payment_refs = fields.Char(
        string='Payment Ref', compute='_compute_payment_refs',
        help="Every confirmed payment received against this line, oldest first.")
    payment_dates = fields.Char(
        string='Payment Dates', compute='_compute_payment_refs',
        help="Dates of the payments in Payment Ref, in the same order.")

    def _compute_payment_refs(self):
        """One entry per payment: midland payments (through the line's
        midland invoice) and, for lines with an old account.move invoice,
        the account payments recorded against it."""
        lines = self.filtered('id')
        found = {}  # plan line id -> [(date, ref)]
        if lines:
            pay_lines = self.env['midland.payment.line'].sudo().search([
                ('invoice_id.installment_id', 'in', lines.ids),
                ('payment_id.state', '=', 'confirmed'),
            ], order='payment_date, id')
            for pl in pay_lines:
                if not (pl.payment_amount_paid or pl.payment_amount):
                    continue
                key = pl.invoice_id.installment_id.id
                entry = (pl.payment_id.date, pl.payment_id.name)
                if entry not in found.setdefault(key, []):
                    found[key].append(entry)
            moves = lines.mapped('invoice_id')
            if moves:
                multi = self.env['multi.invoice.payment'].sudo().search([
                    ('invoice_id', 'in', moves.ids),
                    ('payment_id', '!=', False),
                ], order='payment_date, id')
                by_move = {}
                for m in multi:
                    if m.payment_id.state in ('draft', 'canceled', 'rejected'):
                        continue
                    by_move.setdefault(m.invoice_id.id, []).append(
                        (m.payment_id.date, m.payment_id.name))
                for line in lines.filtered('invoice_id'):
                    for entry in by_move.get(line.invoice_id.id, []):
                        if entry not in found.setdefault(line.id, []):
                            found[line.id].append(entry)
        for rec in self:
            entries = sorted(found.get(rec.id, []), key=lambda e: (e[0] or fields.Date.today(), e[1] or ''))
            rec.payment_refs = ', '.join(ref or '' for _date, ref in entries)
            rec.payment_dates = ', '.join(
                fields.Date.to_date(d).strftime('%d/%m/%Y') if d else '' for d, _ref in entries)

    def _get_line_amount(self):
        """Amount of the plan line: "Create Manually" lines keep it in
        amount_manual (from the Percentage) and leave `amount` at 0."""
        self.ensure_one()
        return self.amount or self.amount_manual or 0.0

    def _compute_has_invoice(self):
        super()._compute_has_invoice()
        invoiced = self.env['midland.invoice'].sudo().search([
            ('installment_id', 'in', self._origin.ids),
            ('state', '!=', 'cancelled'),
        ]).installment_id
        for rec in self:
            rec.has_invoice = rec.has_invoice or rec._origin in invoiced

    @api.depends('invoice', 'invoice_id')
    def _compute_midland_document_no(self):
        invoices = self.env['midland.invoice'].sudo().search([
            ('installment_id', 'in', self.ids),
            ('state', '=', 'posted'),
        ])
        names = {}
        for inv in invoices:
            names.setdefault(inv.installment_id.id, []).append(inv.name)
        for rec in self:
            rec.midland_document_no = rec.invoice or ', '.join(names.get(rec.id, []))

    @api.depends('invoice_created', 'invoice_id', 'amount_paid')
    def _payment_date(self):
        """Lines invoiced through midland_invoicing have no invoice_id, so
        the base compute looks up multi.invoice.payment with
        invoice_id = False and picks up an unrelated payment's date (a paid
        Down Payment showing a date months before the actual payment). For
        those lines take the date of the latest confirmed midland payment
        instead; unpaid ones get no date.
        """
        super()._payment_date()
        midland_lines = self.filtered(lambda r: not r.invoice_id)
        if not midland_lines:
            return
        payment_lines = self.env['midland.payment.line'].sudo().search([
            ('invoice_id.installment_id', 'in', midland_lines.ids),
            ('payment_id.state', '=', 'confirmed'),
        ], order='payment_date, id')
        latest = {}
        for pl in payment_lines:
            latest[pl.invoice_id.installment_id.id] = pl.payment_date
        for rec in midland_lines:
            rec.payment_date = latest.get(rec.id) if rec.amount_paid > 0 else False
