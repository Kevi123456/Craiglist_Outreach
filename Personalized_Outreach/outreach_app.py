import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import json
import os
import threading
import pandas as pd

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "config.json")

TONE_PROMPTS = {
    "Professional": (
        "You are a professional career coach helping craft polished, formal outreach messages. "
        "Write with confidence and precision. Avoid casual language."
    ),
    "Casual": (
        "You are helping write a friendly, conversational outreach message. "
        "Keep it warm and approachable, like you're writing to someone you met at a networking event."
    ),
    "Concise": (
        "You are helping write an extremely brief, direct outreach message. "
        "Every word must earn its place. No filler, no pleasantries beyond one sentence."
    ),
    "Story-led": (
        "You are helping write an outreach message that opens with a short, compelling personal story or moment "
        "that connects the sender's background to the role. Make it memorable."
    ),
}


def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"background": "", "tone": "Professional", "api_key": ""}


def save_config(background: str, tone: str, api_key: str):
    with open(CONFIG_FILE, "w") as f:
        json.dump({"background": background, "tone": tone, "api_key": api_key}, f, indent=2)


class OutreachApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Craigslist Job Outreach Drafter")
        self.geometry("1100x720")
        self.minsize(900, 600)

        self.jobs: list[dict] = []
        self.selected_job: dict | None = None
        self._config = load_config()

        self._build_ui()
        self._restore_config()

    # ------------------------------------------------------------------ UI build

    def _build_ui(self):
        self.columnconfigure(0, weight=0)
        self.columnconfigure(1, weight=1)
        self.rowconfigure(1, weight=1)

        # ── Top bar ──────────────────────────────────────────────────────────
        top = tk.Frame(self, pady=4, padx=8)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")

        # Row 1: file browser
        file_row = tk.Frame(top)
        file_row.pack(fill="x")
        self._file_var = tk.StringVar()
        tk.Label(file_row, text="Excel file:").pack(side="left")
        tk.Entry(file_row, textvariable=self._file_var, width=55).pack(side="left", padx=(4, 0))
        tk.Button(file_row, text="Browse", command=self._browse).pack(side="left", padx=4)
        tk.Button(file_row, text="Load Jobs", command=self._load_jobs).pack(side="left")

        # Row 2: API key
        key_row = tk.Frame(top)
        key_row.pack(fill="x", pady=(4, 0))
        tk.Label(key_row, text="API key:  ").pack(side="left")
        self._key_var = tk.StringVar()
        self._key_entry = tk.Entry(key_row, textvariable=self._key_var, width=55, show="*")
        self._key_entry.pack(side="left", padx=(4, 0))
        self._key_entry.bind("<FocusOut>", lambda _e: self._auto_save_config())
        self._show_key = False
        tk.Button(key_row, text="Show", width=5, command=self._toggle_key_visibility).pack(
            side="left", padx=4
        )
        tk.Label(key_row, text="(saved to config.json)", fg="gray", font=("", 8)).pack(
            side="left"
        )

        # ── Left panel – job list ─────────────────────────────────────────────
        left = tk.Frame(self, width=280, bd=1, relief="sunken")
        left.grid(row=1, column=0, sticky="nsew", padx=(8, 0), pady=6)
        left.pack_propagate(False)

        tk.Label(left, text="Job Listings", font=("", 11, "bold"), pady=4).pack()

        self._listbox_var = tk.StringVar()
        scrollbar = tk.Scrollbar(left, orient="vertical")
        self._listbox = tk.Listbox(
            left,
            yscrollcommand=scrollbar.set,
            selectmode="single",
            activestyle="dotbox",
            font=("", 9),
        )
        scrollbar.config(command=self._listbox.yview)
        scrollbar.pack(side="right", fill="y")
        self._listbox.pack(fill="both", expand=True)
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        # ── Right panel – detail + draft ──────────────────────────────────────
        right = tk.Frame(self)
        right.grid(row=1, column=1, sticky="nsew", padx=8, pady=6)
        right.columnconfigure(0, weight=1)

        # Job info
        info_frame = tk.LabelFrame(right, text="Job Details", padx=6, pady=6)
        info_frame.grid(row=0, column=0, sticky="ew")
        info_frame.columnconfigure(1, weight=1)

        labels = ["Title", "Company", "Location", "Type", "Salary", "Remote"]
        self._info_vars = {}
        for i, lbl in enumerate(labels):
            tk.Label(info_frame, text=lbl + ":", anchor="w", width=9).grid(
                row=i // 2, column=(i % 2) * 2, sticky="w", padx=(0, 2)
            )
            var = tk.StringVar()
            tk.Label(info_frame, textvariable=var, anchor="w", wraplength=260).grid(
                row=i // 2, column=(i % 2) * 2 + 1, sticky="w"
            )
            self._info_vars[lbl] = var

        # Short description
        tk.Label(right, text="Short Description:", anchor="w").grid(
            row=1, column=0, sticky="w", pady=(8, 0)
        )
        self._desc_box = tk.Text(right, height=4, wrap="word", state="disabled", bg="#f5f5f5")
        self._desc_box.grid(row=2, column=0, sticky="ew")

        # Tone selector
        tone_frame = tk.Frame(right)
        tone_frame.grid(row=3, column=0, sticky="w", pady=(8, 0))
        tk.Label(tone_frame, text="Tone:").pack(side="left", padx=(0, 8))
        self._tone_var = tk.StringVar(value="Professional")
        for tone in TONE_PROMPTS:
            tk.Radiobutton(
                tone_frame, text=tone, variable=self._tone_var, value=tone,
                command=self._auto_save_config
            ).pack(side="left", padx=4)

        # Background blurb
        tk.Label(right, text="Your background:", anchor="w").grid(
            row=4, column=0, sticky="w", pady=(8, 0)
        )
        self._bg_box = tk.Text(right, height=5, wrap="word")
        self._bg_box.grid(row=5, column=0, sticky="ew")
        self._bg_box.bind("<FocusOut>", lambda _e: self._auto_save_config())

        # Draft button + status
        action_row = tk.Frame(right)
        action_row.grid(row=6, column=0, sticky="w", pady=(8, 0))
        self._draft_btn = tk.Button(
            action_row, text="Draft Message", width=14, command=self._draft_message
        )
        self._draft_btn.pack(side="left")
        self._status_var = tk.StringVar()
        tk.Label(action_row, textvariable=self._status_var, fg="gray").pack(
            side="left", padx=8
        )

        # Output box
        tk.Label(right, text="Generated Message:", anchor="w").grid(
            row=7, column=0, sticky="w", pady=(8, 0)
        )
        self._out_box = tk.Text(right, height=9, wrap="word")
        self._out_box.grid(row=8, column=0, sticky="ew")

        # Copy button
        tk.Button(right, text="Copy to Clipboard", command=self._copy).grid(
            row=9, column=0, sticky="w", pady=(6, 0)
        )

    # ------------------------------------------------------------------ config

    def _restore_config(self):
        self._bg_box.insert("1.0", self._config.get("background", ""))
        tone = self._config.get("tone", "Professional")
        if tone in TONE_PROMPTS:
            self._tone_var.set(tone)
        # Prefer env var, fall back to saved key
        saved_key = self._config.get("api_key", "")
        env_key = os.environ.get("ANTHROPIC_API_KEY", "")
        self._key_var.set(env_key or saved_key)

    def _auto_save_config(self):
        save_config(
            self._bg_box.get("1.0", "end-1c"),
            self._tone_var.get(),
            self._key_var.get().strip(),
        )

    def _toggle_key_visibility(self):
        self._show_key = not self._show_key
        self._key_entry.config(show="" if self._show_key else "*")

    # ------------------------------------------------------------------ file IO

    def _browse(self):
        path = filedialog.askopenfilename(
            title="Select job listings Excel file",
            filetypes=[("Excel files", "*.xlsx *.xls"), ("All files", "*.*")],
        )
        if path:
            self._file_var.set(path)

    def _load_jobs(self):
        path = self._file_var.get().strip()
        if not path:
            messagebox.showwarning("No file", "Please browse to an Excel file first.")
            return
        try:
            df = pd.read_excel(path)
        except Exception as exc:
            messagebox.showerror("Load error", str(exc))
            return

        col_map = {
            "job title": "Job Title",
            "company": "Company",
            "location": "Location",
            "post date": "Post Date",
            "salary / comp": "Salary / Comp",
            "employment type": "Employment Type",
            "remote": "Remote",
            "short description": "Short Description",
            "apply / contact": "Apply / Contact",
            "post url": "Post URL",
        }
        df.columns = [c.strip() for c in df.columns]
        rename = {c: col_map[c.lower()] for c in df.columns if c.lower() in col_map}
        df.rename(columns=rename, inplace=True)

        self.jobs = df.to_dict("records")
        self._listbox.delete(0, "end")
        for job in self.jobs:
            title = str(job.get("Job Title", "Unknown"))
            company = str(job.get("Company", ""))
            self._listbox.insert("end", f"{title} — {company}")

        self._status_var.set(f"Loaded {len(self.jobs)} jobs.")

    # ------------------------------------------------------------------ selection

    def _on_select(self, _event=None):
        sel = self._listbox.curselection()
        if not sel:
            return
        self.selected_job = self.jobs[sel[0]]
        j = self.selected_job

        self._info_vars["Title"].set(str(j.get("Job Title", "")))
        self._info_vars["Company"].set(str(j.get("Company", "")))
        self._info_vars["Location"].set(str(j.get("Location", "")))
        self._info_vars["Type"].set(str(j.get("Employment Type", "")))
        self._info_vars["Salary"].set(str(j.get("Salary / Comp", "")))
        self._info_vars["Remote"].set(str(j.get("Remote", "")))

        self._desc_box.config(state="normal")
        self._desc_box.delete("1.0", "end")
        self._desc_box.insert("1.0", str(j.get("Short Description", "")))
        self._desc_box.config(state="disabled")

        self._out_box.delete("1.0", "end")

    # ------------------------------------------------------------------ API call

    def _draft_message(self):
        if not self.selected_job:
            messagebox.showwarning("No job selected", "Please select a job from the list first.")
            return

        api_key = self._key_var.get().strip() or os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            messagebox.showerror(
                "API key missing",
                "No Anthropic API key found.\n\n"
                "Paste your key into the 'API key' field at the top of the window.\n"
                "It will be saved automatically for future sessions.",
            )
            self._key_entry.focus_set()
            return

        background = self._bg_box.get("1.0", "end-1c").strip()
        tone = self._tone_var.get()
        job = self.selected_job

        self._auto_save_config()
        self._draft_btn.config(state="disabled")
        self._status_var.set("Drafting message…")
        self._out_box.delete("1.0", "end")

        def worker():
            try:
                import anthropic

                client = anthropic.Anthropic(api_key=api_key)
                user_prompt = (
                    f"Job Title: {job.get('Job Title', 'N/A')}\n"
                    f"Company: {job.get('Company', 'N/A')}\n"
                    f"Short Description: {job.get('Short Description', 'N/A')}\n\n"
                    f"My background: {background or '(not provided)'}\n\n"
                    "Write a personalized outreach message for this job. "
                    "Keep it under 150 words. Do not write a cover letter — "
                    "write a direct, human message I could send to the hiring manager."
                )
                response = client.messages.create(
                    model="claude-sonnet-4-6",
                    max_tokens=300,
                    system=TONE_PROMPTS[tone],
                    messages=[{"role": "user", "content": user_prompt}],
                )
                text = response.content[0].text
                self.after(0, lambda: self._show_result(text))
            except Exception as exc:
                self.after(0, lambda: self._show_error(str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _show_result(self, text: str):
        self._out_box.delete("1.0", "end")
        self._out_box.insert("1.0", text)
        self._draft_btn.config(state="normal")
        self._status_var.set("Done.")

    def _show_error(self, msg: str):
        self._draft_btn.config(state="normal")
        self._status_var.set("Error.")
        messagebox.showerror("API error", msg)

    # ------------------------------------------------------------------ clipboard

    def _copy(self):
        text = self._out_box.get("1.0", "end-1c").strip()
        if not text:
            messagebox.showinfo("Nothing to copy", "Draft the message first.")
            return
        self.clipboard_clear()
        self.clipboard_append(text)
        self._status_var.set("Copied to clipboard.")


if __name__ == "__main__":
    app = OutreachApp()
    app.mainloop()
