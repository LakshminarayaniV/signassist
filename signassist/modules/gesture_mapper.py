import customtkinter as ctk


class GestureMapperFrame(ctk.CTkFrame):
    """
    Gesture-to-Action Mapping module allowing users to bind custom gestures
    to mouse, keyboard, browser, system apps, media, power, and (NEW) cursor
    pointer-control operations.
    """
    ACTIONS_CONFIG = {
        "Mouse": ["Left Click", "Right Click", "Double Click", "Drag", "Scroll Up", "Scroll Down"],
        "Keyboard": ["Copy", "Paste", "Undo", "Redo", "Select All", "Alt Tab"],
        "Browser": ["New Tab", "Close Tab", "Refresh", "Back", "Forward"],
        "Applications": ["Chrome", "VS Code", "Calculator", "Explorer", "Spotify", "Zoom", "Teams", "Discord", "Custom EXE"],
        "System": ["Volume Up", "Volume Down", "Mute", "Brightness Up", "Brightness Down", "Screenshot", "Lock Screen", "Sleep"],
        "Media": ["Play Pause", "Next", "Previous"],
        # NEW: lets a trained gesture toggle the real-mouse pointer-control
        # feature hands-free, instead of only via the Dashboard button.
        "Cursor": ["Toggle Pointer Mode"],
    }

    def __init__(self, master, db_manager, user, predictor, sync_coordinator=None):
        super().__init__(master)
        self.db_manager = db_manager
        self.user = user
        self.predictor = predictor
        self.sync_coordinator = sync_coordinator

        self.setup_ui()
        self.load_mappings()

    def setup_ui(self):
        # Header & Binding Toolbar
        self.form = ctk.CTkFrame(self, corner_radius=10)
        self.form.pack(fill="x", padx=15, pady=15)

        ctk.CTkLabel(self.form, text="Gesture-to-Action Mapper", font=ctk.CTkFont(size=20, weight="bold")).pack(side="top", anchor="w", padx=15, pady=10)

        # Select Gesture Dropdown
        self.combo_gesture = ctk.CTkOptionMenu(self.form, values=["Loading..."])
        self.combo_gesture.pack(side="left", padx=10, pady=10)

        # Select Category Dropdown
        self.combo_category = ctk.CTkOptionMenu(
            self.form, values=list(self.ACTIONS_CONFIG.keys()), command=self._on_category_change
        )
        self.combo_category.pack(side="left", padx=10, pady=10)

        # Select Action Dropdown
        self.combo_action = ctk.CTkOptionMenu(self.form, values=self.ACTIONS_CONFIG["Mouse"])
        self.combo_action.pack(side="left", padx=10, pady=10)

        # Save Mapping Button
        self.btn_save = ctk.CTkButton(self.form, text="Save Mapping", command=self.save_mapping, fg_color="green")
        self.btn_save.pack(side="left", padx=10, pady=10)

        # Status label for validation feedback
        self.lbl_status = ctk.CTkLabel(self.form, text="", text_color="red")
        self.lbl_status.pack(side="left", padx=10)

        # Mappings Scrollable Table
        self.scroll_table = ctk.CTkScrollableFrame(self, label_text="Active Mappings")
        self.scroll_table.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    def refresh_gestures(self):
        gestures = self.db_manager.get_user_gestures(self.user['id'])
        names = [g['name'] for g in gestures] if gestures else []
        if not names:
            names = ["No Gestures"]
        self.combo_gesture.configure(values=names)
        self.combo_gesture.set(names[0])

    def _on_category_change(self, cat):
        actions = self.ACTIONS_CONFIG.get(cat, [])
        self.combo_action.configure(values=actions)
        if actions:
            self.combo_action.set(actions[0])

    def save_mapping(self):
        self.lbl_status.configure(text="")
        gesture_name = self.combo_gesture.get()

        if gesture_name == "No Gestures":
            self.lbl_status.configure(text="Register a gesture first!")
            return

        category = self.combo_category.get()
        action_name = self.combo_action.get()

        gestures = self.db_manager.get_user_gestures(self.user['id'])
        target_gid = None
        for g in gestures:
            if g['name'] == gesture_name:
                target_gid = g['id']
                break

        if target_gid:
            saved = self.db_manager.save_action_mapping(self.user['id'], target_gid, category, action_name)
            if saved:
                if self.predictor is not None:
                    self.predictor.refresh_mappings()
                self.load_mappings()
                self.lbl_status.configure(text="Mapping saved.", text_color="#2fa572")
                if self.sync_coordinator is not None:
                    self.sync_coordinator.trigger_manual_sync()
            else:
                self.lbl_status.configure(text="Could not save action mapping.", text_color="red")
        else:
            self.lbl_status.configure(text="Could not find selected gesture.", text_color="red")

    def load_mappings(self):
        self.refresh_gestures()
        for widget in self.scroll_table.winfo_children():
            widget.destroy()

        mappings = self.db_manager.get_action_mappings(self.user['id'])
        if not mappings:
            ctk.CTkLabel(self.scroll_table, text="No action mappings configured yet.").pack(pady=20)
            return

        for m in mappings:
            row = ctk.CTkFrame(self.scroll_table, corner_radius=8)
            row.pack(fill="x", padx=10, pady=5)

            lbl = ctk.CTkLabel(
                row,
                text=f"Gesture: '{m['gesture_name']}' \u2794 Action: [{m['category'].upper()}] {m['action_name']}",
                font=ctk.CTkFont(size=14, weight="bold")
            )
            lbl.pack(side="left", padx=15, pady=10)
