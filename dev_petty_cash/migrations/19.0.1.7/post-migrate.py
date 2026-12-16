# -*- coding: utf-8 -*-


def migrate(cr, version):
    """Approve used to pay at once: approved requests that already have a payment are Paid now,
    dated with the payment's date. Approved requests without a payment wait for Pay."""
    cr.execute("""
        UPDATE petty_cash_request r
           SET state = 'paid',
               payment_date = COALESCE(r.payment_date, p.date, r.date),
               paid_by_id = COALESCE(r.paid_by_id, r.write_uid)
          FROM account_payment p
         WHERE p.id = r.payment_id
           AND r.state = 'approve'
    """)
