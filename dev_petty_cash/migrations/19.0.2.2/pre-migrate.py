# -*- coding: utf-8 -*-

# Request To / Request By / Employee move back from res.users to hr.employee: keep the old user
# ids aside, the new columns are filled in post-migrate. Only 19.0.2.0 / 19.0.2.1 stored users:
# coming from an older version the columns already hold employees and stay as they are.
COLUMNS = [
    ('petty_cash_request', 'request_to'),
    ('petty_cash_request', 'request_by'),
    ('petty_cash_expense', 'employee_id'),
    ('petty_cash_release', 'request_by'),
]


def migrate(cr, version):
    for table, column in COLUMNS:
        cr.execute("""
            SELECT 1
              FROM pg_constraint c
              JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
             WHERE c.contype = 'f'
               AND c.conrelid = to_regclass(%s)
               AND c.confrelid = 'res_users'::regclass
               AND a.attname = %s
        """, (table, column))
        if cr.fetchone():
            cr.execute('ALTER TABLE "%s" RENAME COLUMN "%s" TO "%s_res_users"' % (table, column, column))
