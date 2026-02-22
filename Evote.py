import sys
import serial
import serial.tools.list_ports
import customtkinter as ctk
from tkinter import messagebox, simpledialog
import threading
import time
import json
import os
from datetime import datetime

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

VOTE_RESULT_PASSWORD = "VOTER#32"

# ── DB path works both as .py script and as packed .exe ──
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DB_FILE = os.path.join(BASE_DIR, "voters.json")

# ─────────────── Palette ───────────────
C_BG      = "#0D1117"
C_SURFACE = "#161B22"
C_CARD    = "#1C2230"
C_BORDER  = "#2D3748"
C_ACCENT  = "#3B82F6"
C_GREEN   = "#10B981"
C_WARN    = "#F59E0B"
C_DANGER  = "#EF4444"
C_TEXT    = "#E2E8F0"
C_MUTED   = "#64748B"

PARTY_COLORS = {
    "LDF": "#EF4444",
    "UDF": "#3B82F6",
    "BJP": "#10B981",
}


# ══════════════════════════════════════════
#  DB HELPERS
# ══════════════════════════════════════════
def db_load():
    if not os.path.exists(DB_FILE):
        return {}
    try:
        with open(DB_FILE, "r") as f:
            return json.load(f)
    except Exception:
        return {}


def db_save(data):
    with open(DB_FILE, "w") as f:
        json.dump(data, f, indent=4)


# ══════════════════════════════════════════
#  WIDGETS
# ══════════════════════════════════════════
def card(parent, **kw):
    d = dict(fg_color=C_CARD, corner_radius=12, border_width=1, border_color=C_BORDER)
    d.update(kw)
    return ctk.CTkFrame(parent, **d)


def lbl(parent, text, size=12, color=C_TEXT, bold=False, **kw):
    w = "bold" if bold else "normal"
    return ctk.CTkLabel(parent, text=text, font=("Consolas", size, w),
                        text_color=color, **kw)


class StatCard(ctk.CTkFrame):
    def __init__(self, parent, title, value, color):
        super().__init__(parent, fg_color=C_CARD, corner_radius=12,
                         border_width=2, border_color=color)
        self._color = color
        lbl(self, title, size=10, color=C_MUTED).pack(pady=(12, 0))
        self._v = lbl(self, str(value), size=28, color=color, bold=True)
        self._v.pack(pady=(2, 0))
        self._pct = lbl(self, "—", size=10, color=color)
        self._pct.pack(pady=(0, 4))
        self._bar = ctk.CTkProgressBar(self, height=6, corner_radius=3,
                                        fg_color=C_BORDER, progress_color=color)
        self._bar.set(0)
        self._bar.pack(fill="x", padx=14, pady=(0, 12))

    def set(self, v, total=None):
        self._v.configure(text=str(v))
        if total and total > 0:
            pct = (v / total) * 100
            self._pct.configure(text=f"{pct:.1f}%")
            self._bar.set(pct / 100)
        else:
            self._pct.configure(text="—")
            self._bar.set(0)


