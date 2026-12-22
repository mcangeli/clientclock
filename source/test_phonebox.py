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
from phonebox import Bridge, public_state, run_action, shortcut_settings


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


if __name__ == '__main__':
    unittest.main(verbosity=2)
