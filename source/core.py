"""Local, transactional time ledger. All stored instants are UTC Unix seconds."""
import calendar
import csv
import datetime as dt
import io
import math
import sqlite3
import threading
import time
from pathlib import Path


class Ledger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        existing={r['name'] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing=[]
        for table,column in [('clients','default_billable'),('entries','billable')]:
            if table in existing and column not in {r['name'] for r in self.db.execute(f'PRAGMA table_info({table})')}:
                missing.append((table,column))
        if missing:
            backup_dir=self.path.parent/'backups'
            backup_dir.mkdir(exist_ok=True)
            self.backup(backup_dir/f'pre-1.4-{time.time_ns()}.sqlite3')
        self.db.executescript('''
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS clients (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                archived INTEGER NOT NULL DEFAULT 0,
                default_billable INTEGER NOT NULL DEFAULT 1 CHECK(default_billable IN (0,1)));
            CREATE TABLE IF NOT EXISTS entries (
                id INTEGER PRIMARY KEY, client_id INTEGER NOT NULL REFERENCES clients(id),
                start REAL NOT NULL, end REAL, note TEXT NOT NULL DEFAULT '',
                billable INTEGER NOT NULL DEFAULT 1 CHECK(billable IN (0,1)),
                CHECK(end IS NULL OR end >= start));
            CREATE UNIQUE INDEX IF NOT EXISTS one_running_timer ON entries((1)) WHERE end IS NULL;
        ''')
        with self.db:
            for table,column in missing:
                self.db.execute(f'ALTER TABLE {table} ADD COLUMN {column} INTEGER NOT NULL DEFAULT 1 CHECK({column} IN (0,1))')

    def clients(self, include_archived=False):
        with self.lock:
            return [dict(r) for r in self.db.execute('SELECT * FROM clients ' +
                    ('' if include_archived else 'WHERE archived=0 ') + 'ORDER BY name COLLATE NOCASE')]

    def client(self, name, client_id=None, default_billable=None):
        name = name.strip()
        if not name or len(name) > 100:
            raise ValueError('Enter a client or activity name (1–100 characters).')
        with self.lock, self.db:
            if default_billable is not None:
                default_billable=billing_flag(default_billable)
            try:
                if client_id is None:
                    return self.db.execute('INSERT INTO clients(name,default_billable) VALUES (?,?)',
                                           (name,1 if default_billable is None else default_billable)).lastrowid
                self.db.execute('UPDATE clients SET name=?,default_billable=COALESCE(?,default_billable) WHERE id=?',
                                (name,default_billable,client_id))
                return client_id
            except sqlite3.IntegrityError:
                raise ValueError('That name already exists, including archived clients.') from None

    def archive(self, client_id):
        with self.lock, self.db:
            if self.db.execute('SELECT 1 FROM entries WHERE client_id=? AND end IS NULL', (client_id,)).fetchone():
                raise ValueError('Stop this client’s timer before archiving it.')
            self.db.execute('UPDATE clients SET archived=1 WHERE id=?', (client_id,))

    def active(self):
        with self.lock:
            r = self.db.execute('SELECT e.*, c.name FROM entries e JOIN clients c ON c.id=e.client_id WHERE end IS NULL').fetchone()
            return dict(r) if r else None

    def toggle(self, client_id, now=None):
        with self.lock, self.db:
            now = time.time() if now is None else now
            client=self.db.execute('SELECT default_billable FROM clients WHERE id=? AND archived=0',(client_id,)).fetchone()
            if not client:
                raise ValueError('Choose an available client or activity.')
            current = self.active()
            if current:
                self.db.execute('UPDATE entries SET end=MAX(start, ?) WHERE id=?', (now, current['id']))
            if not current or current['client_id'] != client_id:
                # A clock moved backwards must not create an overlap with an existing entry.
                start = max(now, current['start']) if current else now
                if self.db.execute('SELECT 1 FROM entries WHERE end>?', (start,)).fetchone():
                    raise ValueError('A saved entry extends into the future. Correct it before starting a timer.')
                self.db.execute('INSERT INTO entries(client_id,start,billable) VALUES (?,?,?)',(client_id,start,client['default_billable']))
        return self.active()

    def stop(self, now=None):
        with self.lock, self.db:
            self.db.execute('UPDATE entries SET end=MAX(start, ?) WHERE end IS NULL',
                            (time.time() if now is None else now,))

