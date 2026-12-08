import os

from odoo import models


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    def get_ribbon_info(self):
        stage = os.environ.get('ODOO_STAGE', '')

        """
        if stage == 'main':
            label2 = 'Main'
            #return False  # hard stop — never show on prod
        """
        dbname = (self.env.cr.dbname or '').lower()
        if 'main' in dbname:
            label = 'PRODUCTION'
        elif 'staging' in dbname:
            label = 'STAGING'
            """
        elif ('post_prod' in dbname or 'postprod' in dbname
              or 'staging' in dbname or stage in ('post_prod', 'postprod', 'staging')):
            label = 'POST_PROD'
        elif stage == 'dev':
            label = 'DEV'
            """
        else:
            return False

        return {'label': label, 'color': '#D9291C'}
