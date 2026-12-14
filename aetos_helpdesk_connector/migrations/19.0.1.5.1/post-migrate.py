def migrate(cr, version):
    # Employee names of Aetos must not stay here: the timesheet now carries the job title only.
    cr.execute('ALTER TABLE aetos_helpdesk_timesheet DROP COLUMN IF EXISTS employee_name')
