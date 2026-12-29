
import os
import customtkinter as ctk

DEFAULT_API_BASE_URL = os.environ.get(
    "SIGNASSIST_API_BASE_URL",
    "https://signassist.onrender.com"
).strip() or "https://signassist.onrender.com"

# Theme
BG = "#0B1020"
CARD = "#151D32"
CARD_ALT = "#1B2640"
PURPLE = "#8B5CF6"
PURPLE_HOVER = "#7C3AED"
TEXT = "#F1F5F9"
MUTED = "#94A3B8"
BORDER = "#293653"
GREEN = "#22C55E"
RED = "#EF4444"


class LoginFrame(ctk.CTkFrame):

    def __init__(
        self,
        master,
        db_manager,
        on_login_success,
        sync_coordinator=None
    ):
        super().__init__(master, fg_color=BG)

        self.db_manager = db_manager
        self.on_login_success = on_login_success
        self.sync_coordinator = sync_coordinator

        self.setup_ui()

    # ==================================================
    # MAIN UI
    # ==================================================

    def setup_ui(self):

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.card = ctk.CTkFrame(
            self,
            width=480,
            height=700,
            corner_radius=22,
            fg_color=CARD,
            border_width=1,
            border_color=BORDER
        )

        self.card.place(
            relx=0.5,
            rely=0.5,
            anchor="center"
        )

        self.card.pack_propagate(False)

        # Brand
        brand_frame = ctk.CTkFrame(
            self.card,
            fg_color="transparent"
        )

        brand_frame.pack(
            fill="x",
            padx=30,
            pady=(22, 0)
        )

        ctk.CTkLabel(
            brand_frame,
            text="SignAssist",
            font=("Segoe UI", 32, "bold"),
            text_color=TEXT
        ).pack()

        ctk.CTkLabel(
            brand_frame,
            text="GESTURE CONTROL • SMART ASSISTANCE",
            font=("Segoe UI", 10, "bold"),
            text_color=PURPLE
        ).pack(pady=(5, 0))

        # Welcome heading
        ctk.CTkLabel(
            self.card,
            text="Welcome to SignAssist",
            font=("Segoe UI", 18, "bold"),
            text_color=TEXT
        ).pack(pady=(17, 4))

        ctk.CTkLabel(
            self.card,
            text="Sign in to continue or create a new account.",
            font=("Segoe UI", 12),
            text_color=MUTED
        ).pack(pady=(0, 12))

        # Login / Register tabs
        self.tabview = ctk.CTkTabview(
            self.card,
            width=420,
            height=490,
            corner_radius=14,
            fg_color=CARD_ALT,
            segmented_button_fg_color=BG,
            segmented_button_selected_color=PURPLE,
            segmented_button_selected_hover_color=PURPLE_HOVER,
            segmented_button_unselected_color=BG,
            segmented_button_unselected_hover_color=CARD,
            text_color=TEXT
        )

        self.tabview.pack(
            padx=25,
            pady=(0, 15),
            fill="both",
            expand=True
        )

        self.tab_login = self.tabview.add("Login")
        self.tab_register = self.tabview.add("Register")

        self._build_login_tab()
        self._build_register_tab()

        self.tabview.set("Login")

    # ==================================================
    # REUSABLE ENTRY
    # ==================================================

    def create_entry(self, parent, placeholder, password=False):

        return ctk.CTkEntry(
            parent,
            placeholder_text=placeholder,
            show="*" if password else "",
            height=46,
            corner_radius=10,
            fg_color=BG,
            border_color=BORDER,
            border_width=1,
            text_color=TEXT,
            placeholder_text_color=MUTED,
            font=("Segoe UI", 13)
        )

    # ==================================================
    # LOGIN TAB
    # ==================================================

    def _build_login_tab(self):

        self.tab_login.grid_columnconfigure(0, weight=1)

        content = ctk.CTkFrame(
            self.tab_login,
            fg_color="transparent"
        )

        content.pack(
            fill="both",
            expand=True,
            padx=20,
            pady=(8, 8)
        )

        content.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            content,
            text="Welcome Back!",
            font=("Segoe UI", 22, "bold"),
            text_color=TEXT
        ).pack(pady=(12, 4))

        ctk.CTkLabel(
            content,
            text="Enter your credentials to access your account.",
            font=("Segoe UI", 11),
            text_color=MUTED
        ).pack(pady=(0, 18))

        self.login_user = self.create_entry(
            content,
            "Email or Username"
        )

        self.login_user.pack(
            fill="x",
            pady=7
        )

        self.login_pass = self.create_entry(
            content,
            "Password",
            password=True
        )

        self.login_pass.pack(
            fill="x",
            pady=7
        )

        self.login_pass.bind(
            "<Return>",
            lambda event: self._handle_login()
        )

        self.remember_var = ctk.CTkCheckBox(
            content,
            text="Remember Me",
            font=("Segoe UI", 12),
            text_color=TEXT,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            border_color=MUTED,
            corner_radius=5
        )

        self.remember_var.pack(
            anchor="w",
            pady=(9, 5)
        )

        self.login_status = ctk.CTkLabel(
            content,
            text="",
            font=("Segoe UI", 11),
            text_color=RED,
            wraplength=340
        )

        self.login_status.pack(
            fill="x",
            pady=(5, 2)
        )

        self.btn_login = ctk.CTkButton(
            content,
            text="Sign In",
            command=self._handle_login,
            height=47,
            corner_radius=10,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            text_color="white",
            font=("Segoe UI", 14, "bold")
        )

        self.btn_login.pack(
            fill="x",
            pady=(9, 12)
        )

        ctk.CTkLabel(
            content,
            text="Don't have an account?",
            font=("Segoe UI", 11),
            text_color=MUTED
        ).pack(pady=(3, 4))

        self.btn_signup = ctk.CTkButton(
            content,
            text="Create New Account  →",
            command=self.open_register_tab,
            height=40,
            corner_radius=10,
            fg_color="transparent",
            hover_color=CARD,
            border_width=1,
            border_color=PURPLE,
            text_color=PURPLE,
            font=("Segoe UI", 13, "bold")
        )

        self.btn_signup.pack(
            fill="x",
            pady=(2, 5)
        )

    # ==================================================
    # REGISTER TAB
    # ==================================================

    def _build_register_tab(self):

        self.tab_register.grid_columnconfigure(0, weight=1)

        content = ctk.CTkFrame(
            self.tab_register,
            fg_color="transparent"
        )

        content.pack(
            fill="both",
            expand=True,
            padx=20,
            pady=(5, 8)
        )

        content.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            content,
            text="Create Your Account",
            font=("Segoe UI", 22, "bold"),
            text_color=TEXT
        ).pack(pady=(8, 4))

        ctk.CTkLabel(
            content,
            text="Join SignAssist and get started.",
            font=("Segoe UI", 11),
            text_color=MUTED
        ).pack(pady=(0, 13))

        self.reg_user = self.create_entry(
            content,
            "Username"
        )

        self.reg_user.pack(
            fill="x",
            pady=6
        )

        self.reg_email = self.create_entry(
            content,
            "Email Address"
        )

        self.reg_email.pack(
            fill="x",
            pady=6
        )

        self.reg_pass = self.create_entry(
            content,
            "Password",
            password=True
        )

        self.reg_pass.pack(
            fill="x",
            pady=6
        )

        self.reg_confirm = self.create_entry(
            content,
            "Confirm Password",
            password=True
        )

        self.reg_confirm.pack(
            fill="x",
            pady=6
        )

        self.reg_confirm.bind(
            "<Return>",
            lambda event: self._handle_register()
        )

        self.reg_status = ctk.CTkLabel(
            content,
            text="",
            font=("Segoe UI", 11),
            text_color=RED,
            wraplength=340
        )

        self.reg_status.pack(
            fill="x",
            pady=(6, 2)
        )

        self.btn_register = ctk.CTkButton(
            content,
            text="Create Account",
            command=self._handle_register,
            height=46,
            corner_radius=10,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            text_color="white",
            font=("Segoe UI", 14, "bold")
        )

        self.btn_register.pack(
            fill="x",
            pady=(8, 8)
        )

        self.btn_back_login = ctk.CTkButton(
            content,
            text="← Back to Login",
            command=self.open_login_tab,
            height=36,
            corner_radius=8,
            fg_color="transparent",
            hover_color=CARD,
            text_color=MUTED,
            font=("Segoe UI", 12)
        )

        self.btn_back_login.pack(
            fill="x",
            pady=(2, 4)
        )

    # ==================================================
    # TAB NAVIGATION
    # ==================================================

    def open_register_tab(self):

        self.login_status.configure(text="")
        self.tabview.set("Register")

    def open_login_tab(self):

        self.reg_status.configure(text="")
        self.tabview.set("Login")

    # ==================================================
    # LOGIN AUTHENTICATION
    # ==================================================

    def _handle_login(self):

        identifier = self.login_user.get().strip()
        password = self.login_pass.get().strip()

        if not identifier or not password:

            self.login_status.configure(
                text="Please fill in all fields.",
                text_color=RED
            )

            return

        lookup = (
            identifier.lower()
            if "@" in identifier
            else identifier
        )

        # Local SQLite Authentication
        user = self.db_manager.authenticate_user(
            lookup,
            password
        )

        if not user and lookup != identifier:

            user = self.db_manager.authenticate_user(
                identifier,
                password
            )

        if user:

            self.login_status.configure(
                text="Login successful!",
                text_color=GREEN
            )

            self.on_login_success(user)

            return

        # Cloud Authentication
        if self.sync_coordinator is not None:

            cloud_id = (
                identifier.lower()
                if "@" in identifier
                else identifier
            )

            self._authenticate_cloud_account(
                cloud_id,
                password
            )

            return

        self.login_status.configure(
            text="Invalid credentials.",
            text_color=RED
        )

    # ==================================================
    # CLOUD LOGIN
    # ==================================================

    def _authenticate_cloud_account(self, email: str, password: str):

        from sync.api_client import (
            AuthenticationError,
            CloudAPIClient,
            CloudAPIError,
            NetworkUnavailableError,
            TransientServerError,
            redact_sensitive_text,
        )

        self.login_status.configure(
            text="Signing in with cloud account...",
            text_color=MUTED
        )

        self.update_idletasks()

        base_url = DEFAULT_API_BASE_URL

        try:

            client = CloudAPIClient(
                base_url=base_url,
                allow_insecure_localhost=getattr(
                    self.sync_coordinator.auth_manager,
                    "allow_insecure_localhost",
                    False
                )
            )

            tokens = client.obtain_token(
                email,
                password
            )

        except AuthenticationError as exc:

            msg = redact_sensitive_text(
                str(exc),
                max_len=160
            ) or "Invalid email or password."

            self.login_status.configure(
                text=msg,
                text_color=RED
            )

            return

        except NetworkUnavailableError:

            self.login_status.configure(
                text="Cannot reach cloud server. Check your internet and retry.",
                text_color=RED
            )

            return

        except (TransientServerError, CloudAPIError) as exc:

            msg = redact_sensitive_text(
                str(exc),
                max_len=160
            ) or "Server error. Please try again."

            self.login_status.configure(
                text=msg,
                text_color=RED
            )

            return

        if (
            not isinstance(tokens, dict)
            or not tokens.get("access")
            or not tokens.get("refresh")
        ):

            self.login_status.configure(
                text="Cloud server returned an invalid token response.",
                text_color=RED
            )

            return

        # Find or create local user
        user, created = self._ensure_local_user(
            email,
            password
        )

        if not user:

            self.login_status.configure(
                text="Failed to initialize local profile.",
                text_color=RED
            )

            return

        # Link cloud account
        try:

            self.sync_coordinator.auth_manager.link_account(
                local_user_id=user["id"],
                base_url=base_url,
                email=email,
                password=password,
                tokens=tokens
            )

        except Exception as exc:

            if created:

                with self.db_manager.get_connection() as conn:

                    conn.execute(
                        "DELETE FROM users WHERE id = ?",
                        (user["id"],)
                    )

                    conn.commit()

            msg = redact_sensitive_text(
                str(exc),
                max_len=160
            ) or "Failed to link cloud account."

            self.login_status.configure(
                text=f"Cloud sign-in failed: {msg}",
                text_color=RED
            )

            return

        self.login_status.configure(
            text="Login successful!",
            text_color=GREEN
        )

        self.on_login_success(user)

    # ==================================================
    # LOCAL USER CREATION
    # ==================================================

    def _ensure_local_user(self, email: str, password: str):

        with self.db_manager.get_connection() as conn:

            row = conn.execute(
                """
                SELECT *
                FROM users
                WHERE LOWER(username) = LOWER(?)
                LIMIT 1
                """,
                (email,)
            ).fetchone()

            if row:
                return dict(row), False

        user_id, _ = self.db_manager.register_user(
            email,
            password
        )

        if not user_id:
            return None, False

        with self.db_manager.get_connection() as conn:

            row = conn.execute(
                "SELECT * FROM users WHERE id = ?",
                (user_id,)
            ).fetchone()

            return (
                (dict(row), True)
                if row
                else (None, False)
            )

    # ==================================================
    # REGISTRATION
    # ==================================================

    def _handle_register(self):

        username = self.reg_user.get().strip()
        email = self.reg_email.get().strip().lower()
        password = self.reg_pass.get().strip()
        confirm = self.reg_confirm.get().strip()

        # Empty field validation
        if not username or not email or not password or not confirm:

            self.reg_status.configure(
                text="Please fill in all fields.",
                text_color=RED
            )

            return

        # Email validation
        if "@" not in email or "." not in email.split("@")[-1]:

            self.reg_status.configure(
                text="Please enter a valid email address.",
                text_color=RED
            )

            return

        # Password validation
        if password != confirm:

            self.reg_status.configure(
                text="Passwords do not match.",
                text_color=RED
            )

            return

        if len(password) < 6:

            self.reg_status.configure(
                text="Password must contain at least 6 characters.",
                text_color=RED
            )

            return

        # Cloud registration
        if self.sync_coordinator is not None:

            from sync.api_client import (
                CloudAPIClient,
                CloudAPIError,
                NetworkUnavailableError,
                redact_sensitive_text,
            )

            self.reg_status.configure(
                text="Creating cloud account...",
                text_color=MUTED
            )

            self.update_idletasks()

            try:

                client = CloudAPIClient(
                    base_url=DEFAULT_API_BASE_URL,
                    allow_insecure_localhost=getattr(
                        self.sync_coordinator.auth_manager,
                        "allow_insecure_localhost",
                        False
                    )
                )

                client.register_account(
                    username=username,
                    email=email,
                    password=password,
                    confirm_password=confirm
                )

                self.reg_status.configure(
                    text="Account created! Verify your email, then sign in.",
                    text_color=GREEN
                )

                self.tabview.set("Login")

                self.login_user.delete(0, "end")
                self.login_user.insert(0, username)

                self.login_pass.delete(0, "end")

                return

            except NetworkUnavailableError:

                self.reg_status.configure(
                    text="Cannot reach cloud server. Check your internet and retry.",
                    text_color=RED
                )

                return

            except CloudAPIError as exc:

                msg = redact_sensitive_text(
                    str(exc),
                    max_len=160
                ) or "Registration failed."

                self.reg_status.configure(
                    text=msg,
                    text_color=RED
                )

                return

        # Local registration
        user_id, msg = self.db_manager.register_user(
            username,
            password
        )

        if user_id:

            self.reg_status.configure(
                text="Account created successfully! Please sign in.",
                text_color=GREEN
            )

            self.tabview.set("Login")

            self.login_user.delete(0, "end")
            self.login_user.insert(0, username)

            self.login_pass.delete(0, "end")

        else:

            self.reg_status.configure(
                text=msg,
                text_color=RED
            )
