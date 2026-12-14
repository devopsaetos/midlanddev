from odoo import api, fields, models



class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    aetos_helpdesk_url = fields.Char(string='Aetos URL', config_parameter='aetos_helpdesk_connector.url')
    aetos_helpdesk_token = fields.Char(string='Aetos Token', config_parameter='aetos_helpdesk_connector.token')

    def set_values(self):
        params = self.env['ir.config_parameter'].sudo()
        keys = ('aetos_helpdesk_connector.url', 'aetos_helpdesk_connector.token')
        before = [params.get_param(key) for key in keys]
        super().set_values()
        # Lock the connection to this database, so a duplicated database stays silent
        # until somebody enters the URL or token there on purpose.
        if before != [params.get_param(key) for key in keys] or not params.get_param('aetos_helpdesk_connector.db_uuid'):
            params.set_param('aetos_helpdesk_connector.db_uuid', params.get_param('database.uuid'))

    @api.model
    def _aetos_connection(self):
        params = self.env['ir.config_parameter'].sudo()
        url = (params.get_param('aetos_helpdesk_connector.url') or '').strip().rstrip('/')
        token = (params.get_param('aetos_helpdesk_connector.token') or '').strip()
        locked_uuid = params.get_param('aetos_helpdesk_connector.db_uuid')
        if not url or not token or locked_uuid != params.get_param('database.uuid'):
            return None
        return {
            'url': url + '/aetos_helpdesk/v1/ticket',
            'token': token,
        }
