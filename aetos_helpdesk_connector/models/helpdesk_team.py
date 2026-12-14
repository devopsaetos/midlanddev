from odoo import Command, api, fields, models


class HelpdeskTeam(models.Model):
    _inherit = 'helpdesk.team'

    aetos_send = fields.Boolean(string='Send Tickets to Aetos', copy=False)
    aetos_managed = fields.Boolean(string='Team from Aetos', readonly=True, copy=False,
                                   help='Created and kept up to date by Aetos.')
    aetos_team_ref = fields.Integer(readonly=True, copy=False, index=True)

    def _aetos_stage(self, info):
        """Stage of this team named like the Aetos stage; created and added to the team when missing."""
        self.ensure_one()
        team = self.sudo()
        key = info['name'].strip().casefold()
        stage = team.stage_ids.with_context(lang='en_US').filtered(
            lambda stage: (stage.name or '').strip().casefold() == key)[:1]
        if not stage:
            Stage = self.env['helpdesk.stage'].sudo().with_context(lang='en_US')
            stage = Stage.search([('name', '=ilike', info['name'].strip())], order='id', limit=1)
            if not stage:
                stage = Stage.create({'name': info['name'].strip(), 'sequence': info['sequence'], 'fold': info['closed']})
            team.write({'stage_ids': [Command.link(stage.id)]})
        return stage

    @api.model
    def _aetos_sync_teams(self, teams):
        """Build the teams Aetos sent, with their stages, in the main company.

        A team that Aetos no longer has is archived here, but only one Aetos created.
        """
        Team = self.sudo().with_context(active_test=False, lang='en_US')
        company = self.env.company
        existing = Team.search([('company_id', '=', company.id)])
        kept = Team.browse()
        for info in teams:
            key = info['name'].casefold()
            # The Aetos id follows a renamed team; the name finds a team made here before.
            team = info['ref'] and existing.filtered(lambda team: team.aetos_team_ref == info['ref'])[:1]
            if not team:
                team = existing.filtered(
                    lambda team: not team.aetos_team_ref and (team.name or '').strip().casefold() == key)[:1]
            if not team:
                team = Team.create({
                    'name': info['name'],
                    'company_id': company.id,
                    'aetos_send': True,
                    'aetos_managed': True,
                    'aetos_team_ref': info['ref'],
                    'stage_ids': [Command.set([])],
                })
            else:
                values = {'active': True, 'aetos_managed': True, 'aetos_team_ref': info['ref'], 'name': info['name']}
                values = {key: value for key, value in values.items() if team[key] != value}
                if values:
                    team.write(values)
            for stage in info['stages']:
                team._aetos_stage(stage)
            kept |= team
        (existing.filtered('aetos_managed') - kept).filtered('active').write({'active': False})
