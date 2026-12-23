import os
import customtkinter as ctk

DEFAULT_API_BASE_URL = os.environ.get(
    "SIGNASSIST_API_BASE_URL", "https://signassist.onrender.com"
).strip() or "https://signassist.onrender.com"


class LoginFrame(ctk.CTkFrame):
    """
    Modern CustomTkinter Login & User Registration Screen.
    Supports both local offline accounts and unified cloud accounts
    authenticated via the shared backend API (/api/v1/auth/token/).
    """
    def __init__(self, master, db_manager, on_login_success, sync_coordinator=None):
        super().__init__(master)
        self.db_manager = db_manager
        self.on_login_success = on_login_success
        self.sync_coordinator = sync_coordinator

        self.setup_ui()

    def setup_ui(self):
        # Card container
        self.card = ctk.CTkFrame(self, corner_radius=15, width=420, height=520)
        self.card.place(relx=0.5, rely=0.5, anchor="center")

        # Title
        self.title_label = ctk.CTkLabel(
            self.card, text="SignAssist", font=ctk.CTkFont(size=28, weight="bold")
        )
        self.title_label.pack(pady=(30, 5))

        self.subtitle_label = ctk.CTkLabel(
            self.card, text="", font=ctk.CTkFont(size=14), text_color="gray"
        )
        self.subtitle_label.pack(pady=(0, 20))

        # Mode Tabview (Login / Register)
        self.tabview = ctk.CTkTabview(self.card, width=340, height=360)
        self.tabview.pack(padx=20, pady=10)

        self.tab_login = self.tabview.add("Login")
        self.tab_register = self.tabview.add("Register")

        self._build_login_tab()
        self._build_register_tab()

    def _build_login_tab(self):
        # Email or Username Entry
        self.login_user = ctk.CTkEntry(self.tab_login, placeholder_text="Email or Username", width=280)
        self.login_user.pack(pady=12)

        # Password Entry
        self.login_pass = ctk.CTkEntry(self.tab_login, placeholder_text="Password", show="*", width=280)
        self.login_pass.pack(pady=12)
        self.login_pass.bind("<Return>", lambda e: self._handle_login())

        # Remember me
        self.remember_var = ctk.CTkCheckBox(self.tab_login, text="Remember Me")
        self.remember_var.pack(pady=5)

        # Status Label
        self.login_status = ctk.CTkLabel(self.tab_login, text="", text_color="red")
        self.login_status.pack(pady=5)

        # Login Button
        self.btn_login = ctk.CTkButton(
            self.tab_login, text="Sign In", width=280, command=self._handle_login
        )
        self.btn_login.pack(pady=15)

    def _build_register_tab(self):
        # Username Entry
        self.reg_user = ctk.CTkEntry(self.tab_register, placeholder_text="New Username", width=280)
        self.reg_user.pack(pady=10)

        # Password Entry
        self.reg_pass = ctk.CTkEntry(self.tab_register, placeholder_text="Password", show="*", width=280)
        self.reg_pass.pack(pady=10)

        # Confirm Password Entry
        self.reg_confirm = ctk.CTkEntry(self.tab_register, placeholder_text="Confirm Password", show="*", width=280)
        self.reg_confirm.pack(pady=10)

        # Status Label
        self.reg_status = ctk.CTkLabel(self.tab_register, text="", text_color="red")
        self.reg_status.pack(pady=5)

        # Register Button
        self.btn_register = ctk.CTkButton(
            self.tab_register, text="Create Account", width=280, command=self._handle_register
        )
        self.btn_register.pack(pady=10)

    def _handle_login(self):
        identifier = self.login_user.get().strip()
        password = self.login_pass.get().strip()

        if not identifier or not password:
            self.login_status.configure(text="Please fill in all fields.", text_color="red")
            return

        # 1. Try local SQLite authentication first (supports offline mode & legacy local users)
        lookup = identifier.lower() if "@" in identifier else identifier
        user = self.db_manager.authenticate_user(lookup, password)
        if not user and lookup != identifier:
            user = self.db_manager.authenticate_user(identifier, password)
        if user:
            self.login_status.configure(text="Success!", text_color="green")
            self.on_login_success(user)
            return

        # 2. If it's an email and we have a sync_coordinator, authenticate via the shared backend API
        if "@" in identifier and self.sync_coordinator is not None:
            self._authenticate_cloud_account(identifier.lower(), password)
            return

        self.login_status.configure(text="Invalid credentials.", text_color="red")

    def _authenticate_cloud_account(self, email: str, password: str):
        from sync.api_client import (
            AuthenticationError,
            CloudAPIClient,
            CloudAPIError,
            NetworkUnavailableError,
            TransientServerError,
            redact_sensitive_text,
        )

        self.login_status.configure(text="Signing in with cloud account...", text_color="gray")
        self.update_idletasks()

        base_url = DEFAULT_API_BASE_URL
        try:
            client = CloudAPIClient(
                base_url=base_url,
                allow_insecure_localhost=getattr(
                    self.sync_coordinator.auth_manager, "allow_insecure_localhost", False
                ),
            )
            tokens = client.obtain_token(email, password)
        except AuthenticationError as exc:
            msg = redact_sensitive_text(str(exc), max_len=160) or "Invalid email or password."
            self.login_status.configure(text=msg, text_color="red")
            return
        except NetworkUnavailableError:
            self.login_status.configure(
                text="Cannot reach cloud server (offline). Check internet and retry.",
                text_color="red",
            )
            return
        except (TransientServerError, CloudAPIError) as exc:
            msg = redact_sensitive_text(str(exc), max_len=160) or "Server error. Please try again."
            self.login_status.configure(text=msg, text_color="red")
            return

        if not isinstance(tokens, dict) or not tokens.get("access") or not tokens.get("refresh"):
            self.login_status.configure(
                text="Cloud server returned an invalid token response.",
                text_color="red",
            )
            return

        # Find or create the matching local SQLite user record (preserving existing IDs/data)
        user, created = self._ensure_local_user(email, password)
        if not user:
            self.login_status.configure(text="Failed to initialize local profile.", text_color="red")
            return

        # Link cloud account + device credentials using the already-validated tokens
        try:
            self.sync_coordinator.auth_manager.link_account(
                local_user_id=user["id"],
                base_url=base_url,
                email=email,
                password=password,
                tokens=tokens,
            )
        except Exception as exc:
            if created:
                with self.db_manager.get_connection() as conn:
                    conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
                    conn.commit()
            msg = redact_sensitive_text(str(exc), max_len=160) or "Failed to link cloud account."
            self.login_status.configure(text=f"Cloud sign-in failed: {msg}", text_color="red")
            return

        self.login_status.configure(text="Success!", text_color="green")
        self.on_login_success(user)

    def _ensure_local_user(self, email: str, password: str):
        with self.db_manager.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1",
                (email,),
            ).fetchone()
            if row:
                return dict(row), False
        user_id, _ = self.db_manager.register_user(email, password)
        if not user_id:
            return None, False
        with self.db_manager.get_connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return (dict(row), True) if row else (None, False)

    def _handle_register(self):
        username = self.reg_user.get().strip()
        password = self.reg_pass.get().strip()
        confirm = self.reg_confirm.get().strip()

        if not username or not password or not confirm:
            self.reg_status.configure(text="Please fill in all fields.", text_color="red")
            return

        if password != confirm:
            self.reg_status.configure(text="Passwords do not match.", text_color="red")
            return

        user_id, msg = self.db_manager.register_user(username, password)
        if user_id:
            self.reg_status.configure(text="Account created! Switch to Login.", text_color="green")
            self.tabview.set("Login")
            self.login_user.insert(0, username)
        else:
            self.reg_status.configure(text=msg, text_color="red")