# ══════════════════════════════════════════
#  MAIN APP
# ══════════════════════════════════════════
class EVoteApp(ctk.CTk):

    def __init__(self):
        super().__init__()
        self.title("BiometriEvoter │ Admin Panel")
        self.geometry("1180x740")
        self.resizable(False, False)
        self.configure(fg_color=C_BG)

        self.sp      = None
        self.running = True
        self._busy   = False
        self._enroll_active = False   # True while enroll is in progress

        self._pending_id   = None
        self._pending_data = None

        # result window refs
        self._result_win           = None
        self._result_spinner_frame = None
        self._result_content_frame = None
        self._spinner_lbl          = None
        self._spinner_running      = False

        self._build_ui()
        self._refresh_dashboard()
        threading.Thread(target=self._auto_connect, daemon=True).start()

    # ══════════════ UI ══════════════
    def _build_ui(self):
        # top bar
        bar = ctk.CTkFrame(self, fg_color=C_SURFACE, corner_radius=0, height=56)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        lbl(bar, "⬡  BIOMETRIEVOTER ADMIN PANEL", size=15, bold=True).pack(side="left", padx=24)
        self.connect_btn = ctk.CTkButton(
            bar, text="Connect", width=110,
            font=("Consolas", 12, "bold"),
            fg_color=C_ACCENT, hover_color="#2563EB",
            command=self._manual_connect)
        self.connect_btn.pack(side="right", padx=8, pady=10)
        self.status_lbl = ctk.CTkLabel(
            bar, text="●  Disconnected",
            font=("Consolas", 12), text_color=C_DANGER)
        self.status_lbl.pack(side="right", padx=8)

        # body
        body = ctk.CTkFrame(self, fg_color=C_BG)
        body.pack(fill="both", expand=True, padx=20, pady=16)

        # left sidebar
        side = ctk.CTkFrame(body, fg_color=C_BG, width=300)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._build_enroll_card(side)
        self._build_actions_card(side)

        # right
        right = ctk.CTkFrame(body, fg_color=C_BG)
        right.pack(side="right", fill="both", expand=True, padx=(16, 0))
        self._build_dash(right)
        self._build_log(right)

    def _build_enroll_card(self, parent):
        c = card(parent)
        c.pack(fill="x", pady=(0, 12))
        lbl(c, "ENROLL VOTER", size=12, color=C_ACCENT, bold=True).pack(
            anchor="w", padx=16, pady=(14, 10))

        self.f_id      = self._entry(c, "Fingerprint ID  (1–127)")
        self.f_name    = self._entry(c, "Full Name")
        self.f_voterid = self._entry(c, "Voter ID")

        self.enroll_btn = ctk.CTkButton(
            c, text="▶  Start Enroll", height=38,
            font=("Consolas", 12, "bold"),
            fg_color=C_ACCENT, hover_color="#2563EB",
            state="disabled", command=self._start_enroll)
        self.enroll_btn.pack(fill="x", padx=16, pady=(6, 6))

        # Cancel enroll button — hidden by default
        self.cancel_btn = ctk.CTkButton(
            c, text="✖  Cancel Enroll", height=38,
            font=("Consolas", 12, "bold"),
            fg_color="#1E0F0F", hover_color="#3D1515",
            text_color=C_DANGER, border_width=1, border_color=C_DANGER,
            command=self._cancel_enroll)
        # Not packed yet — shown only during enroll

        self._cancel_visible = False

        lbl(c, "", size=2).pack()  # spacer

    def _entry(self, parent, placeholder):
        e = ctk.CTkEntry(parent, placeholder_text=placeholder, height=36,
                         font=("Consolas", 12), fg_color="#0F1620",
                         border_color=C_BORDER, text_color=C_TEXT)
        e.pack(fill="x", padx=16, pady=4)
        return e

    def _build_actions_card(self, parent):
        c = card(parent)
        c.pack(fill="x")
        lbl(c, "ACTIONS", size=12, color=C_ACCENT, bold=True).pack(
            anchor="w", padx=16, pady=(14, 10))

        base = dict(height=36, font=("Consolas", 12, "bold"),
                    fg_color=C_SURFACE, hover_color=C_BORDER,
                    text_color=C_TEXT, border_width=1, border_color=C_BORDER)

        ctk.CTkButton(c, text="📋  View Voters", **base,
                      command=self._view_voters).pack(fill="x", padx=16, pady=4)

        ctk.CTkButton(c, text="🗳  Vote Results",
                      **{**base, "fg_color": "#1A1A2E",
                         "text_color": C_WARN, "border_color": C_WARN},
                      command=self._show_results).pack(fill="x", padx=16, pady=4)

        ctk.CTkButton(c, text="⚠  Delete All Data",
                      **{**base, "fg_color": "#1E0F0F",
                         "text_color": C_DANGER, "border_color": C_DANGER},
                      command=self._delete_all).pack(fill="x", padx=16, pady=4)

        ctk.CTkButton(c, text="🗑  Clear Log", **base,
                      command=lambda: self.log_box.delete("1.0", "end")
                      ).pack(fill="x", padx=16, pady=(4, 16))

    def _build_dash(self, parent):
        f = ctk.CTkFrame(parent, fg_color=C_BG)
        f.pack(fill="x", pady=(0, 12))
        lbl(f, "DASHBOARD", size=11, color=C_MUTED).pack(anchor="w", pady=(0, 8))
        row = ctk.CTkFrame(f, fg_color=C_BG)
        row.pack(fill="x")
        self.s_total  = StatCard(row, "TOTAL VOTERS", 0, C_ACCENT)
        self.s_voted  = StatCard(row, "VOTED",        0, C_GREEN)
        self.s_novote = StatCard(row, "NOT VOTED",    0, C_WARN)
        for s in (self.s_total, self.s_voted, self.s_novote):
            s.pack(side="left", fill="x", expand=True, padx=(0, 10))

    def _build_log(self, parent):
        c = card(parent)
        c.pack(fill="both", expand=True)
        lbl(c, "SYSTEM LOG", size=11, color=C_MUTED).pack(anchor="w", padx=16, pady=(12, 6))
        self.log_box = ctk.CTkTextbox(
            c, font=("Consolas", 12), fg_color="#0A0E14",
            text_color="#A8D8A8", corner_radius=8,
            border_width=1, border_color=C_BORDER, wrap="word")
        self.log_box.pack(fill="both", expand=True, padx=16, pady=(0, 16))

    # ══════════════ SERIAL ══════════════
    def _auto_connect(self):
        for port in serial.tools.list_ports.comports():
            try:
                s = serial.Serial(port.device, 9600, timeout=1)
                time.sleep(2)
                self.sp = s
                self.after(0, lambda p=port.device: self._on_connect(p))
                threading.Thread(target=self._reader, daemon=True).start()
                return
            except Exception:
                pass
        self.after(0, lambda: self.log("⚠  No device found. Check cable and press Connect.\n"))

    def _manual_connect(self):
        if self.sp:
            self.log("Already connected.\n")
            return
        threading.Thread(target=self._auto_connect, daemon=True).start()

    def _on_connect(self, port):
        self.status_lbl.configure(text=f"●  {port}", text_color=C_GREEN)
        self.enroll_btn.configure(state="normal")
        self.log(f"✔  Connected on {port}\n")
        self._refresh_dashboard()

    def _on_disconnect(self):
        self.sp = None
        self.status_lbl.configure(text="●  Disconnected", text_color=C_DANGER)
        self.enroll_btn.configure(state="disabled")
        self.log("✖  Device disconnected.\n")

    def _reader(self):
        while self.running and self.sp:
            try:
                if self._busy:
                    time.sleep(0.05)
                    continue
                if self.sp.in_waiting:
                    line = self.sp.readline().decode(errors="ignore").strip()
                    if line:
                        self._dispatch(line)
                else:
                    time.sleep(0.02)
            except Exception:
                self.after(0, self._on_disconnect)
                break

    def _dispatch(self, line):
        if line.startswith("VOTE:"):
            self._on_vote(line)
        elif line.startswith("ALREADY:"):
            self._on_already(line)
        elif line == "NOT_VERIFIED":
            self.after(0, lambda: self.log("⚠  Fingerprint not recognized.\n"))

    def _on_vote(self, line):
        try:
            _, party, fid = line.split(":")
            fid = str(int(fid))
            data = db_load()
            name = data.get(fid, {}).get("name", f"Unknown (ID {fid})")
            if fid in data:
                data[fid]["voted"] = True
                db_save(data)
            ts = datetime.now().strftime("%H:%M:%S")
            self.after(0, lambda: (
                self.log(f"[{ts}] ✔  {name} voted successfully.\n"),
                self._refresh_dashboard()
            ))
        except Exception:
            pass

    def _on_already(self, line):
        try:
            fid = str(int(line.split(":")[1]))
            data = db_load()
            name = data.get(fid, {}).get("name", f"Unknown (ID {fid})")
            ts = datetime.now().strftime("%H:%M:%S")
            self.after(0, lambda: self.log(f"[{ts}] ✖  {name} has already voted!\n"))
        except Exception:
            pass

    # ══════════════ CANCEL ENROLL ══════════════
    def _show_cancel_btn(self):
        """Show the Cancel button, hide the Start Enroll button."""
        self.enroll_btn.pack_forget()
        self.cancel_btn.pack(fill="x", padx=16, pady=(6, 6))
        self._cancel_visible = True

    def _hide_cancel_btn(self):
        """Restore Start Enroll button, hide Cancel."""
        self.cancel_btn.pack_forget()
        self.enroll_btn.pack(fill="x", padx=16, pady=(6, 6))
        self._cancel_visible = False

    def _cancel_enroll(self):
        """Send X to Arduino to abort ongoing enrollment."""
        if not self._enroll_active:
            return
        self.log("  ✖  Cancelling enroll...\n")
        if self.sp:
            try:
                self.sp.write(b'X\n')
                self.sp.flush()
            except Exception:
                pass
        self._enroll_active = False

    # ══════════════ ENROLL ══════════════
    def _start_enroll(self):
        if self._busy:
            self.log("⚠  Another operation is in progress.\n")
            return

        id_val = self.f_id.get().strip()
        name   = self.f_name.get().strip()
        vid    = self.f_voterid.get().strip()

        self.log("\n── ENROLLMENT ─────────────────────────\n")

        if not id_val.isdigit():
            self.log("❌  ID must be a number.\n"); return
        id_int = int(id_val)
        if not (1 <= id_int <= 127):
            self.log("❌  ID must be 1–127.\n"); return
        if not name:
            self.log("❌  Name is required.\n"); return
        if not vid:
            self.log("❌  Voter ID is required.\n"); return

        data = db_load()
        if str(id_int) in data:
            self.log(f"❌  Fingerprint ID {id_int} already registered in database.\n"); return
        for v in data.values():
            if v["voterid"] == vid:
                self.log("❌  Voter ID already exists in database.\n"); return

        if not self.sp:
            self.log("❌  Device not connected.\n"); return

        self.log(f"  ID      : {id_int}\n")
        self.log(f"  Name    : {name}\n")
        self.log(f"  Voter ID: {vid}\n")
        self.log("  💡 Press  ✖ Cancel Enroll  button at any time to abort.\n")

        self._pending_id   = str(id_int)
        self._pending_data = {"name": name, "voterid": vid, "voted": False}
        self._enroll_active = True

        self.after(0, self._show_cancel_btn)

        threading.Thread(target=self._enroll_thread, args=(id_int,), daemon=True).start()

    def _enroll_thread(self, id_int):
        self._busy = True
        try:
            # Step 1 — check sensor slot
            self.after(0, lambda: self.log("  Checking sensor slot...\n"))
            self.sp.reset_input_buffer()
            self.sp.write(f"C:{id_int}\n".encode())
            self.sp.flush()

            result = self._read_line(timeout=5)
            if result is None:
                self.after(0, lambda: self.log("⚠  Sensor did not respond. Try again.\n"))
                return
            if result == "EXISTS":
                self.after(0, lambda: self.log(
                    f"❌  ID {id_int} already has a fingerprint on the sensor.\n"
                    "    Choose a different ID.\n"
                    "─────────────────────────────────────────\n\n"))
                return

            self.after(0, lambda: self.log("  ✔  Slot is free.\n"))

            # Step 2 — send enroll command
            self.after(0, lambda: self.log("  Sending enroll command...\n"))
            self.sp.write(b'E\n')
            self.sp.flush()
            time.sleep(0.3)
            self.sp.write(f"{id_int}\n".encode())
            self.sp.flush()

            # Step 3 — stream progress
            self.after(0, lambda: self.log("  ➤ Follow sensor prompts below:\n"))
            deadline = time.time() + 45
            while time.time() < deadline:

                # Check if user clicked Cancel from GUI
                if not self._enroll_active:
                    self.after(0, lambda: (
                        self.log("  ✖  Enroll cancelled by user.\n"),
                        self.log("─────────────────────────────────────────\n\n")
                    ))
                    return

                line = self._read_line(timeout=2)
                if line is None:
                    continue

                # Relay "Enroll Cancelled" from Arduino
                if "Enroll Cancelled" in line:
                    self._enroll_active = False
                    self.after(0, lambda: (
                        self.log("  ✖  Arduino confirmed: Enroll Cancelled.\n"),
                        self.log("─────────────────────────────────────────\n\n")
                    ))
                    return

                friendly = self._friendly(line)
                if friendly:
                    self.after(0, lambda m=friendly: self.log(f"  {m}\n"))

                if "Stored Successfully" in line:
                    data = db_load()
                    data[self._pending_id] = self._pending_data
                    db_save(data)
                    self._pending_id   = None
                    self._pending_data = None
                    self._enroll_active = False
                    self.after(0, lambda: (
                        self.log("✔  Fingerprint stored on sensor.\n"),
                        self.log("✔  Voter saved to database.\n"),
                        self.log("─────────────────────────────────────────\n\n"),
                        self._refresh_dashboard(),
                        self._clear_fields()
                    ))
                    return

                if any(k in line for k in (
                        "did not match", "Store Failed", "Invalid ID",
                        "Duplicate fingerprint", "already exists at")):
                    if "already exists at" in line or "Duplicate" in line:
                        reason = "This fingerprint is already registered under a different ID."
                    elif "match" in line:
                        reason = "Fingerprints did not match."
                    elif "Store" in line:
                        reason = "Failed to store on sensor."
                    else:
                        reason = "Invalid ID."
                    self._pending_id   = None
                    self._pending_data = None
                    self._enroll_active = False
                    self.after(0, lambda r=reason: (
                        self.log(f"❌  Enrollment failed: {r}\n"),
                        self.log("─────────────────────────────────────────\n\n")
                    ))
                    return

            self._enroll_active = False
            self.after(0, lambda: self.log("⚠  Enrollment timed out.\n"))

        except Exception as e:
            self._enroll_active = False
            self.after(0, lambda: self.log(f"⚠  Error: {e}\n"))
        finally:
            self._busy         = False
            self._pending_id   = None
            self._pending_data = None
            self._enroll_active = False
            self.after(0, self._hide_cancel_btn)

    def _read_line(self, timeout=3):
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if self.sp and self.sp.in_waiting:
                    ch = self.sp.read(1)
                    if ch == b'\n':
                        line = buf.decode(errors="ignore").strip()
                        buf = b""
                        if line:
                            return line
                    elif ch != b'\r':
                        buf += ch
                else:
                    time.sleep(0.02)
            except Exception:
                return None
        return None

    FRIENDLY = {
        "Place finger":          "👆  Place your finger on the sensor...",
        "Remove finger":         "✋  Remove your finger.",
        "Place same finger":     "👆  Place the same finger again...",
        "Enrolling ID":          None,
        "Enter ID":              None,
        "Enroll Done":           None,
        "Stored Successfully":   None,
        "Store Failed":          None,
        "did not match":         None,
        "Invalid ID":            None,
        "Duplicate fingerprint": "❌  This finger is already registered.",
        "already exists at":     None,
        "Image conversion":      "⚠  Could not read finger clearly. Try again.",
        "Enroll Cancelled":      None,
        "X to cancel":           None,
    }

    def _friendly(self, raw):
        for key, msg in self.FRIENDLY.items():
            if key in raw:
                return msg
        clean = raw.strip()
        if len(clean) < 3:
            return None
        printable = sum(1 for c in clean if c.isprintable())
        if printable / max(len(clean), 1) < 0.8:
            return None
        return clean

    def _clear_fields(self):
        self.f_id.delete(0, "end")
        self.f_name.delete(0, "end")
        self.f_voterid.delete(0, "end")

    # ══════════════ VIEW VOTERS ══════════════
    def _view_voters(self):
        data = db_load()

        win = ctk.CTkToplevel(self)
        win.title("Voter Database")
        win.geometry("700x520")
        win.configure(fg_color=C_BG)
        win.grab_set()
        win.lift()
        win.focus_force()

        lbl(win, "VOTER DATABASE", size=14, color=C_ACCENT, bold=True).pack(pady=16)
        lbl(win, f"Total registered: {len(data)}", size=11, color=C_MUTED).pack()

        box = ctk.CTkTextbox(win, font=("Consolas", 12), fg_color=C_SURFACE,
                             text_color=C_TEXT, corner_radius=8)
        box.pack(fill="both", expand=True, padx=20, pady=12)

        if not data:
            box.insert("end", "\n  No voters registered yet.\n")
        else:
            box.insert("end", f"\n  {'ID':<6}  {'NAME':<24}  {'VOTER ID':<16}  STATUS\n")
            box.insert("end", f"  {'─'*60}\n")
            for fid, info in sorted(data.items(), key=lambda x: int(x[0])):
                status = "✔  Voted" if info.get("voted") else "○  Not voted"
                box.insert("end",
                    f"  {fid:<6}  {info.get('name', '?'):<24}  "
                    f"{info.get('voterid', '?'):<16}  {status}\n")

        box.configure(state="disabled")
        ctk.CTkButton(win, text="Close", fg_color=C_SURFACE,
                      border_width=1, border_color=C_BORDER,
                      font=("Consolas", 12), command=win.destroy
                      ).pack(pady=(0, 16))

    # ══════════════ VOTE RESULTS ══════════════
    def _show_results(self):
        pwd = simpledialog.askstring("Authentication",
                                     "Enter password:", show="*", parent=self)
        if pwd != VOTE_RESULT_PASSWORD:
            messagebox.showerror("Access Denied", "Incorrect password.")
            return

        win = ctk.CTkToplevel(self)
        win.title("Vote Results")
        win.geometry("580x660")
        win.configure(fg_color=C_BG)
        win.grab_set()
        win.lift()
        win.focus_force()

        lbl(win, "🗳  VOTE RESULTS", size=16, color=C_WARN, bold=True).pack(pady=(20, 2))
        lbl(win, datetime.now().strftime("%Y-%m-%d  %H:%M:%S"), size=10, color=C_MUTED).pack()

        self._result_spinner_frame = ctk.CTkFrame(win, fg_color=C_BG)
        self._result_spinner_frame.pack(fill="both", expand=True)
        self._spinner_lbl = lbl(self._result_spinner_frame,
                                 "⟳  Fetching results from device...",
                                 size=13, color=C_MUTED)
        self._spinner_lbl.pack(expand=True)
        self._spinner_running = True
        threading.Thread(target=self._animate_spinner, daemon=True).start()

        self._result_content_frame = ctk.CTkFrame(win, fg_color=C_BG)
        self._result_win = win

        if self.sp:
            try:
                self.sp.reset_input_buffer()
            except Exception:
                pass
            self._busy = True
            self.sp.write(b'R\n')
            self.sp.flush()
            threading.Thread(target=self._fetch_and_render_results, daemon=True).start()
        else:
            self._spinner_running = False
            self._spinner_lbl.configure(
                text="⚠  Device not connected — cannot fetch live counts.",
                text_color=C_DANGER)

    def _animate_spinner(self):
        frames = ["⟳", "↻", "⟳", "↺"]
        i = 0
        while self._spinner_running:
            sym = frames[i % len(frames)]
            try:
                self.after(0, lambda s=sym: self._spinner_lbl.configure(
                    text=f"{s}  Fetching results from device..."))
            except Exception:
                break
            time.sleep(0.25)
            i += 1

    def _fetch_and_render_results(self):
        counts = {}
        try:
            deadline = time.time() + 8
            while time.time() < deadline:
                line = self._read_line(timeout=2)
                if line is None:
                    continue
                if line.startswith("RESULT:"):
                    try:
                        _, party, cnt = line.split(":")
                        counts[party] = int(cnt)
                    except Exception:
                        pass
                if line == "RESULT_END":
                    break
        finally:
            self._busy = False

        self._spinner_running = False
        self.after(0, lambda: self._render_results(counts))

    def _render_results(self, counts):
        try:
            self._result_spinner_frame.pack_forget()
        except Exception:
            pass

        win   = self._result_win
        frame = self._result_content_frame
        frame.pack(fill="both", expand=True, padx=24, pady=(8, 0))

        total_votes = sum(counts.values()) if counts else 0

        bar_frame = ctk.CTkFrame(frame, fg_color=C_BG)
        bar_frame.pack(fill="x", pady=(0, 8))

        sorted_parties = sorted(PARTY_COLORS.keys(),
                                key=lambda p: counts.get(p, 0), reverse=True)
        max_votes = max((counts.get(p, 0) for p in sorted_parties), default=1)

        for party in sorted_parties:
            votes = counts.get(party, 0)
            color = PARTY_COLORS[party]
            pct   = (votes / total_votes * 100) if total_votes > 0 else 0
            bar_w = max(votes / max(max_votes, 1), 0.02) if max_votes > 0 else 0.02

            row = ctk.CTkFrame(bar_frame, fg_color=C_CARD, corner_radius=10,
                               border_width=1, border_color=color)
            row.pack(fill="x", pady=5)

            top = ctk.CTkFrame(row, fg_color="transparent")
            top.pack(fill="x", padx=14, pady=(10, 4))
            lbl(top, party, size=14, color=color, bold=True).pack(side="left")
            lbl(top, f"{votes} votes  ({pct:.1f}%)", size=12, color=C_TEXT).pack(side="right")

            bar_bg = ctk.CTkFrame(row, fg_color=C_BORDER, height=18, corner_radius=6)
            bar_bg.pack(fill="x", padx=14, pady=(0, 10))
            bar_bg.pack_propagate(False)
            bar_fill = ctk.CTkFrame(bar_bg, fg_color=color, height=18,
                                    corner_radius=6, width=int(480 * bar_w))
            bar_fill.pack(side="left", fill="y")

        lbl(frame, f"Total votes cast: {total_votes}", size=11, color=C_MUTED).pack(pady=(2, 6))

        if total_votes > 0 and counts:
            winner  = max(counts, key=lambda p: counts.get(p, 0))
            w_votes = counts[winner]
            others  = sorted([v for p, v in counts.items() if p != winner], reverse=True)
            margin  = w_votes - (others[0] if others else 0)
            w_color = PARTY_COLORS.get(winner, C_ACCENT)

            banner = ctk.CTkFrame(frame, fg_color=w_color, corner_radius=12)
            banner.pack(fill="x", pady=(2, 0))
            lbl(banner, f"🏆  {winner} WINS", size=16, color="#FFFFFF", bold=True).pack(pady=(12, 2))
            lbl(banner, f"by {margin} vote{'s' if margin != 1 else ''} over the runner-up",
                size=11, color="#FFFFFF").pack(pady=(0, 12))
        elif total_votes == 0:
            lbl(frame, "No votes recorded yet.", size=12, color=C_MUTED).pack(pady=8)

        ctk.CTkButton(frame, text="Close", fg_color=C_SURFACE,
                      border_width=1, border_color=C_BORDER,
                      font=("Consolas", 12), command=win.destroy
                      ).pack(pady=10)

    # ══════════════ DELETE ALL ══════════════
    def _delete_all(self):
        if not messagebox.askyesno(
            "Delete All Data",
            "This will:\n• Erase ALL fingerprints from the sensor\n"
            "• Clear the entire voter database\n\nThis CANNOT be undone. Continue?",
            icon="warning"
        ):
            return

        self.log("\n── DELETE ALL ──────────────────────────\n")
        if self.sp:
            self.sp.write(b'D\n')
            self.sp.flush()
            self.log("  ✔  Delete command sent to sensor.\n")
            time.sleep(1)
        else:
            self.log("  ⚠  Device not connected — only local DB cleared.\n")

        db_save({})
        self.log("  ✔  Voter database cleared.\n")
        self.log("─────────────────────────────────────────\n\n")
        self._refresh_dashboard()

    # ══════════════ DASHBOARD ══════════════
    def _refresh_dashboard(self):
        data   = db_load()
        total  = len(data)
        voted  = sum(1 for v in data.values() if v.get("voted"))
        novote = total - voted
        self.s_total.set(total, total)
        self.s_voted.set(voted, total)
        self.s_novote.set(novote, total)

    # ══════════════ LOG ══════════════
    def log(self, msg):
        self.log_box.insert("end", msg)
        self.log_box.see("end")

    # ══════════════ CLOSE ══════════════
    def on_close(self):
        self.running = False
        if self.sp:
            self.sp.close()
        self.destroy()


if __name__ == "__main__":
    app = EVoteApp()
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    app.mainloop()