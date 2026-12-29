
import customtkinter as ctk
from tkinter import messagebox

from modules.sync_panel import CloudSyncPanel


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


class SettingsFrame(ctk.CTkFrame):

    def __init__(
        self,
        master,
        db_manager,
        user,
        predictor,
        action_executor,
        sync_coordinator=None
    ):
        super().__init__(master, fg_color=BG)

        self.db_manager = db_manager
        self.user = user
        self.predictor = predictor
        self.action_executor = action_executor
        self.sync_coordinator = sync_coordinator

        self.sync_panel = None
        self.last_slider = None

        self.setup_ui()
        self.load_settings()

    # --------------------------------------------------
    # MAIN UI
    # --------------------------------------------------

    def setup_ui(self):

        self.scroll = ctk.CTkScrollableFrame(
            self,
            fg_color=BG,
            scrollbar_button_color=CARD_ALT,
            scrollbar_button_hover_color=PURPLE
        )

        self.scroll.pack(
            fill="both",
            expand=True,
            padx=15,
            pady=12
        )

        # Centered content container

        self.content = ctk.CTkFrame(
            self.scroll,
            fg_color="transparent"
        )

        self.content.pack(
            fill="x",
            padx=35,
            pady=8
        )

        self.content.grid_columnconfigure(
            0, weight=1, uniform="settings"
        )

        self.content.grid_columnconfigure(
            1, weight=1, uniform="settings"
        )

        # Header

        header = ctk.CTkFrame(
            self.content,
            fg_color="transparent"
        )

        header.grid(
            row=0,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(5, 18)
        )

        ctk.CTkLabel(
            header,
            text="Settings & Customization",
            font=("Segoe UI", 25, "bold"),
            text_color=TEXT
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="Personalize your gesture recognition and application preferences.",
            font=("Segoe UI", 12),
            text_color=MUTED
        ).pack(anchor="w", pady=(4, 0))

        # 01 Camera - Left

        self.camera_card = self.create_section(
            "01",
            "Camera Configuration",
            "Select your camera device.",
            row=1,
            column=0
        )

        self.entry_cam = ctk.CTkEntry(
            self.camera_card,
            placeholder_text="Camera index (0)",
            height=38,
            fg_color=BG,
            border_color=BORDER,
            text_color=TEXT,
            corner_radius=9
        )

        self.entry_cam.pack(
            fill="x",
            padx=16,
            pady=(8, 16)
        )

        # 05 Appearance - Right

        self.theme_card = self.create_section(
            "05",
            "Appearance",
            "Choose your application theme.",
            row=1,
            column=1
        )

        theme_row = ctk.CTkFrame(
            self.theme_card,
            fg_color="transparent"
        )

        theme_row.pack(
            fill="x",
            padx=16,
            pady=16
        )

        ctk.CTkLabel(
            theme_row,
            text="Application Theme",
            font=("Segoe UI", 12, "bold"),
            text_color=TEXT
        ).pack(side="left")

        self.combo_theme = ctk.CTkOptionMenu(
            theme_row,
            values=["Dark", "Light"],
            command=self._on_theme_change,
            width=115,
            height=35,
            fg_color=CARD_ALT,
            button_color=PURPLE,
            button_hover_color=PURPLE_HOVER,
            dropdown_fg_color=CARD,
            text_color=TEXT
        )

        self.combo_theme.pack(side="right")
        self.combo_theme.set("Dark")

        # 02 Recognition - Left

        self.recognition_card = self.create_section(
            "02",
            "Gesture Recognition",
            "Configure recognition accuracy and stability.",
            row=2,
            column=0
        )

        self.lbl_thresh = self.add_slider(
            self.recognition_card,
            "Confidence Threshold",
            0.75,
            0.5,
            0.95,
            self._on_thresh_change,
            value_format=lambda v: f"{v:.2f}"
        )

        self.slider_thresh = self.last_slider

        self.lbl_frames = self.add_slider(
            self.recognition_card,
            "Stability Frames",
            5,
            3,
            15,
            self._on_frames_change,
            steps=12,
            value_format=lambda v: str(int(v))
        )

        self.slider_frames = self.last_slider

        ctk.CTkLabel(
            self.recognition_card,
            text="Higher stability provides steadier recognition but may increase reaction time.",
            font=("Segoe UI", 10),
            text_color=MUTED,
            wraplength=360,
            justify="left"
        ).pack(
            anchor="w",
            padx=16,
            pady=(0, 14)
        )

        # 03 Action Behavior - Right

        self.action_card = self.create_section(
            "03",
            "Action Behavior",
            "Configure delay between triggered actions.",
            row=2,
            column=1
        )

        self.lbl_cool = self.add_slider(
            self.action_card,
            "Action Cooldown",
            1.0,
            0.2,
            3.0,
            self._on_cool_change,
            value_format=lambda v: f"{v:.1f} s"
        )

        self.slider_cool = self.last_slider

        ctk.CTkLabel(
            self.action_card,
            text="Cooldown prevents repeated actions from triggering too quickly.",
            font=("Segoe UI", 10),
            text_color=MUTED,
            wraplength=360,
            justify="left"
        ).pack(
            anchor="w",
            padx=16,
            pady=(0, 14)
        )

        # 04 Pointer Control - Full Width

        self.pointer_card = self.create_section(
            "04",
            "Pointer Control",
            "Customize cursor movement and pinch-click sensitivity.",
            row=3,
            column=0,
            columnspan=2
        )

        pointer_grid = ctk.CTkFrame(
            self.pointer_card,
            fg_color="transparent"
        )

        pointer_grid.pack(
            fill="x",
            padx=8,
            pady=(5, 10)
        )

        pointer_grid.grid_columnconfigure(
            0, weight=1
        )

        pointer_grid.grid_columnconfigure(
            1, weight=1
        )

        left_pointer = ctk.CTkFrame(
            pointer_grid,
            fg_color="transparent"
        )

        left_pointer.grid(
            row=0,
            column=0,
            sticky="ew",
            padx=5
        )

        right_pointer = ctk.CTkFrame(
            pointer_grid,
            fg_color="transparent"
        )

        right_pointer.grid(
            row=0,
            column=1,
            sticky="ew",
            padx=5
        )

        self.lbl_pointer_smooth = self.add_slider(
            left_pointer,
            "Pointer Smoothing",
            5,
            1,
            10,
            self._on_pointer_smooth_change,
            steps=9,
            value_format=lambda v: str(int(v))
        )

        self.slider_pointer_smooth = self.last_slider

        self.lbl_pointer_click = self.add_slider(
            right_pointer,
            "Pinch-Click Sensitivity",
            0.15,
            0.05,
            0.30,
            self._on_pointer_click_change,
            value_format=lambda v: f"{v:.2f}"
        )

        self.slider_pointer_click = self.last_slider

        # Save button

        save_frame = ctk.CTkFrame(
            self.content,
            fg_color="transparent"
        )

        save_frame.grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=16
        )

        self.btn_save = ctk.CTkButton(
            save_frame,
            text="Save Settings",
            command=self.save_settings,
            height=42,
            width=175,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            corner_radius=10,
            font=("Segoe UI", 13, "bold")
        )

        self.btn_save.pack(side="left")

        self.lbl_save_status = ctk.CTkLabel(
            save_frame,
            text="",
            font=("Segoe UI", 11),
            text_color=GREEN
        )

        self.lbl_save_status.pack(
            side="left",
            padx=14
        )

        # 06 Cloud Synchronization

        if self.sync_coordinator is not None:

            self.sync_card = self.create_section(
                "06",
                "Cloud Synchronization",
                "Manage your cloud account and synchronization.",
                row=5,
                column=0,
                columnspan=2
            )

            self.sync_panel = CloudSyncPanel(
                self.sync_card,
                self.user,
                self.sync_coordinator
            )

            self.sync_panel.pack(
                fill="x",
                padx=10,
                pady=10
            )

    # --------------------------------------------------
    # SECTION CREATION
    # --------------------------------------------------

    def create_section(
        self,
        number,
        title,
        description,
        row,
        column,
        columnspan=1
    ):

        wrapper = ctk.CTkFrame(
            self.content,
            fg_color=CARD,
            corner_radius=13,
            border_width=1,
            border_color=BORDER
        )

        wrapper.grid(
            row=row,
            column=column,
            columnspan=columnspan,
            padx=6,
            pady=6,
            sticky="nsew"
        )

        heading = ctk.CTkFrame(
            wrapper,
            fg_color="transparent"
        )

        heading.pack(
            fill="x",
            padx=15,
            pady=(14, 5)
        )

        ctk.CTkLabel(
            heading,
            text=number,
            width=32,
            height=29,
            fg_color=PURPLE,
            text_color="white",
            corner_radius=7,
            font=("Segoe UI", 11, "bold")
        ).pack(side="left")

        title_frame = ctk.CTkFrame(
            heading,
            fg_color="transparent"
        )

        title_frame.pack(
            side="left",
            padx=10
        )

        ctk.CTkLabel(
            title_frame,
            text=title,
            font=("Segoe UI", 14, "bold"),
            text_color=TEXT
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_frame,
            text=description,
            font=("Segoe UI", 10),
            text_color=MUTED
        ).pack(anchor="w", pady=(2, 0))

        content = ctk.CTkFrame(
            wrapper,
            fg_color="transparent"
        )

        content.pack(
            fill="x",
            padx=5,
            pady=(4, 5)
        )

        return content

    # --------------------------------------------------
    # SLIDER CREATION
    # --------------------------------------------------

    def add_slider(
        self,
        parent,
        title,
        default,
        minimum,
        maximum,
        command,
        steps=None,
        value_format=None
    ):

        if value_format is None:
            value_format = lambda v: str(v)

        row = ctk.CTkFrame(
            parent,
            fg_color="transparent"
        )

        row.pack(
            fill="x",
            padx=12,
            pady=(8, 0)
        )

        label = ctk.CTkLabel(
            row,
            text=f"{title}: {value_format(default)}",
            font=("Segoe UI", 11, "bold"),
            text_color=TEXT
        )

        label.pack(anchor="w")

        slider_args = {
            "master": parent,
            "from_": minimum,
            "to": maximum,
            "command": command,
            "progress_color": PURPLE,
            "button_color": PURPLE,
            "button_hover_color": PURPLE_HOVER
        }

        if steps is not None:
            slider_args["number_of_steps"] = steps

        slider = ctk.CTkSlider(**slider_args)

        slider.set(default)

        slider.pack(
            fill="x",
            padx=16,
            pady=(5, 9)
        )

        self.last_slider = slider

        return label

    # --------------------------------------------------
    # SLIDER CALLBACKS
    # --------------------------------------------------

    def _on_thresh_change(self, val):
        self.lbl_thresh.configure(
            text=f"Confidence Threshold: {val:.2f}"
        )

    def _on_cool_change(self, val):
        self.lbl_cool.configure(
            text=f"Action Cooldown: {val:.1f} s"
        )

    def _on_frames_change(self, val):
        self.lbl_frames.configure(
            text=f"Stability Frames: {int(val)}"
        )

    def _on_pointer_smooth_change(self, val):
        self.lbl_pointer_smooth.configure(
            text=f"Pointer Smoothing: {int(val)}"
        )

    def _on_pointer_click_change(self, val):
        self.lbl_pointer_click.configure(
            text=f"Pinch-Click Sensitivity: {val:.2f}"
        )

    def _on_theme_change(self, theme):
        ctk.set_appearance_mode(theme)

    # --------------------------------------------------
    # LOAD SETTINGS
    # --------------------------------------------------

    def load_settings(self):

        try:

            settings = self.db_manager.get_settings(
                self.user["id"]
            )

            if not settings:
                self.entry_cam.insert(0, "0")
                return

            camera_id = settings.get("camera_id", 0)
            thresh = settings.get("prediction_threshold", 0.75)
            cool = settings.get("cooldown_sec", 1.0)
            frames = settings.get("stability_frames", 5)
            pointer_smooth = settings.get("pointer_smoothening", 5)
            pointer_click = settings.get("pointer_click_threshold", 0.15)
            theme = settings.get("theme", "Dark")

            self.entry_cam.delete(0, "end")
            self.entry_cam.insert(0, str(camera_id))

            self.slider_thresh.set(thresh)
            self._on_thresh_change(thresh)

            self.slider_cool.set(cool)
            self._on_cool_change(cool)

            self.slider_frames.set(frames)
            self._on_frames_change(frames)

            self.slider_pointer_smooth.set(pointer_smooth)
            self._on_pointer_smooth_change(pointer_smooth)

            self.slider_pointer_click.set(pointer_click)
            self._on_pointer_click_change(pointer_click)

            if theme not in ["Dark", "Light"]:
                theme = "Dark"

            self.combo_theme.set(theme)
            ctk.set_appearance_mode(theme)

            self.apply_live_settings(
                thresh,
                cool,
                frames,
                pointer_smooth,
                pointer_click
            )

        except Exception as e:

            messagebox.showerror(
                "Settings Error",
                f"Unable to load settings:\n{e}"
            )

    # --------------------------------------------------
    # APPLY LIVE SETTINGS
    # --------------------------------------------------

    def apply_live_settings(
        self,
        thresh,
        cool,
        frames,
        pointer_smooth,
        pointer_click
    ):

        if self.predictor is not None:

            self.predictor.set_confidence_threshold(thresh)
            self.predictor.set_action_cooldown(cool)
            self.predictor.set_window_size(frames)

            if getattr(self.predictor, "cursor_controller", None):
                self.predictor.cursor_controller.configure(
                    smoothening=pointer_smooth,
                    click_threshold=pointer_click
                )

        if self.action_executor is not None:
            self.action_executor.set_cooldown(cool)

    # --------------------------------------------------
    # SAVE SETTINGS
    # --------------------------------------------------

    def save_settings(self):

        try:

            cam_text = self.entry_cam.get().strip()

            cam_id = int(cam_text) if cam_text else 0

            if cam_id < 0:
                raise ValueError(
                    "Camera index cannot be negative."
                )

            thresh = float(self.slider_thresh.get())
            cool = float(self.slider_cool.get())
            frames = int(self.slider_frames.get())
            pointer_smooth = int(self.slider_pointer_smooth.get())
            pointer_click = float(self.slider_pointer_click.get())
            theme = self.combo_theme.get()

            self.db_manager.update_settings(
                self.user["id"],
                camera_id=cam_id,
                prediction_threshold=thresh,
                cooldown_sec=cool,
                stability_frames=frames,
                pointer_smoothening=pointer_smooth,
                pointer_click_threshold=pointer_click,
                theme=theme
            )

            self.apply_live_settings(
                thresh,
                cool,
                frames,
                pointer_smooth,
                pointer_click
            )

            ctk.set_appearance_mode(theme)

            if hasattr(self.db_manager, "save_user_settings"):
                self.db_manager.save_user_settings(
                    self.user["id"],
                    {
                        "camera_id": cam_id,
                        "prediction_threshold": thresh,
                        "cooldown_sec": cool,
                        "stability_frames": frames,
                        "pointer_smoothening": pointer_smooth,
                        "pointer_click_threshold": pointer_click,
                        "theme": theme,
                    },
                    enqueue_sync=True,
                )
            if hasattr(self.db_manager, "log_event"):
                self.db_manager.log_event(
                    self.user["id"],
                    "INFO",
                    f"Updated recognition settings (threshold={thresh:.2f}, theme={theme})",
                )
            if getattr(self, "sync_coordinator", None) is not None:
                self.sync_coordinator.trigger_manual_sync()

            self.lbl_save_status.configure(
                text="Settings saved successfully!",
                text_color=GREEN
            )

            messagebox.showinfo(
                "Success",
                "Your settings have been saved successfully."
            )

        except ValueError as e:

            messagebox.showwarning(
                "Invalid Input",
                str(e)
            )

        except Exception as e:

            self.lbl_save_status.configure(
                text="Unable to save settings.",
                text_color=RED
            )

            messagebox.showerror(
                "Save Error",
                f"Unable to save settings:\n{e}"
            )
