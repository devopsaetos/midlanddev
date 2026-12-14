{
    'name': 'Construction Inspection',
    'version': '19.0.1.0.1',
    'category': 'Construction',
    'summary': 'Inspections for construction projects and tasks (types, results, checklist lines, photos, PDF)',
    'author': "Hassan Raza, Mubeen Amanat, Ateeb Shahid Baig",
    'website': "https://www.aetostechnology.com",
    'license': 'LGPL-3',
    'depends': [
        'project',
        'construction_costing',
        'sahar_custom_reports',  # Sahar letterhead + paper format of the Inspection PDF
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/data.xml',
        'views/inspection_config_views.xml',
        'views/task_inspection_views.xml',
        'views/project_views.xml',
        'views/menus.xml',
        'report/task_inspection_report.xml',
    ],
    'installable': True,
    'application': False,
}
