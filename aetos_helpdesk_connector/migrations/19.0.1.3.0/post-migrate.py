from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # The single "Team Sent to Aetos" setting became a checkbox on each team.
    env = api.Environment(cr, SUPERUSER_ID, {})
    param = env['ir.config_parameter'].search([('key', '=', 'aetos_helpdesk_connector.team_id')])
    if param:
        env['helpdesk.team'].browse(int(param.value or 0)).exists().aetos_send = True
        param.unlink()
