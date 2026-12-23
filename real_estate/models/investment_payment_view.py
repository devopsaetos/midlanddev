from odoo import fields, models, api,tools


class InvestmentPaymentView(models.Model):
    _name = 'investment.payment.view'
    _description = 'Investment Payment View'
    _auto = False


    payment_date = fields.Date()
    payment_id = fields.Many2one('account.payment')
    # midland_payment_id (Many2one to midland.payment) and the SQL branch
    # that fills it are added by
    # midland_invoicing/models/investment_payment_view_ext.py - real_estate
    # can't depend on midland_invoicing (midland_invoicing -> land_development
    # -> real_estate), so here the column is always NULL.
    move_id = fields.Many2one('account.move')
    # Which product.realestate (Booking/Confirmation Amount/Balloon Payment/...)
    # this payment's invoice was actually raised for - property_invoice_type
    # only distinguishes "Investment" vs "Investment Installment" broadly, not
    # which specific installment this was, so the product is the real signal
    # of "what type of invoice" this payment settled.
    product_id = fields.Many2one('product.realestate', string='Invoice Type')
    payment_amount = fields.Float()
    payment_amount_residual = fields.Float()

    investment_id = fields.Many2one('investment')

    def _payment_view_branches(self):
        """SQL SELECTs unioned into this view. Each must return the columns
        payment_date, payment_amount_residual, investment_id, payment_id,
        midland_payment_id, payment_amount, move_id, product_id.

        real_estate only knows its own tables, so it returns the old
        account.payment flow. midland_invoicing (which depends on
        real_estate, so real_estate can't depend on it back) extends this to
        add its midland_payment branch - see
        midland_invoicing/models/investment_payment_view_ext.py.
        """
        return ["""
                    -- old flow: plain account.payment linked straight to the deal
                    select
                        pay.date as payment_date,
                        pay.amount_residual as payment_amount_residual,
                        i.id as investment_id,
                        pay.id as payment_id,
                        NULL::integer as midland_payment_id,
                        COALESCE(multi.payment_amount, pay.amount) as payment_amount,
                        multi.invoice_id as move_id,
                        NULL::integer as product_id
                    from investment i
                    inner join account_payment pay on i.id = pay.investment_id and pay.state = 'paid'
                    left join multi_invoice_payment multi on pay.id = multi.payment_id
        """]

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        branches = "\n union all \n".join(self._payment_view_branches())
        self.env.cr.execute('''
               CREATE OR REPLACE VIEW %s AS (
               select
                    row_number() over () as id,
                    payment_date, payment_amount_residual, investment_id,
                    payment_id, midland_payment_id, payment_amount, move_id, product_id
               from (
                    %s
               ) combined
               )''' % (self._table, branches))
