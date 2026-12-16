# -*- coding: utf-8 -*-
{
    'name': 'Construction Cost Control',
    'version': '19.0.1.4.7',
    'category': 'Construction',
    'summary': 'Budget vs actual per Project / Task / category: labour & overhead from vendor bills, '
               'material from site consumption',
    'description': """
Integrates the construction suite into one costing flow:

* Cost Sheet: Budgeted (from the Task Budget), Actual, Variance and % Consumed per
  category (Material / Labour / Overhead), plus billed / paid / due.
* Labour & Overhead actuals = posted vendor bill lines linked to the Cost Sheet.
* Misc journal entries: Project / Stage / Task / Cost Sheet on the header (copied to the
  debit lines) and Cost Category on the lines; posted ones count as Actual in every
  category, material included (old material that never went through stock).
* Material actual = consumption at the site (Stock Transaction), not the issue to site -
  or the posted vendor bills, per the company setting. Material bill lines of products
  that are not tracked in stock (sand, sirki ...) always count from the bill.
* Cost Category (Material / Labour / Overhead) on the product, taken by bill / PO lines.
* Material Issue (warehouse -> site) carries Project / Task; consumption can be cancelled,
  reversing its stock move, cost entry and Cost Sheet impact.
* Budget vs Actual and site material (Issued / Consumed / Remaining) reports.
* Vendor bills / POs: Cost Sheet, Project, Task on header and lines with auto-fill from
  the Cost Sheet (item, unit, budget rate, account, analytic), budget / billed / remaining
  per line and a warning or block on Confirm when a line exceeds the remaining budget.
""",
    'author': "Hassan Raza, Mubeen Amanat, Ateeb Shahid Baig",
    'website': "https://www.aetostechnology.com",
    'license': 'LGPL-3',
    'depends': [
        'construction_budget',
        'construction_po_bridge',
        'construction_stock_bridge',
        'construction_reports',
        'stock_account',
        # transport etc. added to stock value as Landed Cost is not counted again from the bill
        'stock_landed_costs',
    ],
    'data': [
        'security/groups.xml',
        'security/ir.model.access.csv',
        'views/task_cost_sheet_views.xml',
        'views/account_move_views.xml',
        'views/purchase_views.xml',
        'views/res_config_settings_views.xml',
        'wizard/budget_warning_views.xml',
        'views/project_views.xml',
        'views/project_task_type_views.xml',
        'views/stock_views.xml',
        'views/product_views.xml',
        'report/cost_analysis_views.xml',
        'report/site_material_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
