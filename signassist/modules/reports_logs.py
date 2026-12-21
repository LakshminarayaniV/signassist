import customtkinter as ctk


class ReportsLogsFrame(ctk.CTkFrame):
    """
    Reports & Logs module displaying detailed application runtime logs,
    gesture trigger history, user actions, and error tracebacks.
    """
    def __init__(self, master, db_manager, user):
        super().__init__(master)
        self.db_manager = db_manager
        self.user = user

        self.setup_ui()
        self.load_logs()

    def setup_ui(self):
        # Header & Toolbar
        self.toolbar = ctk.CTkFrame(self, corner_radius=10)
        self.toolbar.pack(fill="x", padx=15, pady=15)

        ctk.CTkLabel(self.toolbar, text="Application & Security Logs", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left", padx=15)

        self.btn_refresh = ctk.CTkButton(self.toolbar, text="Refresh Logs", command=self.load_logs, width=100)
        self.btn_refresh.pack(side="right", padx=15, pady=10)

        # Log Scrollable List
        self.scroll_logs = ctk.CTkScrollableFrame(self, label_text="Recent Event Audit Trail")
        self.scroll_logs.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    def load_logs(self):
        for widget in self.scroll_logs.winfo_children():
            widget.destroy()

        logs = self.db_manager.get_logs(self.user['id'], limit=100)
        if not logs:
            ctk.CTkLabel(self.scroll_logs, text="No events logged yet.").pack(pady=20)
            return

        for log in logs:
            row = ctk.CTkFrame(self.scroll_logs, corner_radius=6)
            row.pack(fill="x", padx=10, pady=4)

            color = "white"
            if log['log_level'] == "ERROR":
                color = "red"
            elif log['log_level'] == "WARNING":
                color = "orange"
            elif log['log_level'] == "INFO":
                color = "#2fa572"

            lbl_time = ctk.CTkLabel(row, text=log['timestamp'], font=ctk.CTkFont(size=11), text_color="gray")
            lbl_time.pack(side="left", padx=10, pady=5)

            lbl_level = ctk.CTkLabel(row, text=f"[{log['log_level']}]", font=ctk.CTkFont(size=12, weight="bold"), text_color=color)
            lbl_level.pack(side="left", padx=5, pady=5)

            lbl_msg = ctk.CTkLabel(row, text=log['message'], font=ctk.CTkFont(size=12))
            lbl_msg.pack(side="left", padx=10, pady=5)
