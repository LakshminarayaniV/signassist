import customtkinter as ctk
from tkinter import messagebox


class CloudSyncPanel(ctk.CTkFrame):
    """
    Minimal Cloud Synchronization control section embedded inside Settings.
    All network operations delegate to SyncCoordinator background threads.
    """

    def __init__(self, master, user, sync_coordinator):
        super().__init__(master, corner_radius=10)
        self.user = user
        self.sync_coordinator = sync_coordinator
        self._build_ui()
        self.refresh_status()

    def _build_ui(self):
        ctk.CTkLabel(
            self,
            text="Cloud Sync & Device Security",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(12, 4))

        self.lbl_status = ctk.CTkLabel(self, text="Status: LOCAL_ONLY", text_color="gray")
        self.lbl_status.pack(anchor="w", padx=15, pady=2)

        self.lbl_device = ctk.CTkLabel(self, text="Device: Not registered", text_color="gray")
        self.lbl_device.pack(anchor="w", padx=15, pady=(0, 8))

        self.entry_url = ctk.CTkEntry(
            self, placeholder_text="Backend URL (https://...)", width=320
        )
        self.entry_url.pack(anchor="w", padx=15, pady=4)

        self.entry_email = ctk.CTkEntry(
            self, placeholder_text="Cloud Email", width=320
        )
        self.entry_email.pack(anchor="w", padx=15, pady=4)

        self.entry_password = ctk.CTkEntry(
            self, placeholder_text="Cloud Password", show="*", width=320
        )
        self.entry_password.pack(anchor="w", padx=15, pady=4)

        self.entry_device_name = ctk.CTkEntry(
            self, placeholder_text="Device Name (optional)", width=320
        )
        self.entry_device_name.pack(anchor="w", padx=15, pady=4)

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(anchor="w", padx=15, pady=(8, 12))

        self.btn_link = ctk.CTkButton(
            btn_row, text="Connect Cloud", command=self._on_link, width=120
        )
        self.btn_link.pack(side="left", padx=(0, 8))

        self.btn_sync = ctk.CTkButton(
            btn_row, text="Sync Now", command=self._on_sync_now, width=100, fg_color="#2fa572"
        )
        self.btn_sync.pack(side="left", padx=(0, 8))

        self.btn_rotate = ctk.CTkButton(
            btn_row, text="Rotate Key", command=self._on_rotate_key, width=100
        )
        self.btn_rotate.pack(side="left", padx=(0, 8))

        self.btn_unlink = ctk.CTkButton(
            btn_row, text="Unlink", command=self._on_unlink, width=90, fg_color="#a83232"
        )
        self.btn_unlink.pack(side="left")

    def refresh_status(self, feedback_message: str = None, feedback_color: str = None):
        snap = self.sync_coordinator.get_status_snapshot(self.user["id"])
        label = snap.get("status_message") or snap["sync_status"]
        last_pull = snap.get("last_pull_at") or "Never"
        last_push = snap.get("last_push_at") or "Never"
        failed = snap.get("failed_outbox", 0)
        status_text = (
            f"Status: {label} | Pending Outbox: {snap['pending_outbox']} | Failed: {failed}\n"
            f"Last Pull: {last_pull} | Last Push: {last_push}"
        )
        if snap.get("last_error"):
            status_text += f"\nDetail: {snap['last_error'][:110]}"
        elif feedback_message:
            status_text += f"\n{feedback_message[:110]}"
        color = feedback_color or (
            "#2fa572"
            if snap["sync_status"] == "SYNCED"
            else (
                "orange"
                if snap["sync_status"] in ("OFFLINE", "SYNCING", "REAUTH_REQUIRED")
                else ("red" if snap["sync_status"] in ("DEVICE_REVOKED", "ERROR") else "gray")
            )
        )
        self.lbl_status.configure(text=status_text, text_color=color)

        if snap["linked"]:
            dev_str = f"Cloud: {snap['remote_email']} | Device: {snap['device_name']} (v{snap['key_version']})"
            self.lbl_device.configure(text=dev_str)
            if not self.entry_url.get() and snap["base_url"]:
                self.entry_url.insert(0, snap["base_url"])
            if not self.entry_email.get() and snap["remote_email"]:
                self.entry_email.insert(0, snap["remote_email"])
        else:
            self.lbl_device.configure(text="Device: Local offline mode only")

    def handle_sync_event(self, ev: dict):
        etype = ev.get("type")
        if etype == "SYNC_ERROR":
            detail = ev.get("detail") or "Cloud sync failed."
            self.refresh_status(feedback_message=detail, feedback_color="red")
        elif etype == "SYNC_FEEDBACK":
            detail = ev.get("detail") or ""
            level = ev.get("level", "info")
            color = "red" if level == "error" else ("orange" if level == "warning" else "gray")
            self.refresh_status(feedback_message=detail, feedback_color=color)
        elif etype == "ACCOUNT_LINKED":
            self.refresh_status(feedback_message="Cloud account linked & device registered.", feedback_color="#2fa572")
        elif etype == "KEY_ROTATED":
            ver = ev.get("key_version")
            self.refresh_status(feedback_message=f"Device key rotated (v{ver}).", feedback_color="#2fa572")
        elif etype == "ACCOUNT_UNLINKED":
            self.refresh_status(feedback_message="Cloud account unlinked.", feedback_color="gray")
        else:
            self.refresh_status()

    def _on_link(self):
        base_url = self.entry_url.get().strip()
        email = self.entry_email.get().strip()
        password = self.entry_password.get()
        dev_name = self.entry_device_name.get().strip() or None
        if not base_url or not email or not password:
            self.lbl_status.configure(text="Enter Backend URL, Cloud Email, and Password.", text_color="orange")
            return
        self.entry_password.delete(0, "end")
        self.lbl_status.configure(text="Connecting & registering device...", text_color="orange")
        self.sync_coordinator.link_cloud_account_async(
            self.user["id"], base_url, email, password, device_name=dev_name
        )

    def _on_sync_now(self):
        self.lbl_status.configure(text="Synchronization queued...", text_color="orange")
        self.sync_coordinator.trigger_manual_sync(explicit=True)

    def _on_rotate_key(self):
        self.lbl_status.configure(text="Rotating device HMAC key...", text_color="orange")
        self.sync_coordinator.rotate_key_async(self.user["id"])

    def _on_unlink(self):
        if not messagebox.askyesno(
            "Unlink Cloud Account",
            "Disconnect this device from your SignAssist cloud account?\n\n"
            "Your local gestures, samples, models, and pending outbox items will be preserved.",
        ):
            return
        self.lbl_status.configure(text="Unlinking cloud account...", text_color="orange")
        self.sync_coordinator.unlink_cloud_account_async(self.user["id"])