    def save_note(self, entry_id, note, billable=None):
        if not isinstance(note,str) or len(note)>2000:
            raise ValueError('Notes must be 2,000 characters or fewer.')
        with self.lock,self.db:
            flag=None if billable is None else billing_flag(billable)
            if not self.db.execute('UPDATE entries SET note=?,billable=COALESCE(?,billable) WHERE id=?',(note,flag,entry_id)).rowcount:
                raise ValueError('This time entry no longer exists.')

    def save_entry(self, client_id, start, end, note='', entry_id=None, billable=None):
        if not all(math.isfinite(v) for v in (start, end)) or end <= start:
            raise ValueError('End time must be later than start time.')
        if end > time.time() + 1:
            raise ValueError('Completed entries cannot end in the future.')
        if len(note) > 2000:
            raise ValueError('Notes must be under 2,000 characters.')
        with self.lock, self.db:
            if entry_id is not None and not self.db.execute('SELECT 1 FROM entries WHERE id=? AND end IS NOT NULL', (entry_id,)).fetchone():
                raise ValueError('Stop the timer before editing this entry.')
            client=self.db.execute('SELECT default_billable FROM clients WHERE id=?',(client_id,)).fetchone()
            if not client:
                raise ValueError('Choose a client.')
            flag=None if billable is None else billing_flag(billable)
            if self.db.execute('SELECT 1 FROM entries WHERE id != ? AND start < ? AND COALESCE(end, 1e30) > ?',
                               (entry_id or -1, end, start)).fetchone():
                raise ValueError('This overlaps another entry or the running timer. Adjust the times first.')
            if entry_id is None:
                return self.db.execute('INSERT INTO entries(client_id,start,end,note,billable) VALUES (?,?,?,?,?)',
                                       (client_id,start,end,note,client['default_billable'] if flag is None else flag)).lastrowid
            self.db.execute('UPDATE entries SET client_id=?,start=?,end=?,note=?,billable=COALESCE(?,billable) WHERE id=?',
                            (client_id,start,end,note,flag,entry_id))
            return entry_id

    def delete_entry(self, entry_id):
        with self.lock, self.db:
            if not self.db.execute('DELETE FROM entries WHERE id=? AND end IS NOT NULL', (entry_id,)).rowcount:
                raise ValueError('Stop the timer before deleting this entry.')

    def entries(self, month):
        lower, upper = month_bounds(month)
        with self.lock:
            return [dict(r) for r in self.db.execute('''SELECT e.*, c.name FROM entries e
                JOIN clients c ON c.id=e.client_id WHERE start < ? AND COALESCE(end,1e30) > ? ORDER BY start DESC''',
                                                    (upper, lower))]

    def export_rows(self, month):
        lower, upper = month_bounds(month)
        rows = []
        for e in self.entries(month):
            if e['end'] is None:
                continue  # Only completed sessions are invoiceable.
            start, end = max(e['start'], lower), min(e['end'], upper)
            while start < end:
                local = dt.datetime.fromtimestamp(start)
                tomorrow = dt.datetime.combine(local.date() + dt.timedelta(days=1), dt.time()).timestamp()
                finish = min(end, tomorrow)
                rows.append(dict(id=e['id'], client=e['name'], date=local.strftime('%Y-%m-%d'),
                                 start=start, end=finish, seconds=finish-start, note=e['note'],
                                 billable=bool(e['billable']),
                                 billable_seconds=finish-start if e['billable'] else 0,
                                 nonbillable_seconds=0 if e['billable'] else finish-start,
                                 rounded_hours=allocated_quarters(e['start'],start,finish)/4 if e['billable'] else 0))
                start = finish
        return sorted(rows, key=lambda r: (r['start'], r['client']))

