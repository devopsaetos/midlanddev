# -*- coding: utf-8 -*-

# the user's employee in the document's company, else any of its employees (active ones first)
EMPLOYEE_OF_USER = """
    (SELECT e.id FROM hr_employee e
      WHERE e.user_id = {table}.{column}_res_users
      ORDER BY e.company_id = {table}.company_id DESC, e.active DESC, e.id
      LIMIT 1)
"""


def column_exists(cr, table, column):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s", (table, column))
    return bool(cr.fetchone())


def migrate(cr, version):
    """Each user becomes its employee. A user without an employee leaves the field empty."""
    for table, column in [('petty_cash_request', 'request_to'), ('petty_cash_request', 'request_by'),
                          ('petty_cash_expense', 'employee_id')]:
        if not column_exists(cr, table, column + '_res_users'):
            continue  # it already held employees (see pre-migrate)
        cr.execute('UPDATE {table} SET {column} = {employee} WHERE {column}_res_users IS NOT NULL'.format(
            table=table, column=column, employee=EMPLOYEE_OF_USER.format(table=table, column=column)))
    cr.execute("""
        UPDATE petty_cash_release l
           SET request_by = r.request_by
          FROM petty_cash_request r
         WHERE r.id = l.request_id
    """)
    for table, column in [('petty_cash_request', 'request_to'), ('petty_cash_request', 'request_by'),
                          ('petty_cash_expense', 'employee_id'), ('petty_cash_release', 'request_by')]:
        cr.execute('ALTER TABLE "%s" DROP COLUMN IF EXISTS "%s_res_users"' % (table, column))
