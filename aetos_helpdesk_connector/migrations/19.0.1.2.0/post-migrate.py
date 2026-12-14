from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # The record is noupdate, so removing it from the XML does not delete it.
    env = api.Environment(cr, SUPERUSER_ID, {})
    cron = env.ref('aetos_helpdesk_connector.ir_cron_sync_status', raise_if_not_found=False)
    if cron:
        cron.unlink()
