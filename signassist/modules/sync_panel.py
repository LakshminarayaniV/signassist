
import os
import customtkinter as ctk
from tkinter import messagebox

BG = "#0B1020"
CARD = "#151D32"
CARD_LIGHT = "#1C2740"
PURPLE = "#8B5CF6"
PURPLE_HOVER = "#7C3AED"
TEXT = "#F8FAFC"
MUTED = "#94A3B8"
GREEN = "#22C55E"
RED = "#EF4444"
ORANGE = "#F59E0B"
BORDER = "#26334F"

DEFAULT_BACKEND_URL = os.getenv(
    "SIGNASSIST_API_URL",
    "https://signassist.onrender.com"
).rstrip("/")


class CloudSyncPanel(ctk.CTkFrame):

    def __init__(self, master, user, sync_coordinator):
        super().__init__(
            master,
            fg_color="transparent",
            corner_radius=0,
            border_width=0
        )

        self.user = user
        self.sync_coordinator = sync_coordinator
        self._linked = False
        self._known_base_url = DEFAULT_BACKEND_URL

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._build_ui()
        self.refresh_status()

    def _build_ui(self):

        # Main full-width container
        self.container = ctk.CTkFrame(
            self,
            fg_color=CARD,
            corner_radius=12,
            border_width=1,
            border_color=BORDER
        )
        self.container.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=0,
            pady=0
        )

        self.container.grid_columnconfigure(0, weight=1)

        # Header
        header = ctk.CTkFrame(
            self.container,
            fg_color="transparent"
        )
        header.grid(
            row=0,
            column=0,
            padx=18,
            pady=(14, 8),
            sticky="ew"
        )

        ctk.CTkLabel(
            header,
            text="CLOUD SYNCHRONIZATION",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=PURPLE
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="Cloud Account",
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color=TEXT
        ).pack(anchor="w", pady=(3, 2))

        ctk.CTkLabel(
            header,
            text="Manage your connected devices and keep your SignAssist data synchronized.",
            font=ctk.CTkFont(size=11),
            text_color=MUTED,
            wraplength=750,
            justify="left"
        ).pack(anchor="w")

        # Connection status
        self.status_card = ctk.CTkFrame(
            self.container,
            fg_color=CARD_LIGHT,
            corner_radius=10
        )
        self.status_card.grid(
            row=1,
            column=0,
            padx=14,
            pady=6,
            sticky="ew"
        )
        self.status_card.grid_columnconfigure(0, weight=1)

        status_top = ctk.CTkFrame(
            self.status_card,
            fg_color="transparent"
        )
        status_top.pack(
            fill="x",
            padx=13,
            pady=(11, 2)
        )

        self.lbl_status = ctk.CTkLabel(
            status_top,
            text="Checking cloud connection...",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=ORANGE
        )
        self.lbl_status.pack(side="left")

        self.status_indicator = ctk.CTkLabel(
            status_top,
            text="●",
            font=ctk.CTkFont(size=13),
            text_color=ORANGE
        )
        self.status_indicator.pack(side="right")

        self.lbl_account = ctk.CTkLabel(
            self.status_card,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=MUTED,
            anchor="w"
        )
        self.lbl_account.pack(
            fill="x",
            padx=13,
            pady=2
        )

        self.lbl_last_sync = ctk.CTkLabel(
            self.status_card,
            text="Last synchronized: Not yet",
            font=ctk.CTkFont(size=11),
            text_color=MUTED,
            anchor="w"
        )
        self.lbl_last_sync.pack(
            fill="x",
            padx=13,
            pady=(2, 11)
        )

        # Connection form
        self.connection_card = ctk.CTkFrame(
            self.container,
            fg_color=CARD_LIGHT,
            corner_radius=10
        )
        self.connection_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            self.connection_card,
            text="Connect your SignAssist account",
            font=ctk.CTkFont(size=14, weight="bold"),
            text_color=TEXT
        ).pack(
            anchor="w",
            padx=13,
            pady=(12, 3)
        )

        ctk.CTkLabel(
            self.connection_card,
            text="Sign in to synchronize your personalized gestures and settings across PCs.",
            font=ctk.CTkFont(size=11),
            text_color=MUTED,
            wraplength=750,
            justify="left"
        ).pack(
            anchor="w",
            padx=13,
            pady=(0, 7)
        )

        self.entry_email = self._create_entry(
            self.connection_card,
            "SignAssist email"
        )

        self.entry_password = self._create_entry(
            self.connection_card,
            "Password",
            show="*"
        )

        self.entry_device_name = self._create_entry(
            self.connection_card,
            "Device name (optional)"
        )

        self.btn_link = ctk.CTkButton(
            self.connection_card,
            text="Connect Cloud Account",
            command=self._on_link,
            height=36,
            corner_radius=8,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.btn_link.pack(
            fill="x",
            padx=13,
            pady=(7, 12)
        )

        # Sync actions
        self.actions_card = ctk.CTkFrame(
            self.container,
            fg_color=CARD_LIGHT,
            corner_radius=10
        )
        self.actions_card.grid_columnconfigure(0, weight=1)

        self.btn_sync = ctk.CTkButton(
            self.actions_card,
            text="Sync Now",
            command=self._on_sync_now,
            height=36,
            corner_radius=8,
            fg_color=GREEN,
            hover_color="#16A34A",
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.btn_sync.grid(
            row=0,
            column=0,
            padx=13,
            pady=(11, 6),
            sticky="ew"
        )

        self.btn_unlink = ctk.CTkButton(
            self.actions_card,
            text="Disconnect Account",
            command=self._on_unlink,
            height=32,
            corner_radius=8,
            fg_color="transparent",
            hover_color="#7F1D1D",
            border_width=1,
            border_color="#7F1D1D",
            text_color="#FCA5A5",
            font=ctk.CTkFont(size=11)
        )
        self.btn_unlink.grid(
            row=1,
            column=0,
            padx=13,
            pady=(0, 11),
            sticky="ew"
        )

        # Footer information
        footer = ctk.CTkFrame(
            self.container,
            fg_color="transparent"
        )
        footer.grid(
            row=4,
            column=0,
            padx=16,
            pady=(7, 12),
            sticky="ew"
        )

        ctk.CTkLabel(
            footer,
            text="●",
            text_color=GREEN,
            font=ctk.CTkFont(size=10)
        ).pack(side="left", padx=(0, 6))

        ctk.CTkLabel(
            footer,
            text="Your local gestures remain available offline.",
            font=ctk.CTkFont(size=10),
            text_color=MUTED
        ).pack(side="left")

    def _create_entry(self, parent, placeholder, show=None):

        options = {
            "placeholder_text": placeholder,
            "height": 34,
            "corner_radius": 7,
            "fg_color": CARD,
            "border_color": BORDER,
            "text_color": TEXT,
            "font": ctk.CTkFont(size=11)
        }

        if show:
            options["show"] = show

        entry = ctk.CTkEntry(parent, **options)
        entry.pack(
            fill="x",
            padx=13,
            pady=4
        )

        return entry

    @staticmethod
    def _mask_email(email):

        if not email or "@" not in email:
            return ""

        name, domain = email.split("@", 1)

        masked = (
            name[:1] + "•••"
            if len(name) <= 2
            else name[:2] + "•••"
        )

        return f"{masked}@{domain}"

    @staticmethod
    def _friendly_status(status, linked):

        if not linked:
            return "Cloud account not connected", MUTED

        mapping = {
            "SYNCED": ("Cloud synced", GREEN),
            "SYNCING": ("Syncing your data...", ORANGE),
            "OFFLINE": (
                "Offline — changes saved on this PC",
                ORANGE
            ),
            "REAUTH_REQUIRED": (
                "Please reconnect your account",
                ORANGE
            ),
            "DEVICE_REVOKED": (
                "This device needs to be reconnected",
                RED
            ),
            "ERROR": ("Sync needs attention", RED),
            "LOCAL_ONLY": (
                "Cloud account not connected",
                MUTED
            )
        }

        return mapping.get(
            status,
            ("Cloud connected", GREEN)
        )

    def refresh_status(
        self,
        feedback_message=None,
        feedback_color=None
    ):

        try:
            snap = self.sync_coordinator.get_status_snapshot(
                self.user["id"]
            )

            self._linked = bool(snap.get("linked"))

            if snap.get("base_url"):
                self._known_base_url = snap["base_url"].rstrip("/")

            status, color = self._friendly_status(
                snap.get("sync_status", "LOCAL_ONLY"),
                self._linked
            )

            if feedback_message:
                status = feedback_message

            if feedback_color:
                color = feedback_color

            self.lbl_status.configure(
                text=status,
                text_color=color
            )

            self.status_indicator.configure(
                text_color=color
            )

            if self._linked:

                email = self._mask_email(
                    snap.get("remote_email", "")
                )

                self.lbl_account.configure(
                    text=(
                        f"Connected account: {email}"
                        if email
                        else "Your SignAssist account is connected"
                    )
                )

                last_sync = (
                    snap.get("last_pull_at")
                    or snap.get("last_push_at")
                    or "Not yet"
                )

                self.lbl_last_sync.configure(
                    text=f"Last synchronized: {last_sync}"
                )

                self.connection_card.grid_remove()

                self.actions_card.grid(
                    row=2,
                    column=0,
                    padx=14,
                    pady=6,
                    sticky="ew"
                )

            else:

                self.lbl_account.configure(
                    text="Connect your account to sync across devices."
                )

                self.lbl_last_sync.configure(
                    text="Your local data remains available on this PC."
                )

                self.actions_card.grid_remove()

                self.connection_card.grid(
                    row=2,
                    column=0,
                    padx=14,
                    pady=6,
                    sticky="ew"
                )

                if (
                    not self.entry_email.get()
                    and snap.get("remote_email")
                ):
                    self.entry_email.insert(
                        0,
                        snap["remote_email"]
                    )

        except Exception:
            self.lbl_status.configure(
                text="Unable to check cloud status. Local data is available.",
                text_color=RED
            )

            self.status_indicator.configure(
                text_color=RED
            )

    def handle_sync_event(self, ev: dict):

        etype = ev.get("type")

        if etype == "SYNC_ERROR":
            self.refresh_status(
                feedback_message=(
                    "Sync couldn't complete. We'll retry automatically."
                ),
                feedback_color=RED
            )

        elif etype == "SYNC_FEEDBACK":

            level = ev.get("level", "info")

            if level == "error":
                message, color = "Sync needs attention", RED

            elif level == "warning":
                message, color = (
                    "Cloud connection temporarily unavailable",
                    ORANGE
                )

            else:
                message, color = "Cloud data updated", GREEN

            self.refresh_status(
                feedback_message=message,
                feedback_color=color
            )

        elif etype == "ACCOUNT_LINKED":

            self.entry_password.delete(0, "end")

            self.refresh_status(
                feedback_message="Cloud account connected successfully.",
                feedback_color=GREEN
            )

        elif etype == "KEY_ROTATED":

            self.refresh_status(
                feedback_message="Device security settings updated.",
                feedback_color=GREEN
            )

        elif etype == "ACCOUNT_UNLINKED":

            self.entry_password.delete(0, "end")

            self.refresh_status(
                feedback_message=(
                    "Account disconnected. Local data is preserved."
                ),
                feedback_color=MUTED
            )

        else:
            self.refresh_status()

    def _on_link(self):

        email = self.entry_email.get().strip()
        password = self.entry_password.get()

        device_name = (
            self.entry_device_name.get().strip() or None
        )

        if not email or not password:

            self.lbl_status.configure(
                text="Enter your email and password to continue.",
                text_color=ORANGE
            )
            return

        self.entry_password.delete(0, "end")

        self.lbl_status.configure(
            text="Connecting your cloud account...",
            text_color=ORANGE
        )

        base_url = (
            self._known_base_url
            or DEFAULT_BACKEND_URL
        )

        self.sync_coordinator.link_cloud_account_async(
            self.user["id"],
            base_url,
            email,
            password,
            device_name=device_name
        )

    def _on_sync_now(self):

        self.lbl_status.configure(
            text="Syncing your SignAssist data...",
            text_color=ORANGE
        )

        self.sync_coordinator.trigger_manual_sync(
            explicit=True
        )

    def _on_rotate_key(self):

        # Retained for internal compatibility.
        self.sync_coordinator.rotate_key_async(
            self.user["id"]
        )

    def _on_unlink(self):

        confirmed = messagebox.askyesno(
            "Disconnect Cloud Account",
            "Disconnect this PC from your SignAssist cloud account?\n\n"
            "Your local gestures, samples, models and pending changes "
            "will be preserved."
        )

        if not confirmed:
            return

        self.lbl_status.configure(
            text="Disconnecting cloud account...",
            text_color=ORANGE
        )

        self.sync_coordinator.unlink_cloud_account_async(
            self.user["id"]
        )