    def csv(self, month, summary=False, daily=False):
        rows = self.export_rows(month)
        stream = io.StringIO(newline='')
        writer = csv.writer(stream)
        if daily:
            writer.writerow(['Date','Hours','Duration','Rounded billable hours','Billable actual hours','Non-billable hours'])
            totals={}
            for r in rows:
                actual,rounded,billable,nonbillable=totals.get(r['date'],(0,0,0,0))
                totals[r['date']]=(actual+r['seconds'],rounded+r['rounded_hours'],billable+r['billable_seconds'],nonbillable+r['nonbillable_seconds'])
            for date,(seconds,rounded,billable,nonbillable) in sorted(totals.items()):
                writer.writerow([date,f'{seconds/3600:.4f}',duration(seconds),f'{rounded:.2f}',f'{billable/3600:.4f}',f'{nonbillable/3600:.4f}'])
        elif summary:
            writer.writerow(['Month','Client / Activity','Hours','Duration','Rounded billable hours','Billable actual hours','Non-billable hours'])
            totals = {}
            for r in rows:
                actual,rounded,billable,nonbillable=totals.get(r['client'],(0,0,0,0))
                totals[r['client']]=(actual+r['seconds'],rounded+r['rounded_hours'],billable+r['billable_seconds'],nonbillable+r['nonbillable_seconds'])
            for name,(seconds,rounded,billable,nonbillable) in sorted(totals.items()):
                writer.writerow([month,safe_cell(name),f'{seconds/3600:.4f}',duration(seconds),f'{rounded:.2f}',f'{billable/3600:.4f}',f'{nonbillable/3600:.4f}'])
        else:
            writer.writerow(['Date', 'Client / Activity', 'Start (local, UTC offset)', 'End (local, UTC offset)',
                             'Hours','Duration','Notes','Entry ID','Rounded billable hours','Billable','Non-billable hours'])
            for r in rows:
                writer.writerow([r['date'], safe_cell(r['client']), local_iso(r['start']), local_iso(r['end']),
                                 f"{r['seconds']/3600:.4f}",duration(r['seconds']),safe_cell(r['note']),r['id'],f"{r['rounded_hours']:.2f}",
                                 'Yes' if r['billable'] else 'No',f"{r['nonbillable_seconds']/3600:.4f}"])
        return stream.getvalue()

    def day_totals(self,date=None,now=None):
        now=time.time() if now is None else now
        date=dt.datetime.fromtimestamp(now).date() if date is None else date
        lower=dt.datetime.combine(date,dt.time()).timestamp()
        upper=dt.datetime.combine(date+dt.timedelta(days=1),dt.time()).timestamp()
        with self.lock:
            entries=self.db.execute('SELECT start,end,billable FROM entries WHERE start<? AND COALESCE(end,1e30)>?',(upper,lower)).fetchall()
        seconds=0
        quarters=0
        nonbillable=0
        for entry in entries:
            start=max(entry['start'],lower)
            end=min(entry['end'] if entry['end'] is not None else now,upper)
            if end>start:
                seconds+=end-start
                if entry['billable']:
                    quarters+=allocated_quarters(entry['start'],start,end)
                else:
                    nonbillable+=end-start
        return {'date':date,'seconds':seconds,'rounded_hours':quarters/4,'nonbillable_seconds':nonbillable}

    def backup(self, path):
        with self.lock:
            destination = sqlite3.connect(path)
            try:
                self.db.backup(destination)
            finally:
                destination.close()


def billing_flag(value):
    if type(value) not in (bool,int) or value not in (0,1):
        raise ValueError('Billable must be checked or unchecked.')
    return int(value)


def month_bounds(month):
    try:
        d = dt.datetime.strptime(month, '%Y-%m')
        if d.strftime('%Y-%m') != month:
            raise ValueError()
    except ValueError:
        raise ValueError('Use a month in YYYY-MM format, such as 2026-12.') from None
    next_month = d.replace(year=d.year+1, month=1) if d.month == 12 else d.replace(month=d.month+1)
    return d.timestamp(), next_month.timestamp()


def quarter_units(seconds):
    if not math.isfinite(seconds):
        raise ValueError('Time must be a finite number.')
    return math.ceil(max(0,seconds)/900)


def rounded_hours(seconds):
    return quarter_units(seconds)/4


def allocated_quarters(origin,start,end):
    # Allocate a single entry's quarters across daily/monthly slices, rather
    # than rounding again at each midnight. The pieces sum to the entry total.
    return quarter_units(end-origin)-quarter_units(start-origin)


def duration(seconds):
    seconds = max(0, int(seconds))
    return f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}'


def local_iso(timestamp):
    return dt.datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec='seconds')


def safe_cell(value):
    # Keep client names / notes from becoming formulas when CSVs are opened in Excel.
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@')) else value
