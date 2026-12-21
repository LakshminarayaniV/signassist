import customtkinter as ctk

from modules.sync_panel import CloudSyncPanel


class SettingsFrame(ctk.CTkFrame):
    """
    Settings & Customization module managing camera selection, prediction thresholds,
    cooldown values, multi-frame stability window (NEW, user-configurable), pointer
    control tuning (NEW), appearance themes, auto-start, and minimal Cloud Sync controls.
    """
    def __init__(self, master, db_manager, user, predictor, action_executor, sync_coordinator=None):
        super().__init__(master)
        self.db_manager = db_manager
        self.user = user
        self.predictor = predictor
        self.action_executor = action_executor
        self.sync_coordinator = sync_coordinator
        self.sync_panel = None

        self.setup_ui()
        self.load_settings()

    def setup_ui(self):
        self.scroll = ctk.CTkScrollableFrame(self, label_text="Application & Safety Settings")
        self.scroll.pack(fill="both", expand=True, padx=15, pady=15)

        # 1. Camera ID
        ctk.CTkLabel(self.scroll, text="Camera Source Index:").pack(anchor="w", padx=20, pady=(10, 0))
        self.entry_cam = ctk.CTkEntry(self.scroll, placeholder_text="0", width=280)
        self.entry_cam.pack(anchor="w", padx=20, pady=5)

        # 2. Prediction Confidence Threshold
        self.lbl_thresh = ctk.CTkLabel(self.scroll, text="Prediction Confidence Threshold: 0.75")
        self.lbl_thresh.pack(anchor="w", padx=20, pady=(10, 0))
        self.slider_thresh = ctk.CTkSlider(self.scroll, from_=0.5, to=0.95, command=self._on_thresh_change)
        self.slider_thresh.set(0.75)
        self.slider_thresh.pack(anchor="w", padx=20, pady=5)

        # 3. Action Cooldown (Seconds)
        self.lbl_cool = ctk.CTkLabel(self.scroll, text="Action Cooldown: 1.0 s")
        self.lbl_cool.pack(anchor="w", padx=20, pady=(10, 0))
        self.slider_cool = ctk.CTkSlider(self.scroll, from_=0.2, to=3.0, command=self._on_cool_change)
        self.slider_cool.set(1.0)
        self.slider_cool.pack(anchor="w", padx=20, pady=5)

        # 4. NEW: Multi-frame stability window (fixes "only single frame captured")
        self.lbl_frames = ctk.CTkLabel(
            self.scroll, text="Gesture Stability Frames: 5  (higher = steadier but slower to react)"
        )
        self.lbl_frames.pack(anchor="w", padx=20, pady=(10, 0))
        self.slider_frames = ctk.CTkSlider(
            self.scroll, from_=3, to=15, number_of_steps=12, command=self._on_frames_change
        )
        self.slider_frames.set(5)
        self.slider_frames.pack(anchor="w", padx=20, pady=5)

        # 5. NEW: Pointer smoothing
        self.lbl_pointer_smooth = ctk.CTkLabel(self.scroll, text="Pointer Smoothing: 5  (higher = smoother but laggier cursor)")
        self.lbl_pointer_smooth.pack(anchor="w", padx=20, pady=(10, 0))
        self.slider_pointer_smooth = ctk.CTkSlider(
            self.scroll, from_=1, to=10, number_of_steps=9, command=self._on_pointer_smooth_change
        )
        self.slider_pointer_smooth.set(5)
        self.slider_pointer_smooth.pack(anchor="w", padx=20, pady=5)

        # 6. NEW: Pointer click (pinch) sensitivity
        self.lbl_pointer_click = ctk.CTkLabel(self.scroll, text="Pinch-Click Sensitivity: 0.15")
        self.lbl_pointer_click.pack(anchor="w", padx=20, pady=(10, 0))
        self.slider_pointer_click = ctk.CTkSlider(
            self.scroll, from_=0.05, to=0.30, command=self._on_pointer_click_change
        )
        self.slider_pointer_click.set(0.15)
        self.slider_pointer_click.pack(anchor="w", padx=20, pady=5)

        # 7. Theme
        ctk.CTkLabel(self.scroll, text="Appearance Theme:").pack(anchor="w", padx=20, pady=(10, 0))
        self.combo_theme = ctk.CTkOptionMenu(
            self.scroll, values=["Dark", "Light"], command=self._on_theme_change
        )
        self.combo_theme.pack(anchor="w", padx=20, pady=5)

        # Save Button
        self.btn_save = ctk.CTkButton(self.scroll, text="Save Settings", command=self.save_settings, fg_color="green")
        self.btn_save.pack(anchor="w", padx=20, pady=25)

        if self.sync_coordinator is not None:
            self.sync_panel = CloudSyncPanel(self.scroll, self.user, self.sync_coordinator)
            self.sync_panel.pack(fill="x", padx=20, pady=(0, 20))

    def _on_thresh_change(self, val):
        self.lbl_thresh.configure(text=f"Prediction Confidence Threshold: {val:.2f}")

    def _on_cool_change(self, val):
        self.lbl_cool.configure(text=f"Action Cooldown: {val:.1f} s")

    def _on_frames_change(self, val):
        self.lbl_frames.configure(
            text=f"Gesture Stability Frames: {int(val)}  (higher = steadier but slower to react)"
        )

    def _on_pointer_smooth_change(self, val):
        self.lbl_pointer_smooth.configure(
            text=f"Pointer Smoothing: {int(val)}  (higher = smoother but laggier cursor)"
        )

    def _on_pointer_click_change(self, val):
        self.lbl_pointer_click.configure(text=f"Pinch-Click Sensitivity: {val:.2f}")

    def _on_theme_change(self, theme):
        ctk.set_appearance_mode(theme)

    def load_settings(self):
        settings = self.db_manager.get_settings(self.user['id'])
        if settings:
            self.entry_cam.insert(0, str(settings.get('camera_id', 0)))
            self.slider_thresh.set(settings.get('prediction_threshold', 0.75))
            self._on_thresh_change(settings.get('prediction_threshold', 0.75))
            self.slider_cool.set(settings.get('cooldown_sec', 1.0))
            self._on_cool_change(settings.get('cooldown_sec', 1.0))
            self.slider_frames.set(settings.get('stability_frames', 5))
            self._on_frames_change(settings.get('stability_frames', 5))
            self.slider_pointer_smooth.set(settings.get('pointer_smoothening', 5))
            self._on_pointer_smooth_change(settings.get('pointer_smoothening', 5))
            self.slider_pointer_click.set(settings.get('pointer_click_threshold', 0.15))
            self._on_pointer_click_change(settings.get('pointer_click_threshold', 0.15))
            theme = settings.get('theme', 'Dark')
            self.combo_theme.set(theme)
            ctk.set_appearance_mode(theme)

            # Apply immediately to the live predictor / cursor controller
            self.predictor.set_confidence_threshold(settings.get('prediction_threshold', 0.75))
            self.predictor.set_action_cooldown(settings.get('cooldown_sec', 1.0))
            self.predictor.set_window_size(settings.get('stability_frames', 5))
            self.predictor.cursor_controller.configure(
                smoothening=settings.get('pointer_smoothening', 5),
                click_threshold=settings.get('pointer_click_threshold', 0.15),
            )
            self.action_executor.set_cooldown(settings.get('cooldown_sec', 1.0))

    def save_settings(self):
        cam_id = int(self.entry_cam.get() or 0)
        thresh = float(self.slider_thresh.get())
        cool = float(self.slider_cool.get())
        frames = int(self.slider_frames.get())
        pointer_smooth = int(self.slider_pointer_smooth.get())
        pointer_click = float(self.slider_pointer_click.get())
        theme = self.combo_theme.get()

        self.db_manager.update_settings(
            self.user['id'],
            camera_id=cam_id,
            prediction_threshold=thresh,
            cooldown_sec=cool,
            stability_frames=frames,
            pointer_smoothening=pointer_smooth,
            pointer_click_threshold=pointer_click,
            theme=theme
        )

        # Apply live to the running predictor / executor / cursor controller
        self.predictor.set_confidence_threshold(thresh)
        self.predictor.set_action_cooldown(cool)
        self.predictor.set_window_size(frames)
        self.predictor.cursor_controller.configure(
            smoothening=pointer_smooth,
            click_threshold=pointer_click,
        )
        self.action_executor.set_cooldown(cool)
