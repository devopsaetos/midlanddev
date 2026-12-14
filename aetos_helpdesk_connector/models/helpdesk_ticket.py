import base64
import json
import logging
import re
import uuid

import requests
from lxml import html
from markupsafe import Markup

from odoo import Command, api, fields, models

_logger = logging.getLogger(__name__)

TIMEOUT = 30
BATCH_SIZE = 50
MAX_ATTACHMENTS = 20
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_TOTAL_SIZE = 25 * 1024 * 1024
# Replies that will not change however often the same ticket is sent again.
REJECTED_STATUSES = (400, 413, 422)
LOCAL_FILE_URL = re.compile(r'^/web/(?:image|content)/(\d+)(?=[-/?]|$)')
STAGE_BY_STATUS = {
    'new': 'New',
    'in_progress': 'In Progress',
    'on_hold': 'On Hold',
    'solved': 'Solved',
    'cancelled': 'Cancelled',
}


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    aetos_state = fields.Selection([
        ('pending', 'Waiting to be Sent'),
        ('sent', 'Sent'),
        ('rejected', 'Rejected'),
    ], string='Aetos Status', readonly=True, copy=False, index=True, groups='base.group_user')
    aetos_ticket_ref = fields.Char(string='Aetos Ticket', readonly=True, copy=False, groups='base.group_user')
    aetos_external_ref = fields.Char(readonly=True, copy=False, groups='base.group_user')
    aetos_error = fields.Char(string='Aetos Last Error', readonly=True, copy=False, groups='base.group_user')
    aetos_remote_status = fields.Selection(
        list(STAGE_BY_STATUS.items()), string='Status at Aetos', readonly=True, copy=False, groups='base.group_user')
    aetos_remote_stage = fields.Char(string='Stage at Aetos', readonly=True, copy=False, groups='base.group_user')
    aetos_timesheet_ids = fields.One2many('aetos.helpdesk.timesheet', 'ticket_id', string='Aetos Timesheet',
                                          readonly=True, groups='base.group_user')
    aetos_timesheet_hours = fields.Float(string='Aetos Hours', compute='_compute_aetos_timesheet_hours',
                                         groups='base.group_user')

    @api.model_create_multi
    def create(self, vals_list):
        tickets = super().create(vals_list)
        connection = self.env['res.config.settings']._aetos_connection()
        if connection:
            queued = tickets.sudo().filtered(lambda ticket: ticket.team_id.aetos_send)
            for ticket in queued:
                ticket.write({'aetos_state': 'pending', 'aetos_external_ref': str(uuid.uuid4())})
            if queued:
                self.env.ref('aetos_helpdesk_connector.ir_cron_send_tickets').sudo()._trigger()
        return tickets

    def _compute_aetos_timesheet_hours(self):
        for ticket in self:
            ticket.aetos_timesheet_hours = sum(ticket.sudo().aetos_timesheet_ids.mapped('unit_amount'))

    def write(self, vals):
        sent = self.browse()
        if 'description' in vals or 'team_id' in vals:
            sent = self.sudo().filtered(lambda ticket: ticket.aetos_state == 'sent')
        before = {ticket.id: (ticket.description, ticket.team_id) for ticket in sent}
        res = super().write(vals)
        changed = sent.filtered(lambda ticket: (ticket.description, ticket.team_id) != before[ticket.id])
        if changed:
            changed.write({'aetos_state': 'pending'})
            self.env.ref('aetos_helpdesk_connector.ir_cron_send_tickets').sudo()._trigger()
        return res

    def action_aetos_retry(self):
        self.filtered(lambda ticket: ticket.aetos_state in ('pending', 'rejected')).sudo().write(
            {'aetos_state': 'pending', 'aetos_error': False})
        self.env.ref('aetos_helpdesk_connector.ir_cron_send_tickets').sudo()._trigger()

    @api.model
    def _cron_send_to_aetos(self):
        connection = self.env['res.config.settings']._aetos_connection()
        if not connection:
            return
        # Least recently tried first, so failing tickets cannot starve new ones.
        tickets = self.with_context(active_test=False).search(
            [('aetos_state', '=', 'pending')], order='write_date, id', limit=BATCH_SIZE)
        cron = self.env['ir.cron']
        cron._commit_progress(remaining=len(tickets))
        for ticket in tickets:
            if ticket.try_lock_for_update() and ticket.aetos_state == 'pending':
                ticket._aetos_send(connection)
            if not cron._commit_progress(1):
                break

    def _aetos_apply_status(self, status, move_stage=True):
        self.ensure_one()
        # Only a change made at Aetos moves the ticket, so a repeated message keeps a stage set here.
        if status not in STAGE_BY_STATUS or status == self.aetos_remote_status:
            return
        values = {'aetos_remote_status': status}
        if move_stage:
            stage = self.team_id.stage_ids.filtered(
                lambda stage: stage.with_context(lang='en_US').name == STAGE_BY_STATUS[status])[:1]
            if not stage:
                _logger.warning('Team %s has no stage "%s".', self.team_id.name, STAGE_BY_STATUS[status])
                return
            values['stage_id'] = stage.id
        self.write(values)
        if status == 'solved':
            self._aetos_notify_solved()

    def _aetos_apply_stages(self, stage, stages):
        """Give the team every stage Aetos uses, then move the ticket when its stage changed at Aetos."""
        self.ensure_one()
        if not self.team_id:
            return
        for info in stages:
            self.team_id._aetos_stage(info)
        if stage and stage['name'] != self.aetos_remote_stage:
            self.write({'stage_id': self.team_id._aetos_stage(stage).id, 'aetos_remote_stage': stage['name']})

    def _aetos_apply_timesheets(self, lines):
        """Replace the copy of the Aetos timesheet with the full list Aetos sent."""
        self.ensure_one()
        existing = {line.aetos_ref: line for line in self.sudo().aetos_timesheet_ids}
        commands = []
        for line in lines:
            values = {
                'aetos_ref': line['ref'],
                'date': line['date'],
                'job_title': line['job_title'],
                'name': line['description'],
                'unit_amount': line['hours'],
            }
            record = existing.pop(line['ref'], None)
            if not record:
                commands.append(Command.create(values))
            elif any(record[key] != value for key, value in values.items() if key != 'date') \
                    or fields.Date.to_string(record.date) != values['date']:
                commands.append(Command.update(record.id, values))
        commands += [Command.delete(record.id) for record in existing.values()]
        if commands:
            self.sudo().write({'aetos_timesheet_ids': commands})

    def _aetos_notify_solved(self):
        """Tell the creator, assignee and team in their chat with OdooBot; a chat sends no email."""
        self.ensure_one()
        bot = self.env.ref('base.partner_root')
        body = Markup('Ticket %s has been solved by Aetos.') % self._get_html_link(
            title='#%s - %s' % (self.ticket_ref or self.id, self.name))
        users = (self.create_uid | self.user_id | self.team_id.member_ids).filtered(
            lambda user: user.active and not user.share and user.partner_id != bot)
        for user in users:
            chat = self.env['discuss.channel'].with_user(user)._get_or_create_chat(bot.ids)
            chat.sudo().message_post(
                body=body, author_id=bot.id, message_type='comment', subtype_xmlid='mail.mt_comment')

    def _aetos_send(self, connection):
        self.ensure_one()
        try:
            response = requests.post(
                connection['url'],
                json=self._aetos_payload(),
                headers={'Authorization': 'Bearer %s' % connection['token']},
                timeout=TIMEOUT,
                allow_redirects=False,
            )
        except requests.RequestException as error:
            self._aetos_failed('Could not reach Aetos: %s' % type(error).__name__)
            return
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code == 200 and body.get('ticket_ref'):
            # Starting from 'new' keeps a stage already moved here until Aetos really changes it.
            self.write({'aetos_state': 'sent', 'aetos_ticket_ref': body['ticket_ref'], 'aetos_error': False,
                        'aetos_remote_status': self.aetos_remote_status or 'new'})
        else:
            self._aetos_failed(
                'HTTP %s: %s' % (response.status_code, body.get('error') or 'unexpected reply'),
                rejected=response.status_code in REJECTED_STATUSES)

    def _aetos_failed(self, message, rejected=False):
        _logger.warning('Ticket %s not sent to Aetos. %s', self.id, message)
        self.write({'aetos_state': 'rejected' if rejected else 'pending', 'aetos_error': message[:500]})

    def _aetos_payload(self):
        self.ensure_one()
        description = str(self.description or '')
        root = None
        files = self.env['ir.attachment']
        if any(marker in description for marker in ('<img', '/web/', 'o_file_box')):
            root = html.fragment_fromstring(description, create_parent='div')
            files = self._aetos_link_files(root)
        attachments, skipped = self._aetos_attachments(files)
        if root is not None:
            sent_size = sum(len(attachment['data']) for attachment in attachments) * 3 // 4
            skipped += self._aetos_embed_images(root, MAX_TOTAL_SIZE - sent_size)
            description = (root.text or '') + ''.join(html.tostring(child, encoding='unicode') for child in root)
        return {
            'external_ref': self.aetos_external_ref,
            'client_ticket_ref': self.ticket_ref or str(self.id),
            'subject': self.name,
            'team_name': self.team_id.with_context(lang='en_US').name or '',
            'description': description,
            'priority': self.priority or '0',
            'reporter_name': self.partner_name or self.partner_id.name or '',
            'reporter_email': self.partner_email or '',
            'attachments': attachments,
            'skipped_attachments': skipped,
        }

    def _aetos_linked_attachment(self, attachment_id):
        """Attachment linked in the description, only when it belongs to this ticket.

        One added before the first save has no res_id. Anything else linked in the
        text belongs to another record and must not leave this database.
        """
        record = self.env['ir.attachment'].sudo().browse(int(attachment_id or 0)).exists()
        if record.res_model == self._name and record.res_id in (0, self.id) and record.type == 'binary':
            return record
        return record.browse()

    def _aetos_link_files(self, root):
        """Turn file links into placeholders that Aetos points to its own copy."""
        files = self.env['ir.attachment'].sudo()
        for box in root.xpath('.//*[contains(concat(" ", normalize-space(@class), " "), " o_file_box ")]'):
            attachment_id = box.get('data-attachment-id')
            if not attachment_id and box.get('data-embedded-props'):
                attachment_id = json.loads(box.get('data-embedded-props')).get('fileData', {}).get('id')
            record = self._aetos_linked_attachment(attachment_id)
            if not record:
                continue
            link = box.makeelement('a', {'href': '#aetos-file-%s' % record.id})
            link.text = record.name
            link.tail = box.tail
            box.getparent().replace(box, link)
            files |= record
        for link in root.xpath('.//a[@href]'):
            match = LOCAL_FILE_URL.match(link.get('href'))
            record = match and self._aetos_linked_attachment(match.group(1))
            if record:
                link.set('href', '#aetos-file-%s' % record.id)
                files |= record
        return files

    def _aetos_embed_images(self, root, size_left):
        """Embed the pictures: their links only work on this database."""
        skipped = []
        for image in root.iter('img'):
            match = LOCAL_FILE_URL.match(image.get('src') or '')
            record = match and self._aetos_linked_attachment(match.group(1))
            if not record or not (record.mimetype or '').startswith('image/'):
                continue
            if record.file_size > min(MAX_ATTACHMENT_SIZE, size_left):
                skipped.append(record.name)
                continue
            size_left -= record.file_size
            image.set('src', 'data:%s;base64,%s' % (record.mimetype, base64.b64encode(record.raw or b'').decode()))
        return skipped

    def _aetos_attachments(self, files):
        records = files | self.env['ir.attachment'].sudo().search([
            ('res_model', '=', self._name), ('res_id', '=', self.id), ('type', '=', 'binary'),
        ], order='id')
        attachments, skipped, total = [], [], 0
        for record in records:
            size = record.file_size
            if len(attachments) >= MAX_ATTACHMENTS or size > MAX_ATTACHMENT_SIZE or total + size > MAX_TOTAL_SIZE:
                skipped.append(record.name)
                continue
            total += size
            attachment = {'name': record.name, 'data': base64.b64encode(record.raw or b'').decode()}
            if record in files:
                attachment['ref'] = record.id
            attachments.append(attachment)
        return attachments, skipped
