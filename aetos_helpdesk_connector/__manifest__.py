{
    'name': 'Aetos Helpdesk Connector',
    'summary': 'Send helpdesk tickets to Aetos support and get their teams, stage, status and timesheets back',
    'version': '19.0.1.6.1',
    'author': 'Aetos Technology',
    'depends': ['helpdesk'],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'views/res.config_setting.xml',
        'views/helpdesk_ticket_views.xml',
        'views/helpdesk_team_views.xml',
    ],
    'license': 'LGPL-3',
}
