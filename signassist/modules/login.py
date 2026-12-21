import customtkinter as ctk


class LoginFrame(ctk.CTkFrame):
    """
    Modern CustomTkinter Login & User Registration Screen.
    """
    def __init__(self, master, db_manager, on_login_success):
        super().__init__(master)
        self.db_manager = db_manager
        self.on_login_success = on_login_success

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
        # Username Entry
        self.login_user = ctk.CTkEntry(self.tab_login, placeholder_text="Username", width=280)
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
        username = self.login_user.get().strip()
        password = self.login_pass.get().strip()

        if not username or not password:
            self.login_status.configure(text="Please fill in all fields.")
            return

        user = self.db_manager.authenticate_user(username, password)
        if user:
            self.login_status.configure(text="Success!", text_color="green")
            self.on_login_success(user)
        else:
            self.login_status.configure(text="Invalid credentials.", text_color="red")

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
