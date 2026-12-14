# -*- coding: utf-8 -*-
"""Existing site consumptions: book their journal entries on the Cost Sheet like new ones
(stock.transaction.line._cc_link_cost_entry) - the cost (CWIP) line gets the Cost Sheet,
Project, Task, Stage and Cost Category Material, and the entry is marked as a site
consumption entry so the Cost Sheet does not count it a second time."""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    lines = env['stock.transaction.line'].search([
        ('task_cost_sheet_id', '!=', False), ('cost_move_id', '!=', False)])
    lines._cc_link_cost_entry()
    _logger.info('Linked the journal entries of %s site consumption lines to their Cost Sheets: %s',
                 len(lines), ', '.join(sorted(set(lines.cost_move_id.mapped('name')))))
