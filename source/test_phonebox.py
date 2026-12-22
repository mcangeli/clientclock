import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from app import Server, handler_for
from core import Ledger
from phonebox import Bridge, install_controls, merge_controls, page_settings, public_state, run_action, shortcut_settings


class PhoneBoxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name)
        self.token = 'test-connection-code'
        (self.data / 'connection.json').write_text(json.dumps({'token': self.token}))
        self.ledger = Ledger(self.data / 'test.sqlite3')
        self.a = self.ledger.client('Acme')
        self.b = self.ledger.client('Admin', default_billable=False)
        self.commands = queue.Queue()
        self.api = Server(('127.0.0.1', 0), handler_for(self.ledger, self.token, self.commands))
        threading.Thread(target=self.api.serve_forever, daemon=True).start()
        self.port = self.api.server_port

    def tearDown(self):
        self.api.shutdown()
        self.api.server_close()
        self.ledger.db.close()
        self.tmp.cleanup()

    def test_shared_connection_start_switch_toggle_stop_show(self):
        run_action(self.data, self.port, 'toggle', self.a)
        self.assertEqual(self.ledger.active()['client_id'], self.a)
        run_action(self.data, self.port, 'toggle', self.b)
        self.assertEqual(self.ledger.active()['billable'], 0)
        run_action(self.data, self.port, 'toggle', self.b)
        self.assertIsNone(self.ledger.active())
        run_action(self.data, self.port, 'toggle', self.a)
        run_action(self.data, self.port, 'stop')
        self.assertIsNone(self.ledger.active())
        run_action(self.data, self.port, 'show')
        self.assertEqual(self.commands.get_nowait(), 'show')

    def test_invalid_id_does_not_send_a_request(self):
        with patch('phonebox.request') as call:
            for value in ('1.5', '0', '-1', '1;whoami', '1e3'):
                with self.assertRaises(ValueError):
                    run_action(self.data, self.port, 'toggle', value)
            call.assert_not_called()

    def test_uncertain_action_is_not_retried(self):
        with patch('phonebox.request', side_effect=TimeoutError) as call:
            with self.assertRaises(TimeoutError):
                run_action(self.data, self.port, 'toggle', self.a)
            self.assertEqual(call.call_count, 1)

    def test_live_bridge_pushes_only_public_fields_and_expires(self):
        captured = []
        class PhoneBoxHandler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_POST(self):
                captured.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{}')
        phone = ThreadingHTTPServer(('127.0.0.1', 0), PhoneBoxHandler)
        threading.Thread(target=phone.serve_forever, daemon=True).start()
        try:
            bridge = Bridge(self.data, self.token, self.port)
            bridge.tick()
            self.assertFalse(captured)
            bridge.configure(True, phone.server_port)
            run_action(self.data, self.port, 'toggle', self.a)
            self.ledger.save_note(self.ledger.active()['id'], 'Private notes stay on PC')
            bridge.tick()
            path, headers, payload = captured[-1]
            self.assertEqual(path, '/api/push/clientclock?ttl=10')
            self.assertEqual(payload['active']['client_id'], self.a)
            self.assertEqual(payload['clients'][0]['name'], 'Acme')
            raw = json.dumps(captured)
            self.assertNotIn(self.token, raw)
            self.assertNotIn('Private notes', raw)
            self.assertNotIn('Authorization', headers)
            run_action(self.data, self.port, 'stop')
            bridge.tick()
            self.assertIsNone(captured[-1][2]['active'])
            self.assertTrue(Bridge(self.data, self.token, self.port).enabled)
            with patch('phonebox.request', side_effect=[TimeoutError(), {}]) as call:
                bridge.tick()
                self.assertFalse(call.call_args.kwargs['payload']['online'])
            bridge.configure(False, phone.server_port)
            bridge.tick()
            self.assertIn('off', bridge.status)
        finally:
            phone.shutdown()
            phone.server_close()

    def test_shortcuts_use_numbers_and_no_saved_credentials(self):
        settings = shortcut_settings(executable=r'C:\Tools with spaces\ClientClock.exe')
        self.assertEqual(settings[0]['id'], 'clientclock-toggle')
        self.assertTrue(settings[0]['args'].endswith(' --phonebox-toggle {value}'))
        self.assertEqual(settings[0]['value']['step'], 1)
        self.assertNotIn(self.token, json.dumps(settings))

    def test_setup_merge_preserves_existing_settings_and_is_repeatable(self):
        old = {'pages': [{'id': 'desk', 'widgets': []}], 'shortcuts': [{'id': 'music', 'cmd': 'player'}],
               'lan': {'enabled': False, 'token': 'private'}, 'phones': [{'id': 'phone', 'pages': ['desk']}],
               'plugins': {'existing': {'enabled': True}}}
        shortcuts = shortcut_settings()
        merged = merge_controls(old, '<p>panel</p>', shortcuts)
        self.assertEqual(len(old['pages']), 1, 'input must not be mutated')
        self.assertEqual(merged['pages'][0], old['pages'][0])
        self.assertEqual(merged['shortcuts'][0], old['shortcuts'][0])
        for key in ('lan', 'phones', 'plugins'):
            self.assertEqual(merged[key], old[key])
        self.assertEqual(len(merged['pages']), 2)
        self.assertEqual(len(merged['shortcuts']), 4)
        self.assertEqual(merge_controls(merged, '<p>panel</p>', shortcuts), merged)

    def test_setup_conflicts_are_not_overwritten(self):
        shortcuts = shortcut_settings()
        old = {'pages': [], 'shortcuts': [{'id': 'clientclock-stop', 'cmd': 'different-program'}]}
        with self.assertRaises(ValueError):
            merge_controls(old, '<p>panel</p>', shortcuts)
        self.assertEqual(len(old['shortcuts']), 1)
        with self.assertRaises(ValueError):
            merge_controls({'pages': [{'id': 'clientclock', 'widgets': []}], 'shortcuts': []}, 'panel', shortcuts)

    def test_setup_uses_version_header_and_backs_up_before_writing(self):
        (self.data/'phonebox').mkdir()
        (self.data/'phonebox/ClientClock.html').write_text('panel', encoding='utf-8')
        settings = {'pages': [], 'shortcuts': [], 'private': 'keep-on-pc'}
        def exchange(port, path, **kwargs):
            self.assertEqual(path, '/api/settings')
            if kwargs.get('method') == 'PUT':
                self.assertTrue(list((self.data/'backups').glob('phonebox-before-setup-*.json')))
                self.assertEqual(kwargs['extra_headers'], {'X-Config-Version': '42'})
                self.assertEqual(kwargs['payload']['private'], 'keep-on-pc')
                return {}
            return settings, {'x-config-version': '42'}
        with patch('phonebox.request', side_effect=exchange) as call:
            self.assertIn('installed', install_controls(self.data, self.data, 8765))
            self.assertEqual(call.call_count, 2)
        with patch('phonebox.request', return_value=(settings, {})) as call:
            with self.assertRaisesRegex(ValueError, 'Update PhoneBox'):
                install_controls(self.data, self.data, 8765)
            self.assertEqual(call.call_count, 1)

    def test_setup_conflict_and_uncertain_write_are_not_retried(self):
        import urllib.error
        (self.data/'phonebox').mkdir()
        (self.data/'phonebox/ClientClock.html').write_text('panel', encoding='utf-8')
        settings = {'pages': [], 'shortcuts': []}
        with patch('phonebox.request', side_effect=[(settings, {'x-config-version': '42'}), urllib.error.HTTPError('http://127.0.0.1', 409, '', {}, None)]) as call:
            with self.assertRaisesRegex(ValueError, 'changed during setup'):
                install_controls(self.data, self.data, 8765)
            self.assertEqual(call.call_count, 2)
        merged = merge_controls(settings, 'panel', shortcut_settings())
        with patch('phonebox.request', side_effect=[(settings, {'x-config-version': '42'}), TimeoutError(), merged]) as call:
            self.assertIn('installed', install_controls(self.data, self.data, 8765))
            self.assertEqual(call.call_count, 3, 'read back rather than repeating the write')

    def test_setup_over_http_preserves_settings_and_sends_version(self):
        (self.data/'phonebox').mkdir()
        (self.data/'phonebox/ClientClock.html').write_text('panel', encoding='utf-8')
        saved = {'pages': [{'id': 'existing', 'widgets': []}], 'shortcuts': [], 'lan': {'enabled': False}}
        calls = []
        class SettingsHandler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def do_GET(self):
                calls.append(('GET', self.path))
                self.send_response(200)
                self.send_header('X-Config-Version', '123')
                self.end_headers()
                self.wfile.write(json.dumps(saved).encode())
            def do_PUT(self):
                calls.append(('PUT', self.path, self.headers.get('X-Config-Version')))
                payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                saved.clear()
                saved.update(payload)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{}')
        server = ThreadingHTTPServer(('127.0.0.1', 0), SettingsHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            self.assertIn('installed', install_controls(self.data, self.data, server.server_port))
            self.assertEqual(calls[-1], ('PUT', '/api/settings', '123'))
            self.assertEqual(saved['pages'][0]['id'], 'existing')
            self.assertEqual(saved['lan'], {'enabled': False})
            self.assertEqual(len(saved['pages']), 2)
            self.assertEqual(len(saved['shortcuts']), 3)
            self.assertIn('already installed', install_controls(self.data, self.data, server.server_port))
            self.assertEqual(len([c for c in calls if c[0] == 'PUT']), 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_page_import_matches_the_current_widget(self):
        folder = Path(__file__).resolve().parents[1]/'phonebox'
        exported = json.loads((folder/'ClientClock-page.json').read_text(encoding='utf-8'))
        self.assertEqual((exported['phonebox'], exported['version']), ('pages', 1))
        self.assertEqual(exported['pages'], [page_settings((folder/'ClientClock.html').read_text(encoding='utf-8'))])


if __name__ == '__main__':
    unittest.main(verbosity=2)
