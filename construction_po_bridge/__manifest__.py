{
    'name': 'Construction PO Bridge',
    'version': '19.0.1.0.3',
    'category': 'Construction',
    'summary': 'Links Purchase Orders and Vendor Bills to construction tasks and cost sheets',
    'author': "Hassan Raza, Mubeen Amanat, Ateeb Shahid Baig",
    'website': "https://www.aetostechnology.com",
    'license': 'LGPL-3',
    'depends': [
        'construction_subcontracting',
        'purchase',
        'account',
        'society_maintenance',  # view anchors on account.move.is_maintenance_batch
    ],
    'data': [
        'views/purchase.xml',
        'views/account_move.xml',
        'views/project_task.xml',
        'views/costing_management.xml',

    ],

    'installable': True,
    'application': False,
}
