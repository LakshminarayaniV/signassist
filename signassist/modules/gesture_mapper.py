
import os
import customtkinter as ctk
from PIL import Image


class GestureMapperFrame(ctk.CTkFrame):

    BG = "#0B1020"
    CARD = "#151D32"
    CARD_HOVER = "#1C2842"
    PURPLE = "#8B5CF6"
    PURPLE_HOVER = "#7C3AED"
    TEXT = "#F1F5F9"
    MUTED = "#94A3B8"
    GREEN = "#22C55E"
    RED = "#EF4444"

    ACTIONS_CONFIG = {
        "Mouse": [
            "Left Click", "Right Click", "Double Click",
            "Drag", "Scroll Up", "Scroll Down"
        ],
        "Keyboard": [
            "Copy", "Paste", "Undo", "Redo",
            "Select All", "Alt Tab"
        ],
        "Browser": [
            "New Tab", "Close Tab", "Refresh",
            "Back", "Forward"
        ],
        "Applications": [
            "Chrome", "VS Code", "Calculator",
            "Explorer", "Spotify", "Zoom",
            "Teams", "Discord", "Custom EXE"
        ],
        "System": [
            "Volume Up", "Volume Down", "Mute",
            "Brightness Up", "Brightness Down",
            "Screenshot", "Lock Screen", "Sleep"
        ],
        "Media": [
            "Play Pause", "Next", "Previous"
        ],
        "Cursor": [
            "Toggle Pointer Mode"
        ],
    }

    def __init__(
        self,
        master,
        db_manager,
        user,
        predictor,
        sync_coordinator=None
    ):

        super().__init__(
            master,
            fg_color=self.BG,
            corner_radius=0
        )

        self.db_manager = db_manager
        self.user = user
        self.predictor = predictor
        self.sync_coordinator = sync_coordinator

        self.mapping_data = []
        self.gestures = []

        self.search_var = ctk.StringVar(value="")

        # Same folder used by Gesture Registration
        self.gesture_images_dir = os.path.join(
            os.getcwd(),
            "gesture_images"
        )

        # Keep image references to prevent garbage collection
        self.gesture_image_refs = []

        self.selected_image_ref = None

        self.setup_ui()
        self.load_mappings()

    # ============================================================
    # IMAGE FUNCTIONS
    # ============================================================

    def load_gesture_image(self, gesture_id, size=(85, 85)):

        image_path = os.path.join(
            self.gesture_images_dir,
            f"{gesture_id}.jpg"
        )

        if not os.path.exists(image_path):
            return None

        try:

            image = Image.open(image_path).convert("RGB")

            return ctk.CTkImage(
                light_image=image,
                dark_image=image,
                size=size
            )

        except Exception as e:

            print(
                f"[GESTURE IMAGE] Unable to load {image_path}: {e}"
            )

            return None

    def get_gesture_id_by_name(self, gesture_name):

        for gesture in self.gestures:

            if gesture.get("name") == gesture_name:
                return gesture.get("id")

        return None

    def get_gesture_id_from_mapping(self, mapping):

        gesture_name = mapping.get("gesture_name")

        return self.get_gesture_id_by_name(gesture_name)

    def update_selected_gesture_preview(self, gesture_name=None):

        if not hasattr(self, "selected_preview_frame"):
            return

        for widget in self.selected_preview_frame.winfo_children():
            widget.destroy()

        self.selected_image_ref = None

        if gesture_name is None:
            gesture_name = self.combo_gesture.get()

        gesture_id = self.get_gesture_id_by_name(gesture_name)

        if gesture_id is None:

            ctk.CTkLabel(
                self.selected_preview_frame,
                text="No gesture preview available",
                text_color=self.MUTED,
                font=ctk.CTkFont(size=11)
            ).pack(expand=True)

            return

        image = self.load_gesture_image(
            gesture_id,
            size=(100, 100)
        )

        if image is None:

            ctk.CTkLabel(
                self.selected_preview_frame,
                text="No Preview",
                text_color=self.MUTED,
                font=ctk.CTkFont(size=11)
            ).pack(expand=True)

            return

        self.selected_image_ref = image

        ctk.CTkLabel(
            self.selected_preview_frame,
            text="",
            image=image
        ).pack(
            expand=True,
            padx=5,
            pady=5
        )

    # ============================================================
    # MAIN UI
    # ============================================================

    def setup_ui(self):

        self.main_frame = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )

        self.main_frame.pack(
            fill="both",
            expand=True,
            padx=25,
            pady=20
        )

        # Header

        header = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        header.pack(fill="x", pady=(0, 20))

        title_section = ctk.CTkFrame(
            header,
            fg_color="transparent"
        )

        title_section.pack(side="left")

        ctk.CTkLabel(
            title_section,
            text="Gesture-to-Action Mapper",
            font=ctk.CTkFont(size=27, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_section,
            text="Connect your hand gestures with everyday computer actions",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        ).pack(anchor="w", pady=(5, 0))

        ctk.CTkButton(
            header,
            text="↻ Refresh",
            width=100,
            height=36,
            fg_color=self.CARD,
            hover_color=self.CARD_HOVER,
            text_color=self.TEXT,
            command=self.load_mappings
        ).pack(side="right", pady=5)

        # Statistics

        stats = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        stats.pack(fill="x", pady=(0, 20))

        self.total_mappings_label = self.create_stat_card(
            stats,
            "ACTIVE MAPPINGS",
            "0",
            "Configured actions"
        )

        self.total_gestures_label = self.create_stat_card(
            stats,
            "AVAILABLE GESTURES",
            "0",
            "Registered gestures"
        )

        self.total_categories_label = self.create_stat_card(
            stats,
            "ACTION CATEGORIES",
            "7",
            "Available categories"
        )

        # Mapping Configuration

        self.form = ctk.CTkFrame(
            self.main_frame,
            fg_color=self.CARD,
            corner_radius=14
        )

        self.form.pack(fill="x", pady=(0, 20))

        ctk.CTkLabel(
            self.form,
            text="Create New Mapping",
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w", padx=20, pady=(18, 4))

        ctk.CTkLabel(
            self.form,
            text="Choose a registered gesture and assign an action to it.",
            font=ctk.CTkFont(size=11),
            text_color=self.MUTED
        ).pack(anchor="w", padx=20, pady=(0, 18))

        # Selection fields

        fields = ctk.CTkFrame(
            self.form,
            fg_color="transparent"
        )

        fields.pack(
            fill="x",
            padx=20,
            pady=(0, 15)
        )

        fields.grid_columnconfigure(
            (0, 1, 2),
            weight=1
        )

        # Gesture Selection

        gesture_box = self.create_field(
            fields,
            "01  SELECT GESTURE",
            0
        )

        self.combo_gesture = ctk.CTkOptionMenu(
            gesture_box,
            values=["Loading..."],
            height=40,
            fg_color="#273653",
            button_color=self.PURPLE,
            button_hover_color=self.PURPLE_HOVER,
            dropdown_fg_color=self.CARD,
            text_color=self.TEXT,
            command=self.update_selected_gesture_preview
        )

        self.combo_gesture.pack(
            fill="x",
            pady=(8, 0)
        )

        # Selected gesture image preview

        self.selected_preview_frame = ctk.CTkFrame(
            gesture_box,
            width=115,
            height=115,
            fg_color="#080D19",
            corner_radius=10
        )

        self.selected_preview_frame.pack(
            anchor="w",
            pady=(12, 5)
        )

        self.selected_preview_frame.pack_propagate(False)

        ctk.CTkLabel(
            gesture_box,
            text="Gesture Preview",
            font=ctk.CTkFont(size=10),
            text_color=self.MUTED
        ).pack(anchor="w")

        # Category Selection

        category_box = self.create_field(
            fields,
            "02  SELECT CATEGORY",
            1
        )

        self.combo_category = ctk.CTkOptionMenu(
            category_box,
            values=list(self.ACTIONS_CONFIG.keys()),
            height=40,
            fg_color="#273653",
            button_color=self.PURPLE,
            button_hover_color=self.PURPLE_HOVER,
            dropdown_fg_color=self.CARD,
            text_color=self.TEXT,
            command=self._on_category_change
        )

        self.combo_category.pack(
            fill="x",
            pady=(8, 0)
        )

        self.combo_category.set("Mouse")

        # Action Selection

        action_box = self.create_field(
            fields,
            "03  SELECT ACTION",
            2
        )

        self.combo_action = ctk.CTkOptionMenu(
            action_box,
            values=self.ACTIONS_CONFIG["Mouse"],
            height=40,
            fg_color="#273653",
            button_color=self.PURPLE,
            button_hover_color=self.PURPLE_HOVER,
            dropdown_fg_color=self.CARD,
            text_color=self.TEXT
        )

        self.combo_action.pack(
            fill="x",
            pady=(8, 0)
        )

        # Save Section

        save_section = ctk.CTkFrame(
            self.form,
            fg_color="transparent"
        )

        save_section.pack(
            fill="x",
            padx=20,
            pady=(0, 18)
        )

        self.lbl_status = ctk.CTkLabel(
            save_section,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=self.GREEN
        )

        self.lbl_status.pack(side="left")

        self.btn_save = ctk.CTkButton(
            save_section,
            text="✓  Save Mapping",
            width=155,
            height=40,
            corner_radius=8,
            fg_color=self.PURPLE,
            hover_color=self.PURPLE_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.save_mapping
        )

        self.btn_save.pack(side="right")

        # Active Mappings Header

        list_header = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        list_header.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            list_header,
            text="Active Mappings",
            font=ctk.CTkFont(size=19, weight="bold"),
            text_color=self.TEXT
        ).pack(side="left")

        self.result_label = ctk.CTkLabel(
            list_header,
            text="0 mappings",
            font=ctk.CTkFont(size=11),
            text_color=self.MUTED
        )

        self.result_label.pack(side="right")

        # Search

        self.search_entry = ctk.CTkEntry(
            self.main_frame,
            textvariable=self.search_var,
            placeholder_text="Search by gesture, category or action...",
            height=40,
            fg_color=self.CARD,
            border_color="#334155",
            text_color=self.TEXT,
            placeholder_text_color=self.MUTED
        )

        self.search_entry.pack(
            fill="x",
            pady=(0, 12)
        )

        self.search_var.trace_add(
            "write",
            lambda *args: self.display_mappings()
        )

        # Mapping List

        self.scroll_table = ctk.CTkScrollableFrame(
            self.main_frame,
            fg_color="transparent",
            corner_radius=10
        )

        self.scroll_table.pack(
            fill="both",
            expand=True
        )

    # ============================================================
    # STATISTICS
    # ============================================================

    def create_stat_card(self, parent, title, value, subtitle):

        card = ctk.CTkFrame(
            parent,
            fg_color=self.CARD,
            corner_radius=12
        )

        card.pack(
            side="left",
            fill="both",
            expand=True,
            padx=(0, 10)
        )

        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        ).pack(anchor="w", padx=16, pady=(14, 2))

        value_label = ctk.CTkLabel(
            card,
            text=value,
            font=ctk.CTkFont(size=26, weight="bold"),
            text_color=self.PURPLE
        )

        value_label.pack(anchor="w", padx=16)

        ctk.CTkLabel(
            card,
            text=subtitle,
            font=ctk.CTkFont(size=10),
            text_color=self.MUTED
        ).pack(anchor="w", padx=16, pady=(0, 14))

        return value_label

    # ============================================================
    # FORM FIELD
    # ============================================================

    def create_field(self, parent, title, column):

        frame = ctk.CTkFrame(
            parent,
            fg_color="transparent"
        )

        frame.grid(
            row=0,
            column=column,
            sticky="nsew",
            padx=(0, 12)
        )

        ctk.CTkLabel(
            frame,
            text=title,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        ).pack(anchor="w")

        return frame

    # ============================================================
    # REFRESH GESTURES
    # ============================================================

    def refresh_gestures(self):

        gestures = self.db_manager.get_user_gestures(
            self.user["id"]
        )

        self.gestures = gestures or []

        names = [
            g["name"] for g in self.gestures
        ]

        if not names:
            names = ["No Gestures"]

        current = self.combo_gesture.get()

        self.combo_gesture.configure(
            values=names
        )

        if current in names:
            self.combo_gesture.set(current)
        else:
            self.combo_gesture.set(names[0])

        self.total_gestures_label.configure(
            text=str(len(self.gestures))
        )

        self.update_selected_gesture_preview(
            self.combo_gesture.get()
        )

    # ============================================================
    # CATEGORY CHANGE
    # ============================================================

    def _on_category_change(self, category):

        actions = self.ACTIONS_CONFIG.get(
            category,
            []
        )

        self.combo_action.configure(
            values=actions
        )

        if actions:
            self.combo_action.set(actions[0])

    # ============================================================
    # SAVE MAPPING
    # ============================================================

    def save_mapping(self):

        self.lbl_status.configure(text="")

        gesture_name = self.combo_gesture.get()

        if gesture_name == "No Gestures":

            self.lbl_status.configure(
                text="Register a gesture first!",
                text_color=self.RED
            )

            return

        category = self.combo_category.get()
        action_name = self.combo_action.get()

        target_gid = None

        for gesture in self.gestures:

            if gesture["name"] == gesture_name:
                target_gid = gesture["id"]
                break

        if target_gid is None:

            self.lbl_status.configure(
                text="Could not find selected gesture.",
                text_color=self.RED
            )

            return

        try:

            saved = self.db_manager.save_action_mapping(
                self.user["id"],
                target_gid,
                category,
                action_name
            )

            if saved:

                if self.predictor is not None:
                    self.predictor.refresh_mappings()

                self.load_mappings()

                self.lbl_status.configure(
                    text="✓ Mapping saved successfully!",
                    text_color=self.GREEN
                )

                if self.sync_coordinator is not None:
                    self.sync_coordinator.trigger_manual_sync()

            else:

                self.lbl_status.configure(
                    text="Could not save action mapping.",
                    text_color=self.RED
                )

        except Exception as e:

            self.lbl_status.configure(
                text=f"Error: {e}",
                text_color=self.RED
            )

    # ============================================================
    # LOAD MAPPINGS
    # ============================================================

    def load_mappings(self):

        for widget in self.scroll_table.winfo_children():
            widget.destroy()

        self.gesture_image_refs.clear()

        try:

            self.refresh_gestures()

            self.mapping_data = (
                self.db_manager.get_action_mappings(
                    self.user["id"]
                ) or []
            )

            self.total_mappings_label.configure(
                text=str(len(self.mapping_data))
            )

            self.display_mappings()

        except Exception as e:

            ctk.CTkLabel(
                self.scroll_table,
                text=f"Unable to load mappings: {e}",
                text_color=self.RED
            ).pack(pady=20)

    # ============================================================
    # DISPLAY MAPPINGS
    # ============================================================

    def display_mappings(self):

        for widget in self.scroll_table.winfo_children():
            widget.destroy()

        self.gesture_image_refs.clear()

        search = self.search_var.get().strip().lower()

        filtered = [
            mapping
            for mapping in self.mapping_data
            if search in str(mapping.get("gesture_name", "")).lower()
            or search in str(mapping.get("category", "")).lower()
            or search in str(mapping.get("action_name", "")).lower()
        ]

        self.result_label.configure(
            text=f"{len(filtered)} mappings"
        )

        if not filtered:

            text = (
                "No matching mappings found."
                if search
                else "No action mappings configured yet.\nCreate your first mapping above."
            )

            ctk.CTkLabel(
                self.scroll_table,
                text=text,
                font=ctk.CTkFont(size=14),
                text_color=self.MUTED,
                justify="center"
            ).pack(pady=50)

            return

        for mapping in filtered:
            self.create_mapping_card(mapping)

    # ============================================================
    # MAPPING CARD WITH IMAGE
    # ============================================================

    def create_mapping_card(self, mapping):

        row = ctk.CTkFrame(
            self.scroll_table,
            fg_color=self.CARD,
            corner_radius=12,
            border_width=1,
            border_color="#26334D"
        )

        row.pack(
            fill="x",
            padx=3,
            pady=6
        )

        # Gesture Preview Image

        image_frame = ctk.CTkFrame(
            row,
            width=100,
            height=100,
            fg_color="#080D19",
            corner_radius=10
        )

        image_frame.pack(
            side="left",
            padx=(14, 5),
            pady=12
        )

        image_frame.pack_propagate(False)

        gesture_id = self.get_gesture_id_from_mapping(
            mapping
        )

        gesture_image = None

        if gesture_id is not None:

            gesture_image = self.load_gesture_image(
                gesture_id,
                size=(85, 85)
            )

        if gesture_image:

            self.gesture_image_refs.append(gesture_image)

            ctk.CTkLabel(
                image_frame,
                text="",
                image=gesture_image
            ).pack(
                fill="both",
                expand=True,
                padx=5,
                pady=5
            )

        else:

            ctk.CTkLabel(
                image_frame,
                text="No Preview",
                font=ctk.CTkFont(size=10),
                text_color=self.MUTED
            ).pack(expand=True)

        # Gesture Information

        info = ctk.CTkFrame(
            row,
            fg_color="transparent"
        )

        info.pack(
            side="left",
            fill="both",
            expand=True,
            padx=16,
            pady=13
        )

        ctk.CTkLabel(
            info,
            text=mapping.get(
                "gesture_name",
                "Unknown Gesture"
            ),
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w")

        details = ctk.CTkFrame(
            info,
            fg_color="transparent"
        )

        details.pack(
            anchor="w",
            pady=(6, 0)
        )

        category = mapping.get(
            "category",
            "Unknown"
        )

        action = mapping.get(
            "action_name",
            "Unknown"
        )

        ctk.CTkLabel(
            details,
            text=category.upper(),
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.PURPLE
        ).pack(
            side="left",
            padx=(0, 12)
        )

        ctk.CTkLabel(
            details,
            text=f"→  {action}",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        ).pack(side="left")

        # Status Indicator

        ctk.CTkLabel(
            row,
            text="● ACTIVE",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.GREEN
        ).pack(
            side="right",
            padx=18
        )
