"""ClientClock — native Windows time tracker, standard-library runtime only."""
import ctypes
import datetime as dt
import hmac
import json
import os
from pathlib import Path
import queue
import secrets
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog, filedialog
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
import urllib.request

from core import Ledger, duration, month_bounds, rounded_hours
from ui import PALETTES, Panel, label, clock_mark, system_theme, titlebar
import startup
import phonebox

BASE = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('CLIENTCLOCK_DATA', str(BASE / 'data')))
PORT = int(os.environ.get('CLIENTCLOCK_PORT', '47831'))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


def handler_for(ledger, token, commands):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def dispatch(self):
            if self.headers.get('Origin') or not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer '+token):
                self.reply(403, {'error': 'Pair this button with the connection code from ClientClock.'})
                return
            try:
                path = urlsplit(self.path).path
                body = {}
                if self.command == 'POST':
                    length = int(self.headers.get('Content-Length', '0'))
                    if not 0 <= length <= 4096:
                        raise ValueError('Request too large.')
                    self.connection.settimeout(3)
                    body = json.loads(self.rfile.read(length) or b'{}')
                if self.command == 'GET' and path == '/v1/state':
                    result = {'app': 'ClientClock', 'version': 1, 'clients': ledger.clients(), 'active': ledger.active(), 'now': time.time()}
                elif self.command == 'POST' and path == '/v1/toggle':
                    result = {'active': ledger.toggle(int(body['client_id']))}
                elif self.command == 'POST' and path == '/v1/stop':
                    ledger.stop()
                    result = {'active': None}
                elif self.command == 'POST' and path == '/v1/show':
                    commands.put('show')
                    result = {'ok': True}
                else:
                    self.reply(404, {'error': 'Unknown action.'})
                    return
                self.reply(200, result)
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as e:
                self.reply(400, {'error': str(e)})
            except Exception:
                self.reply(500, {'error': 'Could not save the change. Check the app and data folder.'})

        do_GET = dispatch
        do_POST = dispatch
    return Handler


