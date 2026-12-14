# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    # The journal entry of a site consumption (Stock Transaction). Its CWIP line carries the
    # Cost Sheet / Project / Stage / Cost Category so it shows against the project's GL account,
    # but the Cost Sheet already counts that consumption from the Stock Transaction: an entry
    # marked here is never counted again as a Misc journal entry. Copied to its reversal.
    cc_consumption_entry = fields.Boolean(
        string='Site Consumption Entry', readonly=True, index=True,
        help='Journal entry of a Stock Transaction consumption: its cost reaches the Cost Sheet '
             'from the Stock Transaction, not from this entry.')
