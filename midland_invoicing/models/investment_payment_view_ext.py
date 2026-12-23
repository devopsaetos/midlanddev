# -*- coding: utf-8 -*-
from odoo import fields, models


class InvestmentPaymentViewExt(models.Model):
    _inherit = 'investment.payment.view'

    midland_payment_id = fields.Many2one('midland.payment', string='Midland Payment')

    def _payment_view_branches(self):
        return super()._payment_view_branches() + ["""
                    -- receive_payment()'s auto-payment path (midland_invoicing) -
                    -- these never go through account.payment at all, so the old
                    -- branch never picked them up. One row per invoice
                    -- actually paid (not per payment), matching the old flow's
                    -- per-invoice granularity for a payment covering several.
                    select
                        mp.date as payment_date,
                        -- leftover on the payment as a whole (amount received
                        -- minus what's actually been applied across all of its
                        -- invoice lines) - not a per-line residual, since a
                        -- single midland.payment can cover several invoices;
                        -- every row for this payment shows the same figure.
                        (mp.payment_amount - COALESCE(applied.total_paid, 0)) as payment_amount_residual,
                        mp.investment_id as investment_id,
                        NULL::integer as payment_id,
                        mp.id as midland_payment_id,
                        mpl.payment_amount as payment_amount,
                        mi.jv_id as move_id,
                        (select mil.product_id from midland_invoice_line mil
                         where mil.invoice_id = mi.id
                         order by mil.id asc limit 1) as product_id
                    from midland_payment mp
                    inner join midland_payment_line mpl on mpl.payment_id = mp.id
                    inner join midland_invoice mi on mi.id = mpl.invoice_id
                    left join (
                        select payment_id, sum(coalesce(payment_amount_paid, payment_amount, 0)) as total_paid
                        from midland_payment_line
                        group by payment_id
                    ) applied on applied.payment_id = mp.id
                    where mp.investment_id is not null and mp.state != 'cancelled'
        """]
