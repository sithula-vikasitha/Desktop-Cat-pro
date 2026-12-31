import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

if sys.platform == "win32":
    import winreg
else:
    winreg = None

APP_NAME = "Desktop Pet"
REG_NAME = "DesktopPet"
EXE_NAME = "DesktopPet.exe"
UNINSTALL_BAT = "Uninstall_DesktopPet.bat"
RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"

# ---- Palette (matches the Desktop Pet right-click menu)
HEADER_BG = "#2D2336"
ACCENT = "#FF7A59"
ACCENT_HOVER = "#FF623D"
BG = "#FFF9F2"
CARD_BG = "#FFFFFF"
BORDER = "#E8D9CC"
FG = "#3A2D34"
MUTED = "#7F6D66"
BTN_SEC_BG = "#EFE6DE"
BTN_SEC_HOVER = "#E3D6CA"
SUCCESS = "#2E9E6B"


def resource_path(*parts):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def ps_quote(value):
    return "'" + value.replace("'", "''") + "'"


def get_install_dir():
    return os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
        "Programs",
        "DesktopPet",
    )


def detect_existing_install():
    local_programs = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs")
    candidates = [
        os.path.join(local_programs, "DesktopPet", EXE_NAME),
        os.path.join(local_programs, "PurrPal", "PurrPal.exe"),
        os.path.join(local_programs, "DesktopCat", "CatPet.exe"),
    ]
    return any(os.path.isfile(p) for p in candidates)


