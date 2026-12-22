import csv
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import io
import json
from pathlib import Path
import queue
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from core import Ledger,month_bounds,rounded_hours
from app import Server, handler_for


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/'test.sqlite3'
        self.ledger = Ledger(self.path)
        self.a = self.ledger.client('Acme')
        self.b = self.ledger.client('Admin')
        self.t = dt.datetime(2025, 1, 15, 9).timestamp()

    def tearDown(self):
        self.ledger.db.close()
        self.tmp.cleanup()

    def test_switch_and_toggle(self):
        self.ledger.toggle(self.a, self.t)
        self.ledger.toggle(self.b, self.t+3600)
        self.ledger.toggle(self.b, self.t+5400)
        self.assertIsNone(self.ledger.active())
        rows=self.ledger.export_rows('2025-01')
        self.assertEqual([r['seconds'] for r in rows],[3600,1800])
        self.assertEqual(rows[0]['end'],rows[1]['start'])

    def test_restart_preserves_running_timer(self):
        self.ledger.toggle(self.a,self.t)
        other=Ledger(self.path)
        self.assertEqual(other.active()['start'],self.t)
        other.db.close()

    def test_month_midnight_and_year_split(self):
        start=dt.datetime(2024,12,31,23,30).timestamp()
        end=dt.datetime(2025,1,1,1).timestamp()
        self.ledger.save_entry(self.a,start,end)
        self.assertEqual(sum(r['seconds'] for r in self.ledger.export_rows('2024-12')),1800)
        self.assertEqual(sum(r['seconds'] for r in self.ledger.export_rows('2025-01')),3600)

    def test_daily_split_and_summary(self):
        start=dt.datetime(2025,1,20,23,30).timestamp()
        self.ledger.save_entry(self.a,start,start+7200,'Notes, with commas\nand newline')
        rows=self.ledger.export_rows('2025-01')
        self.assertEqual(len(rows),2)
        self.assertEqual(sum(r['seconds'] for r in rows),7200)
        summary=list(csv.reader(io.StringIO(self.ledger.csv('2025-01',True))))
        self.assertEqual(summary[1][2],'2.0000')

    def test_overlap_rejected_and_adjacent_allowed(self):
        self.ledger.save_entry(self.a,self.t,self.t+100)
        with self.assertRaises(ValueError):
            self.ledger.save_entry(self.b,self.t+50,self.t+200)
        self.ledger.save_entry(self.b,self.t+100,self.t+200)

    def test_edit_excludes_self_and_running_is_protected(self):
        eid=self.ledger.save_entry(self.a,self.t,self.t+100)
        self.ledger.save_entry(self.a,self.t,self.t+200,'edited',eid)
        current=self.ledger.toggle(self.b,self.t+200)
        with self.assertRaises(ValueError):
            self.ledger.save_entry(self.a,self.t+200,self.t+300,entry_id=current['id'])
        with self.assertRaises(ValueError):
            self.ledger.delete_entry(current['id'])

    def test_archive_preserves_history(self):
        self.ledger.save_entry(self.a,self.t,self.t+100)
        self.ledger.archive(self.a)
        self.assertEqual(len(self.ledger.clients()),1)
        self.assertEqual(len(self.ledger.export_rows('2025-01')),1)
        with self.assertRaises(ValueError):
            self.ledger.toggle(self.a)

    def test_running_excluded_from_export(self):
        self.ledger.toggle(self.a,self.t)
        self.assertEqual(self.ledger.export_rows('2025-01'),[])

    def test_concurrent_presses_never_overlap(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures=[pool.submit(self.ledger.toggle,self.a if i%2 else self.b) for i in range(20)]
            for future in futures: future.result()
        self.assertLessEqual(self.ledger.db.execute('SELECT COUNT(*) FROM entries WHERE end IS NULL').fetchone()[0],1)
        rows=self.ledger.db.execute('SELECT start,end FROM entries ORDER BY start').fetchall()
        for a,b in zip(rows,rows[1:]):
            self.assertLessEqual(a['end'],b['start'])

    def test_backup_is_readable(self):
        self.ledger.save_entry(self.a,self.t,self.t+100)
        path=Path(self.tmp.name)/'backup.sqlite3'
        self.ledger.backup(path)
        db=sqlite3.connect(path)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM entries').fetchone()[0],1)
        db.close()

    def test_csv_formula_and_unicode(self):
        cid=self.ledger.client('=ACME — café')
        self.ledger.save_entry(cid,self.t,self.t+100,' +SUM(A1)')
        rows=list(csv.reader(io.StringIO(self.ledger.csv('2025-01'))))
        self.assertTrue(rows[1][1].startswith("'="))
        self.assertTrue(rows[1][6].startswith("'"))

    def test_validation(self):
        for month in ['2025-13','bad','2025-1']:
            with self.assertRaises(ValueError): month_bounds(month)
        with self.assertRaises(ValueError): self.ledger.client('acme')
        with self.assertRaises(ValueError): self.ledger.save_entry(self.a,self.t,self.t-1)
        with self.assertRaises(ValueError): self.ledger.save_entry(self.a,self.t,float('nan'))
        with self.assertRaises(ValueError): self.ledger.save_entry(self.a,self.t,time.time()+1000)

    def test_backwards_clock_does_not_reverse_session(self):
        self.ledger.toggle(self.a,self.t)
        self.ledger.toggle(self.b,self.t-50)
        self.assertEqual(self.ledger.active()['start'],self.t)
        self.ledger.stop(self.t-100)
        row=self.ledger.db.execute('SELECT start,end FROM entries ORDER BY id DESC').fetchone()
        self.assertGreaterEqual(row['end'],row['start'])

    def test_quarter_hour_billing_boundaries(self):
        for seconds,expected in [(0,0),(1,.25),(300,.25),(900,.25),(900.001,.5),
                                 (1800,.5),(2400,.75),(2700,.75),(3600,1),(3601,1.25)]:
            with self.subTest(seconds=seconds):
                self.assertEqual(rounded_hours(seconds),expected)

    def test_bill_each_entry_separately_and_sum_in_reports(self):
        self.ledger.save_entry(self.a,self.t,self.t+300)
        self.ledger.save_entry(self.a,self.t+600,self.t+900)
        details=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01'))))
        summary=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01',summary=True))))
        daily=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01',daily=True))))
        self.assertEqual([r['Rounded billable hours'] for r in details],['0.25','0.25'])
        self.assertEqual(summary[0]['Rounded billable hours'],'0.50')
        self.assertEqual(daily[0]['Rounded billable hours'],'0.50')
        self.assertEqual(daily[0]['Duration'],'00:10:00')

    def test_split_sessions_round_once_not_again_at_midnight(self):
        start=dt.datetime(2024,12,31,23,59).timestamp()
        self.ledger.save_entry(self.a,start,start+180)
        december=self.ledger.export_rows('2024-12')
        january=self.ledger.export_rows('2025-01')
        self.assertEqual(december[0]['rounded_hours'],.25)
        self.assertEqual(january[0]['rounded_hours'],0)
        self.assertEqual(sum(r['seconds'] for r in december+january),180)
        self.assertEqual(sum(r['rounded_hours'] for r in december+january),rounded_hours(180))

    def test_today_includes_running_time_but_excludes_yesterday(self):
        day=dt.datetime(2025,1,15).timestamp()
        self.ledger.save_entry(self.a,day-600,day+600)
        self.ledger.toggle(self.b,day+3600)
        total=self.ledger.day_totals(now=day+4200)
        self.assertEqual(total['seconds'],1200)
        self.assertEqual(total['rounded_hours'],.50)
        self.assertEqual(total['date'],dt.date(2025,1,15))
        tomorrow=self.ledger.day_totals(date=dt.date(2025,1,16),now=day+4200)
        self.assertEqual(tomorrow['seconds'],0)

    def test_daily_totals_respect_local_day_boundaries(self):
        date=dt.date(2025,11,2)
        lower=dt.datetime.combine(date,dt.time()).timestamp()
        upper=dt.datetime.combine(date+dt.timedelta(days=1),dt.time()).timestamp()
        self.ledger.save_entry(self.a,lower-600,upper+600)
        self.assertEqual(self.ledger.day_totals(date=date)['seconds'],upper-lower)

    def test_notes_do_not_change_running_timer_or_current_client(self):
        original=self.ledger.toggle(self.a,self.t)
        self.ledger.save_note(original['id'],'First note\nSecond line')
        active=self.ledger.active()
        self.assertEqual(active['start'],original['start'])
        self.assertEqual(active['id'],original['id'])
        self.assertIsNone(active['end'])
        self.assertEqual(active['note'],'First note\nSecond line')
        self.ledger.toggle(self.b,self.t+600)
        self.ledger.save_note(original['id'],'Saved after switching clients')
        self.assertEqual(self.ledger.active()['client_id'],self.b)
        self.assertEqual(self.ledger.active()['note'],'')
        report=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01'))))
        self.assertEqual(report[0]['Notes'],'Saved after switching clients')
        with self.assertRaises(ValueError): self.ledger.save_note(original['id'],'x'*2001)
        with self.assertRaises(ValueError): self.ledger.save_note(999999,'missing')

    def test_client_default_is_copied_to_new_entries_only(self):
        self.ledger.client('Acme',self.a,default_billable=False)
        first=self.ledger.toggle(self.a,self.t)
        self.assertEqual(first['billable'],0)
        self.ledger.client('Acme renamed',self.a,default_billable=True)
        self.assertEqual(self.ledger.active()['billable'],0)
        self.ledger.stop(self.t+300)
        second=self.ledger.toggle(self.a,self.t+600)
        self.assertEqual(second['billable'],1)
        self.assertEqual(self.ledger.db.execute('SELECT billable FROM entries WHERE id=?',(first['id'],)).fetchone()[0],0)

    def test_entry_override_and_note_save_preserve_billing(self):
        self.ledger.client('Acme',self.a,default_billable=False)
        inherited=self.ledger.save_entry(self.a,self.t,self.t+300)
        override=self.ledger.save_entry(self.a,self.t+600,self.t+900,billable=True)
        self.assertEqual(self.ledger.db.execute('SELECT billable FROM entries WHERE id=?',(inherited,)).fetchone()[0],0)
        self.assertEqual(self.ledger.db.execute('SELECT billable FROM entries WHERE id=?',(override,)).fetchone()[0],1)
        self.ledger.save_entry(self.a,self.t,self.t+300,'edit without changing billing',inherited)
        self.assertEqual(self.ledger.db.execute('SELECT billable FROM entries WHERE id=?',(inherited,)).fetchone()[0],0)
        active=self.ledger.toggle(self.b,self.t+1200)
        self.ledger.save_note(active['id'],'Internal task',billable=False)
        result=self.ledger.active()
        self.assertEqual(result['start'],active['start'])
        self.assertEqual(result['id'],active['id'])
        self.assertEqual(result['billable'],0)
        self.ledger.save_note(active['id'],'Note only')
        self.assertEqual(self.ledger.active()['billable'],0)

    def test_nonbillable_time_is_kept_but_not_charged(self):
        self.ledger.save_entry(self.a,self.t,self.t+2400,billable=True)
        self.ledger.save_entry(self.a,self.t+3600,self.t+6000,billable=False)
        details=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01'))))
        self.assertEqual([r['Billable'] for r in details],['Yes','No'])
        self.assertEqual([r['Rounded billable hours'] for r in details],['0.75','0.00'])
        self.assertEqual(details[1]['Non-billable hours'],'0.6667')
        for flags in ({'summary':True},{'daily':True}):
            report=list(csv.DictReader(io.StringIO(self.ledger.csv('2025-01',**flags))))
            self.assertEqual(report[0]['Hours'],'1.3333')
            self.assertEqual(report[0]['Billable actual hours'],'0.6667')
            self.assertEqual(report[0]['Non-billable hours'],'0.6667')
            self.assertEqual(report[0]['Rounded billable hours'],'0.75')
        self.ledger.client('Admin',self.b,default_billable=False)
        self.ledger.toggle(self.b,self.t+7200)
        today=self.ledger.day_totals(now=self.t+7800)
        self.assertEqual(today['seconds'],5400)
        self.assertEqual(today['nonbillable_seconds'],3000)
        self.assertEqual(today['rounded_hours'],.75)

    def test_legacy_database_migration_is_backed_up_and_idempotent(self):
        path=Path(self.tmp.name)/'legacy.sqlite3'
        old=sqlite3.connect(path)
        old.executescript('''CREATE TABLE clients(id INTEGER PRIMARY KEY,name TEXT,archived INTEGER DEFAULT 0);
            CREATE TABLE entries(id INTEGER PRIMARY KEY,client_id INTEGER,start REAL,end REAL,note TEXT);
            INSERT INTO clients VALUES(7,'Existing client',0);
            INSERT INTO entries VALUES(12,7,100,NULL,'Existing note');''')
        old.close()
        migrated=Ledger(path)
        self.assertEqual(migrated.active()['billable'],1)
        self.assertEqual(migrated.active()['start'],100)
        self.assertEqual(migrated.active()['note'],'Existing note')
        self.assertEqual(migrated.clients()[0]['default_billable'],1)
        backups=list((path.parent/'backups').glob('pre-1.4-*.sqlite3'))
        self.assertEqual(len(backups),1)
        original=sqlite3.connect(backups[0])
        self.assertNotIn('billable',[r[1] for r in original.execute('PRAGMA table_info(entries)')])
        self.assertEqual(original.execute('SELECT note FROM entries').fetchone()[0],'Existing note')
        original.close()
        migrated.db.close()
        reopened=Ledger(path)
        self.assertEqual(reopened.active()['billable'],1)
        self.assertEqual(len(list((path.parent/'backups').glob('pre-1.4-*.sqlite3'))),1)
        reopened.db.close()

    def test_invalid_billing_flag_does_not_change_entry(self):
        active=self.ledger.toggle(self.a,self.t)
        with self.assertRaises(ValueError): self.ledger.save_note(active['id'],'Bad change',billable='No')
        self.assertEqual(self.ledger.active()['note'],'')
        self.assertEqual(self.ledger.active()['billable'],1)
        with self.assertRaises(ValueError): self.ledger.client('Acme',self.a,default_billable=2)


class ApiTests(unittest.TestCase):
    setUp = LedgerTests.setUp
    tearDown = LedgerTests.tearDown
    def test_authenticated_api(self):
        token='a'*64
        server=Server(('127.0.0.1',0),handler_for(self.ledger,token,queue.Queue()))
        thread=threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        base=f'http://127.0.0.1:{server.server_port}/v1/'
        def call(path,body=None,auth=token,origin=None):
            headers={'Authorization':'Bearer '+auth}
            if origin: headers['Origin']=origin
            req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)
            return json.load(urllib.request.urlopen(req,timeout=3))
        try:
            with self.assertRaises(urllib.error.HTTPError) as e: call('state',auth='wrong')
            self.assertEqual(e.exception.code,403)
            with self.assertRaises(urllib.error.HTTPError): call('toggle',{'client_id':self.a},origin='https://example.com')
            self.assertEqual(len(call('state')['clients']),2)
            self.assertEqual(call('toggle',{'client_id':self.a})['active']['client_id'],self.a)
            self.assertEqual(call('toggle',{'client_id':self.b})['active']['client_id'],self.b)
            self.assertIsNone(call('stop',{})['active'])
            self.ledger.client('Admin',self.b,default_billable=False)
            self.assertEqual(call('toggle',{'client_id':self.b})['active']['billable'],0)
        finally:
            server.shutdown()
            server.server_close()


if __name__=='__main__': unittest.main(verbosity=2)

