# -*- coding: utf-8 -*-


def migrate(cr, version):
    """New Payment Amount: take it from the posted payment, else (approved, not paid yet) the
    full request amount."""
    cr.execute("""
        UPDATE petty_cash_request r
           SET payment_amount = p.amount
          FROM account_payment p
         WHERE p.id = r.payment_id
           AND r.payment_amount IS NULL
    """)
    cr.execute("""
        UPDATE petty_cash_request
           SET payment_amount = request_amount
         WHERE payment_amount IS NULL
           AND state IN ('approve', 'paid')
    """)
