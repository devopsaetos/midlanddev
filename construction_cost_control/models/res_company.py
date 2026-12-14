# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    # Where a Cost Sheet's Actual Material comes from. Labour / Overhead are always
    # posted vendor bills; Material is either consumption at site or the vendor bill,
    # never both, so nothing is counted twice. Material not tracked in stock is never
    # consumed at site, so it always comes from the bill.
    construction_material_actual_source = fields.Selection([
        ('consumption', 'Site Consumption'),
        ('bill', 'Vendor Bill'),
    ], string='Material Actual From', default='bill', required=True)
    construction_budget_check = fields.Selection([
        ('none', 'No Check'),
        ('warning', 'Warning Only'),
        ('block', 'Block (Project Budget Manager can confirm)'),
    ], string='Bill Budget Check', default='warning', required=True)
    construction_material_account_id = fields.Many2one(
        'account.account', string='Material Expense / WIP Account', check_company=True)
    construction_labour_account_id = fields.Many2one(
        'account.account', string='Labour Expense / WIP Account', check_company=True)
    construction_overhead_account_id = fields.Many2one(
        'account.account', string='Overhead Expense / WIP Account', check_company=True)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    construction_material_actual_source = fields.Selection(
        related='company_id.construction_material_actual_source', readonly=False)
    construction_budget_check = fields.Selection(related='company_id.construction_budget_check', readonly=False)
    construction_material_account_id = fields.Many2one(
        related='company_id.construction_material_account_id', readonly=False)
    construction_labour_account_id = fields.Many2one(
        related='company_id.construction_labour_account_id', readonly=False)
    construction_overhead_account_id = fields.Many2one(
        related='company_id.construction_overhead_account_id', readonly=False)