def stop_running_instances():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    for image in (EXE_NAME, "PurrPal.exe", "CatPet.exe"):
        subprocess.run(
            ["taskkill", "/f", "/im", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    time.sleep(0.5)


def cleanup_legacy_dirs():
    local_programs = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs")
    for folder in ("PurrPal", "DesktopCat"):
        path = os.path.join(local_programs, folder)
        if os.path.isdir(path):
            try:
                shutil.rmtree(path, ignore_errors=True)
            except OSError:
                pass


def cleanup_legacy_shortcuts():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    script = (
        "$desktop=[Environment]::GetFolderPath('Desktop'); "
        "$startMenu=[Environment]::GetFolderPath('Programs'); "
        "$startup=[Environment]::GetFolderPath('Startup'); "
        "foreach($dir in @($desktop,$startMenu,$startup)) { "
        "  foreach($name in @('Desktop Cat.lnk','PurrPal.lnk','Desktop Pet.lnk')) { "
        "    $old=Join-Path $dir $name; "
        "    if(Test-Path $old) { Remove-Item $old -Force -ErrorAction SilentlyContinue } "
        "  } "
        "}; "
        "foreach($name in @('Desktop Cat Uninstall.lnk','PurrPal Uninstall.lnk')) { "
        "  $oldUn=Join-Path $startMenu $name; "
        "  if(Test-Path $oldUn) { Remove-Item $oldUn -Force -ErrorAction SilentlyContinue } "
        "}"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
    )


def create_shortcuts(install_dir, icon_path):
    exe_path = os.path.join(install_dir, EXE_NAME)
    script = (
        "$ErrorActionPreference='Stop'; "
        "$ws=New-Object -ComObject WScript.Shell; "
        "$desktop=[Environment]::GetFolderPath('Desktop'); "
        "$startMenu=[Environment]::GetFolderPath('Programs'); "
        "$dirs=@($desktop,$startMenu); "
        "foreach($dir in $dirs) { "
        f"$sc=$ws.CreateShortcut((Join-Path $dir '{APP_NAME}.lnk')); "
        f"$sc.TargetPath={ps_quote(exe_path)}; "
        f"$sc.WorkingDirectory={ps_quote(install_dir)}; "
        f"$sc.IconLocation={ps_quote(icon_path)}; "
        "$sc.Save() }; "
        f"$uninstall=$ws.CreateShortcut((Join-Path $startMenu '{APP_NAME} Uninstall.lnk')); "
        f"$uninstall.TargetPath={ps_quote(os.path.join(install_dir, UNINSTALL_BAT))}; "
        f"$uninstall.WorkingDirectory={ps_quote(install_dir)}; "
        f"$uninstall.IconLocation={ps_quote(icon_path)}; "
        "$uninstall.Save()"
    )
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def configure_startup(exe_path, enabled):
    if winreg is None:
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_REG_PATH, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, REG_NAME, 0, winreg.REG_SZ, f'"{exe_path}"')
        else:
            try:
                winreg.DeleteValue(key, REG_NAME)
            except FileNotFoundError:
                pass
        for old_name in ("PurrPal", "DesktopCat"):
            try:
                winreg.DeleteValue(key, old_name)
            except FileNotFoundError:
                pass


class InstallerApp:
    def __init__(self, root):
        self.root = root
        self.busy = False
        self.done = False
        self.is_update = detect_existing_install()
        self.startup_var = tk.BooleanVar(value=True)
        self.launch_var = tk.BooleanVar(value=False)  # Do NOT auto-launch unless user toggles it ON
        self.cat_img = None

        root.title(f"{APP_NAME} Setup" + (" (Update)" if self.is_update else ""))
        root.resizable(False, False)
        root.configure(bg=BG)
        try:
            root.iconbitmap(resource_path("payload", "cat_icon.ico"))
        except tk.TclError:
            pass

        self._build_ui()

        # Fit height dynamically so footer buttons are NEVER clipped at any DPI
        root.update_idletasks()
        w = max(450, root.winfo_reqwidth())
        h = max(430, root.winfo_reqheight())
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    def _make_switch(self, parent, text, var, subtitle=None):
        row = tk.Frame(parent, bg=CARD_BG, cursor="hand2")
        row.pack(fill="x", padx=16, pady=5)

        txt_box = tk.Frame(row, bg=CARD_BG)
        txt_box.pack(side="left", fill="x", expand=True)
        lbl = tk.Label(txt_box, text=text, bg=CARD_BG, fg=FG,
                       font=("Segoe UI", 9, "bold"), anchor="w")
        lbl.pack(fill="x")
        widgets = [row, txt_box, lbl]
        if subtitle:
            sub = tk.Label(txt_box, text=subtitle, bg=CARD_BG, fg=MUTED,
                           font=("Segoe UI", 7), anchor="w")
            sub.pack(fill="x")
            widgets.append(sub)

        sw = tk.Canvas(row, width=38, height=20, bg=CARD_BG, highlightthickness=0, bd=0)
        sw.pack(side="right", padx=(10, 0))
        widgets.append(sw)

        def draw():
            sw.delete("all")
            on = var.get()
            track = ACCENT if on else "#D8CCC3"
            knob_x = 20 if on else 2
            sw.create_oval(1, 1, 19, 19, fill=track, outline="")
            sw.create_oval(19, 1, 37, 19, fill=track, outline="")
            sw.create_rectangle(10, 1, 28, 19, fill=track, outline="")
            sw.create_oval(knob_x, 3, knob_x + 14, 17, fill="#FFFFFF", outline="")

        draw()

        def toggle(_e=None):
            if self.busy or self.done:
                return
            var.set(not var.get())
            draw()

        for w in widgets:
            w.bind("<ButtonRelease-1>", toggle)

        return draw

    def _build_ui(self):
        # ---- Hero header (top)
        hdr = tk.Frame(self.root, bg=HEADER_BG)
        hdr.pack(side="top", fill="x")
        tk.Frame(hdr, bg=ACCENT, height=3).pack(fill="x", side="bottom")

        hdr_inner = tk.Frame(hdr, bg=HEADER_BG)
        hdr_inner.pack(fill="x", padx=22, pady=16)

        sprite_path = resource_path("payload", "idle_1.png")
        if os.path.isfile(sprite_path):
            try:
                self.cat_img = tk.PhotoImage(file=sprite_path)
                tk.Label(hdr_inner, image=self.cat_img, bg=HEADER_BG, bd=0).pack(side="left", padx=(0, 14))
            except tk.TclError:
                self.cat_img = None
        if self.cat_img is None:
            tk.Label(hdr_inner, text="\U0001F431", bg=HEADER_BG, fg="#FFFFFF",
                     font=("Segoe UI Emoji", 28)).pack(side="left", padx=(0, 12))

        title_box = tk.Frame(hdr_inner, bg=HEADER_BG)
        title_box.pack(side="left", fill="x", expand=True)
        title_row = tk.Frame(title_box, bg=HEADER_BG)
        title_row.pack(fill="x")
        tk.Label(title_row, text=APP_NAME, bg=HEADER_BG, fg="#FFFFFF",
                 font=("Segoe UI", 19, "bold"), anchor="w").pack(side="left")
        if self.is_update:
            tk.Label(title_row, text="UPDATE", bg=ACCENT, fg="#FFFFFF",
                     font=("Segoe UI", 7, "bold"), padx=7, pady=2).pack(side="left", padx=(10, 0))
        sub_txt = (
            "Previous version found — ready to update safely"
            if self.is_update
            else "Your cozy pixel cat companion for Windows"
        )
        tk.Label(title_box, text=sub_txt,
                 bg=HEADER_BG, fg="#D7CDE0", font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(2, 0))

        # ---- Footer buttons (pack BOTTOM FIRST so they are ALWAYS visible!)
        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=22, pady=(8, 16))

        self.btn_cancel = tk.Button(
            footer, text="Cancel", width=11, bg=BTN_SEC_BG, fg=FG,
            activebackground=BTN_SEC_HOVER, activeforeground=FG,
            relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
            cursor="hand2", pady=8, command=self.root.destroy,
        )
        self.btn_cancel.pack(side="right", padx=(8, 0))
        self.btn_cancel.bind("<Enter>", lambda _e: self.btn_cancel.configure(bg=BTN_SEC_HOVER))
        self.btn_cancel.bind("<Leave>", lambda _e: self.btn_cancel.configure(bg=BTN_SEC_BG))

        primary_label = "Update Now" if self.is_update else "Install Now"
        self.btn_install = tk.Button(
            footer, text=primary_label, width=15, bg=ACCENT, fg="#FFFFFF",
            activebackground=ACCENT_HOVER, activeforeground="#FFFFFF",
            relief="flat", bd=0, font=("Segoe UI", 9, "bold"),
            cursor="hand2", pady=8, command=self.start_install,
        )
        self.btn_install.pack(side="right")
        self.btn_install.bind("<Enter>", lambda _e: (
            self.btn_install.configure(bg="#258458" if self.done else ACCENT_HOVER) if not self.busy else None
        ))
        self.btn_install.bind("<Leave>", lambda _e: (
            self.btn_install.configure(bg=SUCCESS if self.done else ACCENT) if not self.busy else None
        ))

        # ---- Main card (middle)
        card_wrap = tk.Frame(self.root, bg=BG)
        card_wrap.pack(side="top", fill="both", expand=True, padx=22, pady=(14, 6))

        card = tk.Frame(card_wrap, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1)
        card.pack(fill="both", expand=True)

        features = (
            [
                ("\U0001F504", "Updates your existing installation (settings preserved)"),
                ("\U0001F680", "Silent Windows startup — no permission prompts"),
                ("\u2728", "New modern right-click menu & installer"),
            ]
            if self.is_update
            else [
                ("\u2728", "Always on top & transparent — never steals focus"),
                ("\U0001F43E", "Walks, naps, plays & chases your cursor"),
                ("\U0001F680", "Silent Windows startup — no permission prompts"),
            ]
        )
        feat_box = tk.Frame(card, bg=CARD_BG)
        feat_box.pack(fill="x", padx=16, pady=(12, 8))
        for icon, text in features:
            row = tk.Frame(feat_box, bg=CARD_BG)
            row.pack(fill="x", pady=2)
            tk.Label(row, text=icon, bg=CARD_BG, fg=ACCENT,
                     font=("Segoe UI Emoji", 10), width=2).pack(side="left", padx=(0, 6))
            tk.Label(row, text=text, bg=CARD_BG, fg=FG,
                     font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x")

        tk.Frame(card, bg="#F0E6DC", height=1).pack(fill="x", padx=16, pady=4)

        self._make_switch(
            card, "Start automatically with Windows", self.startup_var,
            subtitle="Uses per-user Windows Registry (no admin prompt)",
        )
        self._make_switch(
            card, "Launch Desktop Pet after finishing", self.launch_var,
            subtitle="Leave off if you want to open it later",
        )

        # ---- Install path caption & progress bar
        install_dir = get_install_dir()
        self.status_lbl = tk.Label(card, text=f"Location: {install_dir}",
                                   bg=CARD_BG, fg=MUTED, font=("Segoe UI", 7), anchor="w")
        self.status_lbl.pack(fill="x", padx=16, pady=(6, 4))

        self.prog_canvas = tk.Canvas(card, height=6, bg="#F0E6DC", highlightthickness=0, bd=0)
        self.prog_canvas.pack(fill="x", padx=16, pady=(0, 12))
        self.prog_rect = self.prog_canvas.create_rectangle(0, 0, 0, 6, fill=ACCENT, outline="")

    def _set_progress(self, pct, msg, color=ACCENT):
        def apply():
            self.status_lbl.configure(text=msg, fg=SUCCESS if pct >= 100 else MUTED)
            total_w = max(1, self.prog_canvas.winfo_width())
            self.prog_canvas.coords(self.prog_rect, 0, 0, int(total_w * pct / 100.0), 6)
            self.prog_canvas.itemconfigure(self.prog_rect, fill=color)
        self.root.after(0, apply)

    def start_install(self):
        if self.done:
            self.root.destroy()
            return
        if self.busy:
            return
        self.busy = True
        self.btn_install.configure(
            state="disabled",
            text="Updating..." if self.is_update else "Installing...",
        )
        self.btn_cancel.configure(state="disabled")
        threading.Thread(target=self._run_install, daemon=True).start()

    def _run_install(self):
        source_dir = resource_path("payload")
        install_dir = get_install_dir()
        exe_path = os.path.join(install_dir, EXE_NAME)
        startup_on = self.startup_var.get()
        launch_now = self.launch_var.get()
        try:
            self._set_progress(15, "Stopping running Desktop Pet...")
            stop_running_instances()

            self._set_progress(35, "Removing legacy files...")
            cleanup_legacy_dirs()

            self._set_progress(55, "Updating Desktop Pet files..." if self.is_update else "Copying Desktop Pet files...")
            os.makedirs(install_dir, exist_ok=True)
            for filename in (EXE_NAME, "cat_icon.ico", UNINSTALL_BAT):
                source = os.path.join(source_dir, filename)
                if not os.path.isfile(source):
                    raise FileNotFoundError(f"Installer payload is missing {filename}")
                shutil.copy2(source, os.path.join(install_dir, filename))

            self._set_progress(75, "Updating Desktop & Start Menu shortcuts...")
            icon_path = os.path.join(install_dir, "cat_icon.ico")
            cleanup_legacy_shortcuts()
            create_shortcuts(install_dir, icon_path)

            self._set_progress(90, "Configuring Windows startup...")
            configure_startup(exe_path, startup_on)

            if launch_now:
                self._set_progress(96, "Launching Desktop Pet...")
                subprocess.Popen([exe_path], cwd=install_dir)

            verb = "Updated" if self.is_update else "Installed"
            tail = " Startup enabled." if startup_on else ""
            if not launch_now:
                tail += " Ready to launch from Desktop."
            self._set_progress(100, f"{verb}!{tail}", color=SUCCESS)
            self.root.after(0, self._on_success)
        except (OSError, subprocess.CalledProcessError) as exc:
            self.root.after(0, lambda e=exc: self._on_error(e))

    def _on_success(self):
        self.busy = False
        self.done = True
        self.btn_install.configure(state="normal", text="Finish", bg=SUCCESS, activebackground="#258458")
        self.btn_cancel.configure(state="normal", text="Close")

    def _on_error(self, exc):
        self.busy = False
        self.btn_install.configure(state="normal", text="Retry", bg=ACCENT)
        self.btn_cancel.configure(state="normal")
        self._set_progress(0, "Operation failed.", color="#C0392B")
        messagebox.showerror(
            "Installation failed",
            f"{APP_NAME} could not be installed.\n\n{exc}",
            parent=self.root,
        )


def main():
    root = tk.Tk()
    InstallerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