class App:
    def __init__(self, root, ledger, token, commands, phonebox_bridge=None):
        self.root, self.ledger, self.token, self.commands = root, ledger, token, commands
        self.phonebox = phonebox_bridge
        root.title('ClientClock · Local time tracking')
        root.geometry('1220x920')
        root.minsize(1020, 860)
        root.protocol('WM_DELETE_WINDOW', self.close_window)
        try:
            root.iconbitmap(default=str(BASE/'source'/'clientclock.ico'))
        except tk.TclError:
            pass
        self.month = tk.StringVar(value=dt.datetime.now().strftime('%Y-%m'))
        try:
            mode = json.loads((DATA/'appearance.json').read_text()).get('mode', 'System')
        except (OSError, ValueError):
            mode = 'System'
        mode = os.environ.get('CLIENTCLOCK_THEME', mode)
        self.theme_mode = tk.StringVar(value=mode if mode in ('Light', 'Dark', 'System') else 'System')
        self.build_ui()
        self.tick()

    def set_theme(self, event=None):
        self.theme_mode.set('System' if self.theme_choice.get()=='Follow Windows' else self.theme_choice.get())
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA/'appearance.json').write_text(json.dumps({'mode': self.theme_mode.get()}))
        self.build_ui()

    def build_ui(self):
        for child in self.root.winfo_children():
            child.destroy()
        self.actual_theme = system_theme() if self.theme_mode.get() == 'System' else self.theme_mode.get()
        self.colors = p = PALETTES[self.actual_theme]
        self.root.configure(bg=p['bg'])
        titlebar(self.root,self.actual_theme=='Dark')
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', font=('Segoe UI', 10))
        style.configure('TFrame', background=p['bg'])
        style.configure('TLabel', background=p['bg'], foreground=p['text'])
        style.configure('TButton', padding=(14, 9), background=p['soft'], foreground=p['text'], borderwidth=0, focusthickness=1, focuscolor=p['accent'])
        style.map('TButton', background=[('active',p['line'])], foreground=[('disabled',p['muted'])])
        style.configure('Accent.TButton', background=p['accent'], foreground='#ffffff' if self.actual_theme=='Light' else '#131727')
        style.map('Accent.TButton', background=[('active',p['hover'])])
        style.configure('Quiet.TButton', background=p['surface'], foreground=p['muted'], padding=(10,8))
        style.map('Quiet.TButton', background=[('active',p['soft'])])
        style.configure('Card.TButton', background=p['surface'], foreground=p['text'], font=('Segoe UI',10,'bold'), anchor='w', padding=(1,2))
        style.map('Card.TButton', background=[('active',p['soft'])])
        style.configure('Running.TButton', background=p['active'], foreground=p['green'], font=('Segoe UI',10,'bold'), anchor='w', padding=(1,2))
        style.map('Running.TButton', background=[('active',p['active'])])
        style.configure('TEntry', padding=8, fieldbackground=p['surface'], foreground=p['text'], bordercolor=p['line'], lightcolor=p['line'], darkcolor=p['line'], insertcolor=p['text'])
        style.configure('TCombobox', padding=7, fieldbackground=p['surface'], background=p['soft'], foreground=p['text'], arrowcolor=p['muted'], bordercolor=p['line'],lightcolor=p['line'],darkcolor=p['line'])
        style.map('TCombobox', fieldbackground=[('readonly',p['surface'])], foreground=[('readonly',p['text'])], selectbackground=[('readonly',p['surface'])], selectforeground=[('readonly',p['text'])])
        style.configure('TCheckbutton',background=p['bg'],foreground=p['text'],padding=(0,6),indicatorbackground=p['surface'],indicatorforeground=p['text'])
        style.map('TCheckbutton',background=[('active',p['bg'])],foreground=[('active',p['text'])])
        self.root.option_add('*TCombobox*Listbox.background',p['surface'])
        self.root.option_add('*TCombobox*Listbox.foreground',p['text'])
        self.root.option_add('*TCombobox*Listbox.selectBackground',p['accent'])
        style.configure('Treeview', rowheight=39, background=p['surface'], fieldbackground=p['surface'], foreground=p['text'], borderwidth=0,bordercolor=p['surface'],lightcolor=p['surface'],darkcolor=p['surface'],font=('Segoe UI',10))
        style.map('Treeview', background=[('selected',p['tint'])], foreground=[('selected',p['text'])])
        style.configure('Treeview.Heading', padding=(12,11), background=p['surface'], foreground=p['muted'], borderwidth=0, font=('Segoe UI',9,'bold'), relief='flat')
        style.map('Treeview.Heading', background=[('active',p['soft'])])
        style.configure('Vertical.TScrollbar', background=p['soft'], troughcolor=p['surface'], borderwidth=0, arrowsize=12, arrowcolor=p['muted'])
        file_menu = tk.Menu(self.root,tearoff=0,bg=p['surface'],fg=p['text'],activebackground=p['accent'])
        file_menu.add_command(label='Back up data…', command=self.backup)
        file_menu.add_command(label='Open data folder', command=lambda: os.startfile(DATA))
        file_menu.add_command(label='PhoneBox setup…', command=self.phonebox_setup)
        file_menu.add_separator()
        self.startup_enabled=tk.BooleanVar(value=startup.enabled())
        file_menu.add_checkbutton(label='Start with Windows',variable=self.startup_enabled,command=self.toggle_startup)
        file_menu.add_separator()
        file_menu.add_command(label='Exit ClientClock…', command=self.exit_app)
        self.root.config(menu='')
        outer = ttk.Frame(self.root, padding=(30,22))
        outer.pack(fill='both', expand=True)
        heading = ttk.Frame(outer)
        heading.pack(fill='x')
        clock_mark(heading,p['bg'],p['accent'],40).pack(side='left',padx=(0,8))
        ttk.Label(heading,text='ClientClock',font=('Segoe UI',23,'bold')).pack(side='left')
        self.theme_choice=tk.StringVar(value='Follow Windows' if self.theme_mode.get()=='System' else self.theme_mode.get())
        appearance = ttk.Combobox(heading,textvariable=self.theme_choice,values=['Light','Dark','Follow Windows'],state='readonly',width=15)
        appearance.pack(side='right',padx=(12,0))
        appearance.bind('<<ComboboxSelected>>',self.set_theme)
        file_button=ttk.Button(heading,text='File ▾')
        file_button.configure(command=lambda:file_menu.tk_popup(file_button.winfo_rootx(),file_button.winfo_rooty()+file_button.winfo_height()))
        file_button.pack(side='right',padx=(12,0))
        ttk.Button(heading, text='Stream Deck settings', command=self.pair).pack(side='right')
        today_bar=ttk.Frame(outer)
        today_bar.pack(fill='x',pady=(5,20))
        self.daily_total=ttk.Label(today_bar,text='',font=('Segoe UI',10,'bold'))
        self.daily_total.pack(side='left')
        ttk.Label(today_bar,text='Includes the running timer',foreground=p['muted'],font=('Segoe UI',9)).pack(side='right')
        hero = Panel(outer,p['hero'],p['bg'],padding=24,radius=22)
        hero.pack(fill='x',pady=(0,20))
        timer = hero.body
        left = tk.Frame(timer,bg=p['hero'])
        left.pack(side='left',fill='both',expand=True)
        self.timer_eyebrow = label(left,'YOUR NEXT FOCUS',p['hero_muted'],p['hero'],9,'bold')
        self.timer_eyebrow.pack(anchor='w')
        self.timer_name = label(left,'Ready when you are', '#ffffff',p['hero'],21,'bold')
        self.timer_name.pack(anchor='w',pady=(8,8))
        self.timer_hint = label(left,'Choose a client below to begin.',p['hero_muted'],p['hero'],10)
        self.timer_hint.pack(anchor='w')
        right = tk.Frame(timer,bg=p['hero'])
        right.pack(side='right',padx=(18,0))
        self.timer_value = tk.Label(right,text='00:00:00',bg=p['hero'],fg=p['mint'],font=('Consolas',34,'bold'))
        self.timer_value.pack(anchor='e')
        timer_actions=tk.Frame(right,bg=p['hero'])
        timer_actions.pack(anchor='e',pady=(5,0))
        self.note_button=ttk.Button(timer_actions,text='Edit activity',command=self.edit_running_note)
        self.note_button.pack(side='left',padx=(0,6))
        self.stop_button=ttk.Button(timer_actions,text='■  Stop timer',command=self.stop_timer)
        self.stop_button.pack(side='right')
        top = ttk.Frame(outer)
        top.pack(fill='x')
        ttk.Label(top,text='Clients & activities',font=('Segoe UI',14,'bold')).pack(side='left')
        ttk.Button(top,text='+ Add client',command=self.add_client).pack(side='right')
        clients_area=ttk.Frame(outer)
        clients_area.pack(fill='x',pady=(10,12))
        client_canvas=tk.Canvas(clients_area,bg=p['bg'],highlightthickness=0,height=80)
        client_canvas.pack(side='left',fill='x',expand=True)
        client_scroll=ttk.Scrollbar(clients_area,orient='vertical',command=client_canvas.yview)
        client_canvas.configure(yscrollcommand=client_scroll.set)
        self.buttons=ttk.Frame(client_canvas)
        client_window=client_canvas.create_window(0,0,anchor='nw',window=self.buttons)
        def fit_clients(event=None):
            height=self.buttons.winfo_reqheight()
            client_canvas.configure(height=min(height,184),scrollregion=client_canvas.bbox('all'))
            if height>184:
                client_scroll.pack(side='right',fill='y')
            else:
                client_scroll.pack_forget()
        self.buttons.bind('<Configure>',fit_clients)
        client_canvas.bind('<Configure>',lambda event:client_canvas.itemconfigure(client_window,width=event.width))
        controls = ttk.Frame(outer)
        controls.pack(fill='x',pady=(0,10))
        ttk.Label(controls,text='Timesheet',font=('Segoe UI',15,'bold')).pack(side='left')
        ttk.Button(controls,text='Export month  ↗',style='Accent.TButton',command=self.export).pack(side='right')
        ttk.Button(controls,text='›',width=2,command=lambda:self.shift_month(1)).pack(side='right',padx=(3,14))
        ttk.Button(controls,text='View',command=self.refresh).pack(side='right',padx=(4,0))
        month_entry=ttk.Entry(controls,textvariable=self.month,width=9,justify='center')
        month_entry.pack(side='right')
        month_entry.bind('<Return>',lambda _:self.refresh())
        ttk.Button(controls,text='‹',width=2,command=lambda:self.shift_month(-1)).pack(side='right',padx=(16,4))
        columns = ('client','start','end','duration','billable','rounded','note')
        table = tk.Frame(outer,bg=p['surface'],highlightbackground=p['line'],highlightthickness=1)
        table.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(table, columns=columns, show='headings', selectmode='browse', height=3)
        for key,title,width in zip(columns,['CLIENT / ACTIVITY','STARTED','ENDED','ACTUAL TIME','BILLABLE','BILLABLE H','NOTES'],[155,145,145,100,80,100,195]):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, minwidth=65,anchor='w')
        self.tree.tag_configure('stripe',background=p['stripe'])
        self.tree.tag_configure('running',background=p['active'],foreground=p['green'])
        self.tree.pack(side='left', fill='both', expand=True)
        scroll = ttk.Scrollbar(table, orient='vertical', command=self.tree.yview)
        scroll.pack(side='right', fill='y')
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind('<Double-1>', lambda _: self.edit_entry())
        actions = tk.Frame(outer,bg=p['surface'],padx=12,pady=10)
        actions.pack(fill='x',pady=(1,0))
        ttk.Button(actions,text='+ Add missed time',style='Quiet.TButton',command=lambda:self.edit_entry(new=True)).pack(side='left')
        ttk.Button(actions,text='Edit entry',style='Quiet.TButton',command=self.edit_entry).pack(side='left',padx=4)
        ttk.Button(actions,text='Delete',style='Quiet.TButton',command=self.delete_entry).pack(side='left')
        self.total = label(actions,'',p['text'],p['surface'],11,'bold')
        self.total.pack(side='right')
        footer=ttk.Frame(outer)
        footer.pack(fill='x',pady=(15,0))
        self.status=ttk.Label(footer,text='●  Saved on this computer',foreground=p['green'],font=('Segoe UI',9))
        self.status.pack(side='left')
        ttk.Label(footer,text='Close to minimize  ·  File → Exit to quit',foreground=p['muted'],font=('Segoe UI',9)).pack(side='right')
        self.signature = None
        self.entries_by_id = {}
        self.refresh()

    def shift_month(self, delta):
        try:
            year,month=map(int,self.month.get().split('-'))
            index=year*12+month-1+delta
            self.month.set(f'{index//12:04}-{index%12+1:02}')
            self.refresh()
        except ValueError:
            self.refresh()

    def stop_timer(self):
        self.guard(self.ledger.stop)
        self.refresh()

    def toggle_startup(self):
        try:
            startup.set_enabled(self.startup_enabled.get())
        except OSError as e:
            self.startup_enabled.set(startup.enabled())
            messagebox.showerror('Could not change startup setting',str(e),parent=self.root)

    def guard(self, fn):
        try:
            return fn()
        except Exception as e:
            messagebox.showerror('ClientClock', str(e), parent=self.root)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def close_window(self):
        self.root.iconify()

    def exit_app(self):
        if self.ledger.active() and not messagebox.askyesno('Stop timer and exit?', 'A timer is running. Stop it now and exit ClientClock?', parent=self.root):
            return
        self.ledger.stop()
        self.root.destroy()

    def add_client(self):
        win=tk.Toplevel(self.root)
        win.title('Add client or activity')
        win.configure(bg=self.colors['bg'])
        win.transient(self.root)
        win.grab_set()
        titlebar(win,self.actual_theme=='Dark')
        frame=ttk.Frame(win,padding=26)
        frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='Who are you working with?',font=('Segoe UI',16,'bold')).pack(anchor='w')
        ttk.Label(frame,text='Add a client, project, or everyday activity.',foreground=self.colors['muted']).pack(anchor='w',pady=(5,20))
        ttk.Label(frame,text='Name').pack(anchor='w',pady=(0,6))
        name=tk.StringVar()
        field=ttk.Entry(frame,textvariable=name,width=42)
        field.pack(fill='x')
        billable=tk.BooleanVar(value=True)
        ttk.Checkbutton(frame,text='Billable by default',variable=billable).pack(anchor='w',pady=(10,0))
        ttk.Label(frame,text='New entries inherit this setting. You can override each activity.',
                  foreground=self.colors['muted'],wraplength=370).pack(anchor='w',pady=(0,4))
        def save(event=None):
            try:
                self.ledger.client(name.get(),default_billable=billable.get())
                win.destroy()
                self.refresh()
            except ValueError as e:
                messagebox.showerror('Could not add client',str(e),parent=win)
        ttk.Button(frame,text='Add client / activity',style='Accent.TButton',command=save).pack(fill='x',pady=(20,0))
        win.bind('<Return>',save)
        win.bind('<Escape>',lambda _:win.destroy())
        field.focus_set()

    def manage_client(self, client):
        win = tk.Toplevel(self.root)
        win.title('Manage client / activity')
        win.configure(bg=self.colors['bg'])
        win.transient(self.root)
        titlebar(win,self.actual_theme=='Dark')
        frame = ttk.Frame(win, padding=20)
        frame.pack(fill='both', expand=True)
        value = tk.StringVar(value=client['name'])
        ttk.Label(frame, text='Name').pack(anchor='w')
        ttk.Entry(frame, textvariable=value, width=36).pack(pady=8)
        billable=tk.BooleanVar(value=bool(client['default_billable']))
        ttk.Checkbutton(frame,text='Billable by default',variable=billable).pack(anchor='w')
        ttk.Label(frame,text='Applies to new entries only. Edit an activity to change its billing status.',
                  foreground=self.colors['muted'],wraplength=310).pack(anchor='w',pady=(0,12))
        def rename():
            try:
                self.ledger.client(value.get(),client['id'],default_billable=billable.get())
                win.destroy()
                self.refresh()
            except Exception as e:
                messagebox.showerror('ClientClock', str(e), parent=win)
        def archive():
            if messagebox.askyesno('Archive client?', 'Hide this client from timer buttons? Existing time entries remain in your reports.', parent=win):
                try:
                    self.ledger.archive(client['id'])
                    win.destroy()
                    self.refresh()
                except Exception as e:
                    messagebox.showerror('ClientClock', str(e), parent=win)
        ttk.Button(frame,text='Save client',command=rename).pack(fill='x')
        ttk.Button(frame, text='Archive client', command=archive).pack(fill='x', pady=8)

    def toggle(self, client_id):
        self.guard(lambda: self.ledger.toggle(client_id))
        self.refresh()

    def refresh(self, quiet=False):
        self.update_day_total()
        try:
            month_bounds(self.month.get())
            entries = self.ledger.entries(self.month.get())
        except ValueError as e:
            if not quiet:
                messagebox.showerror('Choose month', str(e), parent=self.root)
            return
        clients, active = self.ledger.clients(), self.ledger.active()
        p=self.colors
        signature = ([(c['id'], c['name']) for c in clients], active['client_id'] if active else None)
        if signature != self.signature:
            self.signature = signature
            for child in self.buttons.winfo_children():
                child.destroy()
            if not clients:
                ttk.Label(self.buttons,text='Add your first client or activity to get started.',foreground=p['muted']).grid(sticky='w',pady=20)
            for i, c in enumerate(clients):
                running = active and active['client_id'] == c['id']
                fill=p['active'] if running else p['surface']
                card=Panel(self.buttons,fill,p['bg'],border=p['green'] if running else p['line'],radius=8,padding=6,width=165)
                card.grid(row=i//6,column=i%6,sticky='ew',padx=(0,6 if i%6<5 else 0),pady=(0,5))
                self.buttons.columnconfigure(i%6,weight=1,uniform='client')
                head=tk.Frame(card.body,bg=fill)
                head.pack(fill='x')
                ttk.Button(head,text=('●  ' if running else '▶  ')+c['name'],width=12,style='Running.TButton' if running else 'Card.TButton',
                           command=lambda cid=c['id']:self.toggle(cid)).pack(side='left',fill='x',expand=True)
                more=tk.Button(head,text='⋯',command=lambda cl=c:self.manage_client(cl),bg=fill,fg=p['muted'],
                               activebackground=p['soft'],activeforeground=p['text'],bd=0,font=('Segoe UI',10),cursor='hand2',takefocus=True)
                more.pack(side='right',padx=(5,0))
                card.bind('<Button-1>',lambda _,cid=c['id']:self.toggle(cid))
        self.entries_by_id = {str(e['id']): e for e in entries}
        for iid in self.tree.get_children():
            if iid not in self.entries_by_id:
                self.tree.delete(iid)
        for i, e in enumerate(entries):
            elapsed=max(0,(e['end'] if e['end'] is not None else time.time())-e['start'])
            values=(e['name'],self.display_time(e['start']),self.display_time(e['end']) if e['end'] is not None else 'Running…',
                    duration(elapsed),'Yes' if e['billable'] else 'No',
                    f'{rounded_hours(elapsed) if e["billable"] else 0:.2f}',e['note'].replace('\n',' · '))
            if self.tree.exists(str(e['id'])):
                self.tree.item(str(e['id']),values=values,tags=('running' if e['end'] is None else 'stripe' if i%2 else '',))
            else:
                self.tree.insert('',i,iid=str(e['id']),values=values,tags=('running' if e['end'] is None else 'stripe' if i%2 else '',))
        report_rows=self.ledger.export_rows(self.month.get())
        seconds=sum(r['seconds'] for r in report_rows)
        rounded=sum(r['rounded_hours'] for r in report_rows)
        nonbillable=sum(r['nonbillable_seconds'] for r in report_rows)
        self.total.config(text=f'Month complete: {seconds/3600:.2f} h actual  ·  {rounded:.2f} h billable  ·  {nonbillable/3600:.2f} h non-billable',font=('Segoe UI',9,'bold'))

    @staticmethod
    def fmt(timestamp):
        return dt.datetime.fromtimestamp(timestamp).strftime('%Y-%m-%d %H:%M:%S')

    @staticmethod
    def display_time(timestamp):
        return dt.datetime.fromtimestamp(timestamp).strftime('%b %d · %I:%M %p')

    def tick(self):
        if self.theme_mode.get()=='System' and system_theme()!=self.actual_theme:
            self.build_ui()
        while not self.commands.empty():
            if self.commands.get() == 'show':
                self.show()
        active = self.ledger.active()
        self.timer_eyebrow.config(text=('●  TRACKING NOW  ·  '+('Billable' if active['billable'] else 'Non-billable')) if active else 'YOUR NEXT FOCUS')
        self.stop_button.state(['!disabled'] if active else ['disabled'])
        self.note_button.state(['!disabled'] if active else ['disabled'])
        self.timer_name.config(text=active['name'] if active else 'Ready when you are')
        self.timer_value.config(text=duration(time.time()-active['start']) if active else '00:00:00')
        self.timer_hint.config(text=('Timer has been running over 8 hours — check the start time before billing.' if active and time.time()-active['start'] > 28800 else
                                    ('Notes: '+active['note'].replace('\n',' ')[:80]+('…' if len(active['note'])>80 else '')) if active and active['note'] else
                                    'Switch clients with a click, or use your Stream Deck.' if active else
                                    'Choose a client below. Your Stream Deck works here, too.'))
        self.refresh(quiet=True)
        self.root.after(1000, self.tick)

    def update_day_total(self):
        today=self.ledger.day_totals()
        self.daily_total.config(text=f"Today {today['date'].strftime('%b %d')}  ·  Actual {duration(today['seconds'])}  ·  Billable {today['rounded_hours']:.2f} h  ·  Non-billable {today['nonbillable_seconds']/3600:.2f} h")

    def edit_running_note(self):
        active=self.ledger.active()
        if active:
            self.edit_note(active)

    def edit_note(self,entry):
        win=tk.Toplevel(self.root)
        win.title('Edit running activity')
        win.configure(bg=self.colors['bg'])
        win.transient(self.root)
        titlebar(win,self.actual_theme=='Dark')
        win.grab_set()
        frame=ttk.Frame(win,padding=24)
        frame.pack(fill='both',expand=True)
        ttk.Label(frame,text=entry['name'],font=('Segoe UI',16,'bold')).pack(anchor='w')
        ttk.Label(frame,text='Update notes or billing status while your timer keeps running.',
                  foreground=self.colors['muted'],wraplength=450).pack(anchor='w',pady=(6,16))
        billable=tk.BooleanVar(value=bool(entry['billable']))
        ttk.Checkbutton(frame,text='Billable activity',variable=billable).pack(anchor='w',pady=(0,10))
        ttk.Label(frame,text='Notes').pack(anchor='w',pady=(0,6))
        note=tk.Text(frame,width=55,height=7,wrap='word',font=('Segoe UI',11),
                     bg=self.colors['surface'],fg=self.colors['text'],insertbackground=self.colors['text'],
                     highlightbackground=self.colors['line'],highlightcolor=self.colors['accent'],highlightthickness=1,bd=0,padx=10,pady=10)
        note.insert('1.0',entry['note'])
        note.pack(fill='both',expand=True)
        ttk.Label(frame,text='Up to 2,000 characters. Ctrl+Enter to save.',foreground=self.colors['muted']).pack(anchor='w',pady=8)
        def save(event=None):
            try:
                # Capture the original entry ID: a Stream Deck switch while
                # this editor is open must never attach notes to the new task.
                self.ledger.save_note(entry['id'],note.get('1.0','end-1c'),billable=billable.get())
                win.destroy()
                self.refresh()
            except ValueError as e:
                messagebox.showerror('Could not save activity',str(e),parent=win)
        actions=ttk.Frame(frame)
        actions.pack(fill='x',pady=(8,0))
        ttk.Button(actions,text='Cancel',command=win.destroy).pack(side='left')
        ttk.Button(actions,text='Save activity',style='Accent.TButton',command=save).pack(side='right')
        win.bind('<Control-Return>',save)
        win.bind('<Escape>',lambda _:win.destroy())
        note.focus_set()

    def edit_entry(self, new=False):
        selected = self.tree.selection()
        if not new and not selected:
            messagebox.showinfo('Select an entry', 'Choose a timesheet row first.', parent=self.root)
            return
        entry = None if new else self.entries_by_id[selected[0]]
        if entry and entry['end'] is None:
            self.edit_note(entry)
            return
        clients = self.ledger.clients(include_archived=True)
        if not clients:
            self.add_client()
            return
        win = tk.Toplevel(self.root)
        win.title('Add missed time' if new else 'Edit time entry')
        win.configure(bg=self.colors['bg'])
        win.transient(self.root)
        titlebar(win,self.actual_theme=='Dark')
        win.grab_set()
        frame = ttk.Frame(win, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Client / activity').pack(anchor='w')
        names = [c['name'] for c in clients]
        client = ttk.Combobox(frame, values=names, state='readonly', width=42)
        client.current(next((i for i,c in enumerate(clients) if entry and c['id']==entry['client_id']), 0))
        client.pack(fill='x', pady=(4, 12))
        billable=tk.BooleanVar(value=bool(entry['billable'] if entry else clients[client.current()]['default_billable']))
        ttk.Checkbutton(frame,text='Billable activity',variable=billable).pack(anchor='w',pady=(0,8))
        if new:
            client.bind('<<ComboboxSelected>>',lambda _:billable.set(bool(clients[client.current()]['default_billable'])))
        values = []
        for label, value in [('Start', self.fmt(entry['start'] if entry else time.time()-3600)),
                             ('End', self.fmt(entry['end'] if entry else time.time())), ('Notes', entry['note'] if entry else '')]:
            ttk.Label(frame, text=label + (' · YYYY-MM-DD HH:MM:SS (local time)' if label != 'Notes' else '')).pack(anchor='w')
            var = tk.StringVar(value=value)
            ttk.Entry(frame, textvariable=var, width=48).pack(fill='x', pady=(4, 12))
            values.append(var)
        ttk.Label(frame, text='Entries cannot overlap. Original times are shown even for sessions crossing months.', wraplength=380, foreground=self.colors['muted']).pack(anchor='w', pady=(0, 12))
        def save():
            try:
                dates = [dt.datetime.strptime(v.get(), '%Y-%m-%d %H:%M:%S').timestamp() for v in values[:2]]
                self.ledger.save_entry(clients[client.current()]['id'],dates[0],dates[1],values[2].get(),entry['id'] if entry else None,billable=billable.get())
                win.destroy()
                self.refresh()
            except Exception as e:
                messagebox.showerror('Could not save entry', str(e), parent=win)
        ttk.Button(frame, text='Save entry', style='Accent.TButton', command=save).pack(fill='x')

    def delete_entry(self):
        selected = self.tree.selection()
        if selected and messagebox.askyesno('Delete time entry?', 'Permanently delete this selected entry?', parent=self.root):
            self.guard(lambda: self.ledger.delete_entry(int(selected[0])))
            self.refresh()

    def export(self):
        def do_export():
            month = self.month.get()
            month_bounds(month)
            if self.ledger.active():
                messagebox.showinfo('Running timer excluded', 'Exports contain completed entries only. Stop your timer first if you want to include it.', parent=self.root)
            folder = filedialog.askdirectory(title='Choose where to save monthly timesheets', parent=self.root)
            if not folder:
                return
            paths = [Path(folder)/f'ClientClock-{month}-{suffix}.csv' for suffix in ['details','summary','daily']]
            if any(p.exists() for p in paths) and not messagebox.askyesno('Replace exports?', 'Files for this month already exist. Replace them?', parent=self.root):
                return
            # Calculate both reports from a single locked ledger snapshot.
            with self.ledger.lock:
                reports = [self.ledger.csv(month),self.ledger.csv(month,summary=True),self.ledger.csv(month,daily=True)]
            for p, report in zip(paths, reports):
                p.write_text(report, encoding='utf-8-sig', newline='')
            messagebox.showinfo('Export ready',f'Saved detailed timesheet, client totals, and daily totals to:\n{folder}',parent=self.root)
        self.guard(do_export)

    def pair(self):
        win = tk.Toplevel(self.root)
        win.title('Connect your Stream Deck')
        win.configure(bg=self.colors['bg'])
        win.transient(self.root)
        titlebar(win,self.actual_theme=='Dark')
        frame = ttk.Frame(win, padding=24)
        frame.pack(fill='both', expand=True)
        text = ('1. Install com.local.clientclock.streamDeckPlugin included with this app.\n\n'
                '2. Drag “Client timer” onto a Stream Deck key.\n\n'
                '3. On your first key only, paste the connection code below into Connection settings. It is shared by all buttons.\n\n'
                '4. Click “Load clients”, then choose a client or activity.\n\n'
                'For additional keys, just choose the client. Keep ClientClock running (minimized is fine).')
        ttk.Label(frame, text=text, wraplength=440).pack(anchor='w')
        code = ttk.Entry(frame, width=66)
        code.insert(0, self.token)
        code.config(state='readonly')
        code.pack(fill='x', pady=16)
        def copy():
            self.root.clipboard_clear()
            self.root.clipboard_append(self.token)
            copy_btn.config(text='Copied!')
        copy_btn = ttk.Button(frame, text='Copy connection code', command=copy)
        copy_btn.pack(fill='x')
        ttk.Label(frame, text=f'Local port: {PORT} · No account or internet connection required.', foreground=self.colors['muted']).pack(pady=(12, 0))

    def phonebox_setup(self):
        if self.phonebox is None:
            return
        win = tk.Toplevel(self.root)
        win.title('ClientClock · PhoneBox setup')
        win.transient(self.root)
        win.configure(bg=self.colors['bg'])
        titlebar(win, self.actual_theme == 'Dark')
        frame = ttk.Frame(win, padding=24)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='ClientClock on your phone', font=('Segoe UI', 16, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='Use PhoneBox’s desktop agent and a Custom HTML widget.\n'
                  'All client buttons share this app’s existing connection automatically.\n'
                  'Client names and the running timer are sent to your paired PhoneBox panel.',
                  wraplength=520).pack(anchor='w', pady=12)
        enabled = tk.BooleanVar(value=self.phonebox.enabled)
        port = tk.StringVar(value=str(self.phonebox.port))
        ttk.Checkbutton(frame, text='Enable PhoneBox while ClientClock is running', variable=enabled).pack(anchor='w')
        row = ttk.Frame(frame)
        row.pack(fill='x', pady=8)
        ttk.Label(row, text='PhoneBox desktop port:').pack(side='left')
        ttk.Entry(row, textvariable=port, width=8).pack(side='left', padx=10)
        def save():
            try:
                self.phonebox.configure(enabled.get(), port.get())
                status.config(text='Saved. Checking connection…')
            except (OSError, ValueError) as exc:
                messagebox.showerror('PhoneBox setup', str(exc), parent=win)
        ttk.Button(row, text='Save', command=save).pack(side='left')
        status = ttk.Label(frame, text=self.phonebox.status, wraplength=520)
        status.pack(anchor='w', pady=8)
        def update_status():
            if win.winfo_exists():
                status.config(text=self.phonebox.status)
                win.after(1000, update_status)
        win.after(1000, update_status)
        ttk.Label(frame, text='Save any edits in PhoneBox first. The button below adds a ClientClock\n'
                  'page and three shortcuts; existing pages and settings are kept.\n'
                  'A backup is saved in your local data/backups folder.', wraplength=520).pack(anchor='w', pady=8)
        def install():
            install_button.config(state='disabled', text='Adding ClientClock…')
            result = queue.Queue()
            # Read Tk variables only on the UI thread.
            try:
                selected_port = phonebox.port_number(port.get())
            except ValueError as exc:
                install_button.config(state='normal', text='Add ClientClock to PhoneBox')
                messagebox.showerror('PhoneBox setup', str(exc), parent=win)
                return
            def work():
                try:
                    result.put((True, phonebox.install_controls(BASE, DATA, selected_port)))
                except Exception as exc:
                    result.put((False, str(exc)))
            def finish():
                if not win.winfo_exists():
                    return
                try:
                    ok, text = result.get_nowait()
                except queue.Empty:
                    win.after(100, finish)
                    return
                install_button.config(state='normal', text='Add ClientClock to PhoneBox')
                if ok:
                    try:
                        self.phonebox.configure(True, selected_port)
                        enabled.set(True)
                    except OSError:
                        text += '\nEnable PhoneBox and Save to start publishing the timer.'
                    messagebox.showinfo('PhoneBox ready', text + '\nIf your phone uses a selected page list, enable ClientClock under PhoneBox → Phones.', parent=win)
                else:
                    messagebox.showerror('PhoneBox setup', text, parent=win)
            threading.Thread(target=work, daemon=True).start()
            win.after(100, finish)
        install_button = ttk.Button(frame, text='Add ClientClock to PhoneBox', style='Accent.TButton', command=install)
        install_button.pack(fill='x', pady=8)
        advanced = ttk.Frame(frame)
        advanced.pack(fill='x')
        def show_advanced():
            if advanced.winfo_children():
                for child in advanced.winfo_children():
                    child.destroy()
                return
            text = tk.Text(advanced, width=72, height=9, wrap='word', font=('Consolas', 9))
            text.insert('1.0', json.dumps(phonebox.shortcut_settings(), indent=2, ensure_ascii=False))
            text.config(state='disabled')
            text.pack(fill='both', expand=True, pady=8)
        ttk.Button(frame, text='Advanced: show shortcut settings', command=show_advanced).pack(fill='x')
        ttk.Button(frame, text='Open PhoneBox widget & instructions',
                   command=lambda: os.startfile(BASE/'phonebox')).pack(fill='x', pady=(8, 0))

    def backup(self):
        path = filedialog.asksaveasfilename(title='Back up all ClientClock data', defaultextension='.sqlite3',
                    initialfile='ClientClock-backup-'+dt.date.today().isoformat()+'.sqlite3', parent=self.root)
        if path:
            self.guard(lambda: self.ledger.backup(path))


def main():
    # Shortcut launches must never open a database or create a second app instance.
    if any(arg.startswith('--phonebox-') for arg in sys.argv[1:]):
        import argparse
        parser = argparse.ArgumentParser()
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument('--phonebox-toggle', metavar='CLIENT_ID')
        group.add_argument('--phonebox-stop', action='store_true')
        group.add_argument('--phonebox-show', action='store_true')
        args = parser.parse_args()
        action = 'toggle' if args.phonebox_toggle is not None else 'stop' if args.phonebox_stop else 'show'
        phonebox.run_action(DATA, PORT, action, args.phonebox_toggle)
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    DATA.mkdir(parents=True, exist_ok=True)
    config_path = DATA/'connection.json'
    if config_path.exists():
        token = json.loads(config_path.read_text())['token']
    else:
        token = secrets.token_hex(32)
        # Exclusive creation avoids mismatched codes on simultaneous launches.
        try:
            with config_path.open('x') as f:
                json.dump({'token': token}, f)
        except FileExistsError:
            token = json.loads(config_path.read_text())['token']
    ledger = Ledger(DATA/'clientclock.sqlite3')
    commands = queue.Queue()
    try:
        server = Server(('127.0.0.1', PORT), handler_for(ledger, token, commands))
    except OSError:
        if '--minimized' in sys.argv:
            ledger.db.close()
            return
        try:
            req = urllib.request.Request(f'http://127.0.0.1:{PORT}/v1/show', data=b'{}', headers={'Authorization': 'Bearer '+token}, method='POST')
            urllib.request.urlopen(req, timeout=3).close()
        except Exception:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror('ClientClock could not start', f'The local connection port {PORT} is already in use. Close the other copy of ClientClock or check the port setting.')
            root.destroy()
        return
    backup_dir = DATA/'backups'
    backup_dir.mkdir(exist_ok=True)
    backup_path = backup_dir/f'{dt.date.today().isoformat()}.sqlite3'
    if not backup_path.exists():
        ledger.backup(backup_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = tk.Tk()
    bridge = phonebox.Bridge(DATA, token, PORT)
    bridge.start()
    App(root, ledger, token, commands, bridge)
    if '--minimized' in sys.argv:
        root.after(0,root.iconify)
    try:
        root.mainloop()
    finally:
        bridge.close()
        server.shutdown()
        server.server_close()
        ledger.db.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        messagebox.showerror('ClientClock could not start', str(exc))
