# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Payments become lines (a request can be paid in parts). Each request already paid gets one
    line for what was released. Released less than requested -> Partially Paid, so the rest can
    still be paid; the next payment defaults to the remaining amount."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    requests = env['petty.cash.request'].search([('payment_id', '!=', False), ('release_ids', '=', False)])
    for request in requests:
        payment = request.payment_id
        env['petty.cash.release'].create({
            'request_id': request.id,
            'date': request.payment_date or payment.date or request.date,
            'amount': request.payment_amount or payment.amount,
            'payment_id': payment.id,
            'payment_journal_id': (request.payment_journal_id or payment.journal_id).id,
            'paid_by_id': request.paid_by_id.id or payment.create_uid.id,
        })
    for request in requests.filtered(lambda r: r.state == 'paid'):
        remaining = request.remaining_amount
        partial = request.currency_id.compare_amounts(remaining, 0) > 0
        # plain SQL-free write without the "paid request cannot be changed" guard
        request.with_context(tracking_disable=True)._write({
            'state': 'partial' if partial else 'paid',
            'payment_amount': remaining if partial else 0.0,
            'payment_date': None,
        })
