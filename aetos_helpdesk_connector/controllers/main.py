import hashlib
import hmac
import json
import time

from odoo import SUPERUSER_ID, fields, http
from odoo.http import request

MAX_AGE = 300
# The full timesheet of a ticket comes with every update.
MAX_BODY = 1024 * 1024
MAX_TIMESHEET_LINES = 2000
MAX_STAGES = 50
MAX_TEAMS = 100


class AetosHelpdeskStatus(http.Controller):

    @http.route('/aetos_helpdesk/v1/status_update', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False, readonly=False, max_content_length=MAX_BODY)
    def status_update(self, **kwargs):
        env = request.env(user=SUPERUSER_ID)
        body = request.httprequest.get_data(as_text=True)
        if not self._is_from_aetos(env, body):
            return request.make_json_response({'error': 'Invalid signature.'}, status=401)
        try:
            payload = json.loads(body)
            external_ref, status = payload['external_ref'], payload['status']
        except (ValueError, KeyError, TypeError):
            external_ref = status = None
        if not isinstance(external_ref, str) or not external_ref or not isinstance(status, str):
            return request.make_json_response({'error': 'Invalid body.'}, status=422)
        timesheets = self._read_timesheets(payload.get('timesheets'))
        stage = self._read_stage(payload.get('stage'))
        raw_stages = payload.get('stages') or []
        if not isinstance(raw_stages, list) or len(raw_stages) > MAX_STAGES:
            raw_stages = [False]
        stages = [self._read_stage(info) for info in raw_stages]
        if timesheets is False or stage is False or any(not info for info in stages):
            return request.make_json_response({'error': 'Invalid timesheets or stages.'}, status=422)
        ticket = env['helpdesk.ticket'].with_context(active_test=False).search(
            [('aetos_external_ref', '=', external_ref)], limit=1)
        if ticket:
            if timesheets is not None:
                ticket._aetos_apply_timesheets(timesheets)
            if stage or stages:
                # Aetos sends its own stage: the status only records itself and notifies.
                ticket._aetos_apply_stages(stage, stages)
                ticket._aetos_apply_status(status, move_stage=False)
            else:
                ticket._aetos_apply_status(status)
        return request.make_json_response({'result': 'ok'})

    @http.route('/aetos_helpdesk/v1/teams', type='http', auth='public', methods=['POST'],
                csrf=False, save_session=False, readonly=False, max_content_length=MAX_BODY)
    def teams_update(self, **kwargs):
        env = request.env(user=SUPERUSER_ID)
        body = request.httprequest.get_data(as_text=True)
        if not self._is_from_aetos(env, body):
            return request.make_json_response({'error': 'Invalid signature.'}, status=401)
        try:
            teams = json.loads(body)['teams']
        except (ValueError, KeyError, TypeError):
            teams = None
        if not isinstance(teams, list) or len(teams) > MAX_TEAMS:
            return request.make_json_response({'error': 'Invalid body.'}, status=422)
        result = []
        for info in teams:
            name = info.get('name') if isinstance(info, dict) else None
            stages = info.get('stages') if isinstance(info, dict) else None
            if not isinstance(name, str) or not name.strip() or not isinstance(stages, list) or len(stages) > MAX_STAGES:
                return request.make_json_response({'error': 'Invalid team.'}, status=422)
            stages = [self._read_stage(stage) for stage in stages]
            if any(not stage for stage in stages):
                return request.make_json_response({'error': 'Invalid stage.'}, status=422)
            ref = info.get('ref')
            result.append({'ref': ref if isinstance(ref, int) else 0, 'name': name.strip()[:100], 'stages': stages})
        env['helpdesk.team']._aetos_sync_teams(result)
        return request.make_json_response({'result': 'ok'})

    def _read_stage(self, info):
        """Checked stage, None when Aetos sent none, False when it is invalid."""
        if info is None:
            return None
        if not isinstance(info, dict) or not isinstance(info.get('name'), str) or not info['name'].strip():
            return False
        sequence = info.get('sequence')
        return {
            'name': info['name'].strip()[:100],
            'sequence': sequence if isinstance(sequence, int) else 10,
            'closed': bool(info.get('closed')),
        }

    def _read_timesheets(self, lines):
        """Checked timesheet lines, None when Aetos sent none, False when they are invalid."""
        if lines is None:
            return None
        if not isinstance(lines, list) or len(lines) > MAX_TIMESHEET_LINES:
            return False
        result = []
        for line in lines:
            if not isinstance(line, dict) or not isinstance(line.get('ref'), int):
                return False
            try:
                day = fields.Date.to_string(fields.Date.to_date(line.get('date'))) if line.get('date') else False
                hours = float(line.get('hours') or 0.0)
            except (ValueError, TypeError):
                return False
            result.append({
                'ref': line['ref'],
                'date': day,
                'job_title': str(line.get('job_title') or '')[:200],
                'description': str(line.get('description') or '')[:1000],
                'hours': hours,
            })
        return result

    def _is_from_aetos(self, env, body):
        connection = env['res.config.settings']._aetos_connection()
        timestamp = request.httprequest.headers.get('X-Aetos-Timestamp', '')
        signature = request.httprequest.headers.get('X-Aetos-Signature', '')
        if not connection or not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_AGE:
            return False
        key = hashlib.sha256(connection['token'].encode()).hexdigest()
        expected = hmac.new(key.encode(), ('%s.%s' % (timestamp, body)).encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), signature.encode())
