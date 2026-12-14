# -*- coding: utf-8 -*-
{
    'name': 'Construction Dashboard',
    'version': '19.0.1.3.0',
    'category': 'Construction',
    'summary': 'Unified dashboard for construction projects, tasks, budgets, cost sheets, subcontracts, purchase orders, vendor bills, inspections and instructions',
    'description': """
Construction Dashboard
=======================

A single operational dashboard for the Construction app: Projects with their Tasks,
Cost Sheets, Project/Task Budgets, Subcontracts, Purchase Orders, Vendor Bills,
Inspections and Task Instructions, as
colorful KPI tiles and bar charts - including Budget vs Actual (Material / Labour /
Overhead) per project and per task, and material issued / consumed / remaining at site.

This module adds no new business models - it is a read/navigate layer over
project.project, project.task, task.cost.sheet, project.budget, task.budget,
task.subcontract, purchase.order, account.move, task.inspection and
task.instruction.details, exposed as the first entry under
the Construction app menu. Every tile, bar and row drills through to the real Odoo
list/form view for that record.
""",
    'author': "Hassan Raza, Mubeen Amanat, Ateeb Shahid Baig",
    'website': "https://www.aetostechnology.com",
    'license': 'LGPL-3',
    'depends': [
        'project',
        'construction_po_bridge',
        'construction_budget',
        'construction_cost_control',
        'construction_inspection',
        'construction_instruction',
    ],
    'data': [
        'views/dashboard_views.xml',
        'views/menuitems.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'construction_dashboard/static/src/js/construction_dashboard.js',
            'construction_dashboard/static/src/js/construction_dashboard.xml',
            'construction_dashboard/static/src/scss/construction_dashboard.scss',
        ],
    },
    'installable': True,
    'application': False,
}
