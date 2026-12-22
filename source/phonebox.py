"""Optional PhoneBox bridge. Credentials and time tracking stay on this PC."""
import copy
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request


def port_number(value):
    value = int(value)
    if not 1 <= value <= 65535:
        raise ValueError('Port must be between 1 and 65535.')
    return value


def request(port, path, token=None, payload=None, *, method=None, extra_headers=None, with_headers=False):
    headers = {'Content-Type': 'application/json', **(extra_headers or {})}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(
        f'http://127.0.0.1:{port_number(port)}{path}', headers=headers,
        data=None if payload is None else json.dumps(payload).encode(), method=method)
    # Never send credentials through a system proxy or follow a redirect.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(req, timeout=2) as response:
        raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError('The local response is too large to read safely.')
        result = json.loads(raw) if raw else {}
        return (result, {k.lower(): v for k, v in response.headers.items()}) if with_headers else result


def run_action(data_dir, port, action, client_id=None):
    """One press makes one request. An uncertain write is never retried."""
    if action not in ('toggle', 'stop', 'show'):
        raise ValueError('Unknown PhoneBox action.')
    body = {}
    if action == 'toggle':
        if not re.fullmatch(r'[1-9][0-9]{0,9}', str(client_id)):
            raise ValueError('Choose a valid client number.')
        body['client_id'] = int(client_id)
    try:
        token = json.loads((Path(data_dir) / 'connection.json').read_text())['token']
    except (OSError, KeyError, ValueError):
        raise ValueError('Open ClientClock from this folder before using its PhoneBox buttons.') from None
    return request(port, '/v1/' + action, token, body)


def public_state(state):
    """Only publish the fields the phone needs; omit codes, notes and reports."""
    active = state.get('active')
    return {
        'schema': 1, 'online': True, 'sent_at': time.time(), 'now': state['now'],
        'clients': [{'id': c['id'], 'name': c['name']} for c in state['clients']],
        'active': None if not active else {
            k: active[k] for k in ('id', 'client_id', 'start')
        },
    }


def shortcut_settings(executable=None, app_path=None):
    executable = executable or sys.executable
    prefix = [] if getattr(sys, 'frozen', False) else [str(app_path or Path(__file__).with_name('app.py'))]
    result = []
    for action, label in [('toggle', 'ClientClock · client timer'), ('stop', 'ClientClock · stop timer'), ('show', 'ClientClock · open app')]:
        args = subprocess.list2cmdline(prefix + ['--phonebox-' + action])
        if action == 'toggle':
            args += ' {value}'
        row = {'id': 'clientclock-' + action, 'label': label, 'cmd': str(executable), 'args': args}
        if action == 'toggle':
            row['value'] = {'min': 1, 'max': 2147483647, 'step': 1}
        result.append(row)
    return result


def page_settings(html):
    return {'id': 'clientclock', 'name': 'ClientClock', 'icon': '◷', 'enabled': True,
            'widgets': [{'id': 'clientclock-panel', 'type': 'html', 'x': 0, 'y': 0,
                         'w': 12, 'h': 6, 'options': {'html': html}}]}


def merge_controls(settings, html, shortcuts):
    """Add our controls only. Never replace existing pages or conflicting shortcuts."""
    if not isinstance(settings, dict) or not isinstance(settings.get('pages'), list) or not isinstance(settings.get('shortcuts'), list):
        raise ValueError('PhoneBox did not return a supported settings file.')
    merged = copy.deepcopy(settings)
    for shortcut in shortcuts:
        found = [row for row in merged['shortcuts'] if row.get('id') == shortcut['id']]
        if len(found) > 1 or (found and any(found[0].get(k) != v for k, v in shortcut.items())):
            raise ValueError('A shortcut named ' + shortcut['id'] + ' already has different settings. No changes were saved.')
        if not found:
            merged['shortcuts'].append(shortcut)
    page = page_settings(html)
    found = [row for row in merged['pages'] if row.get('id') == page['id']]
    if found:
        if len(found) > 1 or not any(w.get('type') == 'html' and w.get('options', {}).get('html') == html for w in found[0].get('widgets', [])):
            raise ValueError('A different ClientClock page already exists in PhoneBox. Rename that page first. No changes were saved.')
    else:
        merged['pages'].append(page)
    return merged


