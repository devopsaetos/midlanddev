{
    'name': 'Construction Instruction',
    'version': '19.0.1.0.2',
    'category': 'Construction',
    'summary': 'Work instructions and quality checklists on construction tasks',
    'author': "Hassan Raza, Mubeen Amanat, Ateeb Shahid Baig",
    'website': "https://www.aetostechnology.com",
    'license': 'LGPL-3',
    'depends': [
        'project',
        'construction_costing',
        'sahar_custom_reports',  # Sahar letterhead + paper format of the Instruction PDF
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/data.xml',
        'views/task_instruction_views.xml',
        'views/project_task_views.xml',
        'views/menus.xml',
        'report/task_instruction_report.xml',
    ],
    'installable': True,
    'application': False,
}
