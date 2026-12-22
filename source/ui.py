"""Small native UI components and appearance palettes."""
import tkinter as tk

PALETTES = {
    'Light': dict(bg='#f5f6fa', surface='#ffffff', soft='#edf0f6', text='#1c2940', muted='#6c788d',
                  line='#e4e8f0', accent='#5257da', hover='#4146c3', tint='#eef0ff', active='#eef9f5',
                  green='#167757', hero='#17263e', hero_muted='#a6b7cf', mint='#9de3c6', stripe='#fafbfe'),
    'Dark': dict(bg='#111722', surface='#1b2433', soft='#263247', text='#edf2fc', muted='#a0aec3',
                 line='#334158', accent='#8884ff', hover='#a09aff', tint='#302e50', active='#1b3c34',
                 green='#93dfbd', hero='#202e45', hero_muted='#b1bfd3', mint='#a2e9c9', stripe='#1f2a3b'),
}


def system_theme():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
            return 'Light' if winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] else 'Dark'
    except OSError:
        return 'Light'


def titlebar(root, dark):
    try:
        import ctypes
        root.update_idletasks()
        hwnd=ctypes.windll.user32.GetParent(root.winfo_id())
        enabled=ctypes.c_int(int(dark))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd,20,ctypes.byref(enabled),ctypes.sizeof(enabled))
    except (AttributeError,OSError):
        pass


class Panel(tk.Canvas):
    """A rounded background containing ordinary, keyboard-accessible Tk widgets."""
    def __init__(self, parent, fill, background, border=None, radius=16, padding=18, **kwargs):
        super().__init__(parent, bg=background, highlightthickness=0, bd=0, **kwargs)
        self.fill, self.border, self.radius, self.padding = fill, border or fill, radius, padding
        self.body = tk.Frame(self, bg=fill, bd=0)
        self.shape = self.create_polygon(0, 0, 1, 1, smooth=True, fill=fill, outline=self.border)
        self.window = self.create_window(padding, padding, anchor='nw', window=self.body)
        self.bind('<Configure>', self.layout)
        self.body.bind('<Configure>', self.fit_height)

    def fit_height(self, event=None):
        height = self.body.winfo_reqheight() + self.padding * 2
        if int(float(self.cget('height'))) != height:
            self.configure(height=height)

    def layout(self, event=None):
        w, h, r = self.winfo_width()-1, self.winfo_height()-1, self.radius
        self.coords(self.shape, r, 1, w-r, 1, w, 1, w, r, w, h-r, w, h,
                    w-r, h, r, h, 1, h, 1, h-r, 1, r, 1, 1)
        self.itemconfigure(self.window, width=max(1, w-self.padding*2))


def label(parent, text, color, background, size=10, weight='normal', **kwargs):
    return tk.Label(parent, text=text, fg=color, bg=background, font=('Segoe UI', size, weight), bd=0, **kwargs)


def clock_mark(parent, bg, ink, size=38):
    canvas = tk.Canvas(parent, width=size, height=size, bg=bg, highlightthickness=0)
    canvas.create_oval(6, 6, size-6, size-6, outline=ink, width=2)
    canvas.create_line(size/2, 11, size/2, size/2, size-12, size/2+4, fill=ink, width=2, capstyle='round')
    return canvas