def install_controls(base, data_dir, port, shortcuts=None):
    """Use PhoneBox's versioned settings API; no network/security settings are changed."""
    html = (Path(base) / 'phonebox' / 'ClientClock.html').read_text(encoding='utf-8-sig')
    settings, headers = request(port, '/api/settings', with_headers=True)
    version = headers.get('x-config-version')
    if not version:
        raise ValueError('This PhoneBox version cannot protect settings from simultaneous edits. Update PhoneBox before using automatic setup.')
    merged = merge_controls(settings, html, shortcuts if shortcuts is not None else shortcut_settings())
    if merged == settings:
        return 'ClientClock controls are already installed. Open the ClientClock page in PhoneBox.'
    # This backup can contain private PhoneBox settings. It stays inside local data/.
    backups = Path(data_dir) / 'backups'
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / f'phonebox-before-setup-{time.time_ns()}.json'
    with backup.open('x', encoding='utf-8') as file:
        json.dump(settings, file, ensure_ascii=False, indent=2)
    try:
        request(port, '/api/settings', payload=merged, method='PUT', extra_headers={'X-Config-Version': version})
    except urllib.error.HTTPError as exc:
        if exc.code == 409:
            raise ValueError('PhoneBox settings changed during setup. Save or reload its settings page, then try again.') from None
        raise ValueError(f'PhoneBox refused setup (HTTP {exc.code}). Your local backup is in data/backups.') from None
    except (OSError, ValueError):
        # A timed-out write may have succeeded: read back once, never repeat the write.
        try:
            saved = request(port, '/api/settings')
            if merge_controls(saved, html, shortcuts if shortcuts is not None else shortcut_settings()) == saved:
                return 'ClientClock page and shortcuts installed. Reload PhoneBox settings to see them.'
        except (OSError, ValueError, TypeError, KeyError):
            pass
        raise ValueError('Setup could not be confirmed. Check PhoneBox for the ClientClock page before trying again. A local backup is in data/backups.') from None
    return 'ClientClock page and shortcuts installed. Reload PhoneBox settings to see them.'


class Bridge:
    def __init__(self, data_dir, token, clientclock_port):
        self.path = Path(data_dir) / 'phonebox.json'
        self.token, self.clientclock_port = token, port_number(clientclock_port)
        try:
            settings = json.loads(self.path.read_text())
            self.enabled = settings.get('enabled') is True
            self.port = port_number(settings.get('port', 8765))
        except (OSError, ValueError, TypeError):
            self.enabled, self.port = False, 8765
        self.status = 'PhoneBox is off.'
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def configure(self, enabled, port):
        port = port_number(port)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({'enabled': bool(enabled), 'port': port}))
        self.port, self.enabled = port, bool(enabled)

    def start(self):
        self._thread.start()

    def close(self):
        self._stop.set()
        self._thread.join(timeout=5)

    def tick(self):
        if not self.enabled:
            self.status = 'PhoneBox is off.'
            return
        try:
            state = public_state(request(self.clientclock_port, '/v1/state', self.token))
        except (OSError, ValueError, KeyError, TypeError):
            state = {'schema': 1, 'online': False, 'sent_at': time.time()}
        try:
            request(self.port, '/api/push/clientclock?ttl=10', payload=state)
            self.status = 'Connected to PhoneBox.' if state['online'] else 'Waiting for ClientClock.'
        except (OSError, ValueError):
            self.status = 'Waiting for PhoneBox. Open its desktop agent and check the port.'

    def _run(self):
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(1)
