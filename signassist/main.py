import queue

import customtkinter as ctk

# ============================================================
# Core modules
# ============================================================

from database import DatabaseManager
from HandTrackingModule import HandDetector
from knn_model import KNNModelManager
from system_actions import SystemActionExecutor
from gesture_predictor import RealTimeGesturePredictor
from sync.coordinator import SyncCoordinator


# ============================================================
# UI modules
# ============================================================

from modules.login import LoginFrame
from modules.dashboard import DashboardFrame
from modules.gesture_registration import GestureRegistrationFrame
from modules.dataset_manager import DatasetManagerFrame
from modules.knn_training import KNNTrainingFrame
from modules.gesture_mapper import GestureMapperFrame
from modules.settings_module import SettingsFrame
from modules.reports_logs import ReportsLogsFrame


class SignAssistApp(ctk.CTk):

    def __init__(self):

        super().__init__()

        # ====================================================
        # Window
        # ====================================================

        self.title(
            "SignAssist"
        )

        self.geometry(
            "1280x768"
        )

        self.minsize(
            1024,
            600
        )

        # ====================================================
        # Theme
        # ====================================================

        ctk.set_appearance_mode(
            "Dark"
        )

        ctk.set_default_color_theme(
            "blue"
        )

        # ====================================================
        # Managers
        # ====================================================

        import os
        import app_paths
        if not app_paths.is_frozen() and not os.environ.get("SIGNASSIST_DB_PATH"):
            _local_app_data = os.environ.get("LOCALAPPDATA")
            if _local_app_data:
                _candidate_db = os.path.join(_local_app_data, "SignAssist", "database", "signassist.db")
                if os.path.isfile(_candidate_db):
                    os.environ["SIGNASSIST_DB_PATH"] = _candidate_db

        self.db_manager = DatabaseManager()

        # IMPORTANT:
        # Use a lighter MediaPipe configuration
        self.hand_detector = HandDetector(
            max_hands=2,
            detection_con=0.6,
            track_con=0.6
        )

        self.knn_manager = KNNModelManager()

        self.action_executor = SystemActionExecutor()

        self.sync_coordinator = SyncCoordinator(
            db_manager=self.db_manager,
            base_model_dir=self.knn_manager.base_model_dir,
        )

        # ====================================================
        # User/session
        # ====================================================

        self.current_user = None

        self.predictor = None

        self.active_frame = None

        self._dashboard_start_id = None

        self._sync_poll_id = None

        self.lbl_sync_status = None

        # ====================================================
        # Main container
        # ====================================================

        self.main_container = ctk.CTkFrame(
            self
        )

        self.main_container.pack(
            fill="both",
            expand=True
        )

        # ====================================================
        # Window close
        # ====================================================

        self.protocol(
            "WM_DELETE_WINDOW",
            self.on_closing
        )

        # ====================================================
        # Login
        # ====================================================

        self.show_login_screen()

    # ========================================================
    # LOGIN
    # ========================================================

    def show_login_screen(self):

        self._stop_active_frame()

        self._clear_container()

        self.login_frame = LoginFrame(
            self.main_container,
            db_manager=self.db_manager,
            on_login_success=self.on_login_success,
            sync_coordinator=self.sync_coordinator,
        )

        self.login_frame.pack(
            fill="both",
            expand=True
        )

    # ========================================================
    # LOGIN SUCCESS
    # ========================================================

    def on_login_success(self, user):

        self.current_user = user

        # ----------------------------------------------------
        # Switch model manager to current user
        # ----------------------------------------------------
        try:
            self.knn_manager.set_user(user["id"])
        except Exception as e:
            print(
                "KNN user model load warning:",
                e
            )

        # ----------------------------------------------------
        # Create predictor
        # ----------------------------------------------------
        self.predictor = RealTimeGesturePredictor(
            knn_manager=self.knn_manager,
            action_executor=self.action_executor,
            db_manager=self.db_manager,
            user_id=user["id"]
        )

        # ----------------------------------------------------
        # Load saved settings
        # ----------------------------------------------------

        try:

            settings = self.db_manager.get_settings(
                user["id"]
            )

            if settings:

                self.predictor.set_confidence_threshold(
                    settings.get(
                        "prediction_threshold",
                        0.75
                    )
                )

                self.predictor.set_action_cooldown(
                    settings.get(
                        "cooldown_sec",
                        1.0
                    )
                )

                self.predictor.set_window_size(
                    settings.get(
                        "stability_frames",
                        5
                    )
                )

                self.predictor.cursor_controller.configure(
                    smoothening=settings.get(
                        "pointer_smoothening",
                        5
                    ),
                    click_threshold=settings.get(
                        "pointer_click_threshold",
                        0.15
                    )
                )

                self.action_executor.set_cooldown(
                    settings.get(
                        "cooldown_sec",
                        1.0
                    )
                )

        except Exception as e:

            print(
                "Settings load warning:",
                e
            )

        # ----------------------------------------------------
        # Log login
        # ----------------------------------------------------

        try:

            self.db_manager.log_event(
                user["id"],
                "INFO",
                f"User '{user['username']}' logged in."
            )

        except Exception as e:

            print(
                "Login logging warning:",
                e
            )

        # ----------------------------------------------------
        # Build UI & start background sync worker if linked
        # ----------------------------------------------------

        self.build_authenticated_layout()
        self.sync_coordinator.start_for_user(user["id"])
        self._schedule_sync_poll()

    # ========================================================
    # AUTHENTICATED LAYOUT
    # ========================================================

    def build_authenticated_layout(self):

        self._stop_active_frame()

        self._clear_container()

        # ====================================================
        # Grid
        # ====================================================

        self.main_container.grid_columnconfigure(
            0,
            weight=0
        )

        self.main_container.grid_columnconfigure(
            1,
            weight=1
        )

        self.main_container.grid_rowconfigure(
            0,
            weight=1
        )

        # ====================================================
        # Sidebar
        # ====================================================

        self.sidebar = ctk.CTkFrame(
            self.main_container,
            width=220,
            corner_radius=0
        )

        self.sidebar.grid(
            row=0,
            column=0,
            sticky="nsew"
        )

        # ----------------------------------------------------
        # Title
        # ----------------------------------------------------

        ctk.CTkLabel(
            self.sidebar,
            text="SignAssist",
            font=ctk.CTkFont(
                size=22,
                weight="bold"
            )
        ).pack(
            pady=(20, 5)
        )

        # ----------------------------------------------------
        # User
        # ----------------------------------------------------

        ctk.CTkLabel(
            self.sidebar,
            text=f"User: {self.current_user['username']}",
            font=ctk.CTkFont(
                size=12
            ),
            text_color="gray"
        ).pack(
            pady=(0, 20)
        )

        # ====================================================
        # Navigation
        # ====================================================

        self.nav_buttons = {}

        nav_items = [
            (
                "Dashboard",
                self.show_dashboard
            ),
            (
                "Register Gesture",
                self.show_gesture_registration
            ),
            (
                "Dataset Manager",
                self.show_dataset_manager
            ),
            (
                "KNN Training",
                self.show_knn_training
            ),
            (
                "Action Mapping",
                self.show_action_mapping
            ),
            (
                "Settings",
                self.show_settings
            ),
            (
                "Audit Logs",
                self.show_logs
            )
        ]

        for name, callback in nav_items:

            btn = ctk.CTkButton(
                self.sidebar,
                text=name,
                anchor="w",
                height=38,
                command=lambda cb=callback, n=name:
                    self._navigate(cb, n)
            )

            btn.pack(
                fill="x",
                padx=15,
                pady=5
            )

            self.nav_buttons[name] = btn

        # ====================================================
        # Logout
        # ====================================================

        btn_logout = ctk.CTkButton(
            self.sidebar,
            text="Sign Out",
            fg_color="red",
            hover_color="#990000",
            anchor="w",
            height=38,
            command=self.logout
        )

        btn_logout.pack(
            side="bottom",
            fill="x",
            padx=15,
            pady=(5, 20)
        )

        self.btn_sync_now = ctk.CTkButton(
            self.sidebar,
            text="Sync Now",
            fg_color="#2fa572",
            anchor="w",
            height=32,
            command=lambda: self.sync_coordinator.trigger_manual_sync(explicit=True),
        )
        self.btn_sync_now.pack(
            side="bottom",
            fill="x",
            padx=15,
            pady=(0, 8),
        )

        self.lbl_sync_status = ctk.CTkLabel(
            self.sidebar,
            text="Cloud: Local offline mode",
            font=ctk.CTkFont(size=11),
            text_color="gray",
            wraplength=190,
            justify="left",
        )
        self.lbl_sync_status.pack(
            side="bottom",
            anchor="w",
            padx=15,
            pady=(5, 4),
        )
        self._refresh_sidebar_sync_badge()

        # ====================================================
        # Content
        # ====================================================

        self.content_area = ctk.CTkFrame(
            self.main_container,
            corner_radius=0
        )

        self.content_area.grid(
            row=0,
            column=1,
            sticky="nsew"
        )

        # ====================================================
        # Show dashboard
        # ====================================================

        self.show_dashboard()

    # ========================================================
    # NAVIGATION
    # ========================================================

    def _navigate(
        self,
        callback,
        active_name
    ):

        # ----------------------------------------------------
        # Immediately stop current camera/capture
        # ----------------------------------------------------

        self._stop_active_frame()

        # ----------------------------------------------------
        # Update button state
        # ----------------------------------------------------

        if hasattr(
            self,
            "nav_buttons"
        ):

            for name, btn in self.nav_buttons.items():

                if name == active_name:

                    btn.configure(
                        fg_color=[
                            "#7c3aed",
                            "#6d28d9"
                        ]
                    )

                else:

                    btn.configure(
                        fg_color=[
                            "#1e293b",
                            "#0f172a"
                        ]
                    )

        # ----------------------------------------------------
        # Process pending UI operations
        # ----------------------------------------------------

        self.update_idletasks()

        # ----------------------------------------------------
        # Open new page
        # ----------------------------------------------------

        callback()

        # ----------------------------------------------------
        # Force UI refresh
        # ----------------------------------------------------

        self.update_idletasks()

    # ========================================================
    # STOP ACTIVE FRAME
    # ========================================================

    def _stop_active_frame(self):

        # Cancel pending dashboard start
        if self._dashboard_start_id is not None:

            try:

                self.after_cancel(
                    self._dashboard_start_id
                )

            except Exception:
                pass

            self._dashboard_start_id = None

        if not self.active_frame:
            return

        # ----------------------------------------------------
        # Dashboard
        # ----------------------------------------------------

        if hasattr(
            self.active_frame,
            "stop_stream"
        ):

            try:

                self.active_frame.stop_stream()

            except Exception as e:

                print(
                    "stop_stream error:",
                    e
                )

        # ----------------------------------------------------
        # Registration
        # ----------------------------------------------------

        if hasattr(
            self.active_frame,
            "stop_capture"
        ):

            try:

                self.active_frame.stop_capture()

            except Exception as e:

                print(
                    "stop_capture error:",
                    e
                )

        self.active_frame = None

    # ========================================================
    # CLEAR CONTENT
    # ========================================================

    def _clear_container(self):

        for widget in self.main_container.winfo_children():

            try:
                widget.destroy()
            except Exception:
                pass

    # ========================================================

    def _clear_content(self):

        if not hasattr(
            self,
            "content_area"
        ):
            return

        for widget in self.content_area.winfo_children():

            try:
                widget.destroy()
            except Exception:
                pass

    # ========================================================
    # DASHBOARD
    # ========================================================

    def show_dashboard(self):

        self._clear_content()

        self.active_frame = DashboardFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            hand_detector=self.hand_detector,
            predictor=self.predictor
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        # ----------------------------------------------------
        # IMPORTANT:
        # Don't start camera during navigation.
        #
        # First display dashboard.
        # Then start camera.
        # ----------------------------------------------------

        self.update_idletasks()

        self._dashboard_start_id = self.after(
            200,
            self._start_dashboard_camera
        )

    # ========================================================
    # START DASHBOARD CAMERA
    # ========================================================

    def _start_dashboard_camera(self):

        self._dashboard_start_id = None

        if self.active_frame is None:
            return

        if not isinstance(
            self.active_frame,
            DashboardFrame
        ):
            return

        try:

            self.active_frame.start_stream()

        except Exception as e:

            print(
                "Dashboard camera error:",
                e
            )

    # ========================================================
    # REGISTER GESTURE
    # ========================================================

    def show_gesture_registration(self):

        self._clear_content()

        self.active_frame = GestureRegistrationFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            hand_detector=self.hand_detector,
            sync_coordinator=self.sync_coordinator,
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # DATASET MANAGER
    # ========================================================

    def show_dataset_manager(self):

        self._clear_content()

        self.active_frame = DatasetManagerFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            sync_coordinator=self.sync_coordinator,
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # KNN TRAINING
    # ========================================================

    def show_knn_training(self):

        self._clear_content()

        self.active_frame = KNNTrainingFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            knn_manager=self.knn_manager,
            predictor=self.predictor,
            sync_coordinator=self.sync_coordinator,
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # ACTION MAPPING
    # ========================================================

    def show_action_mapping(self):

        self._clear_content()

        self.active_frame = GestureMapperFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            predictor=self.predictor,
            sync_coordinator=self.sync_coordinator,
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # SETTINGS
    # ========================================================

    def show_settings(self):

        self._clear_content()

        self.active_frame = SettingsFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user,
            predictor=self.predictor,
            action_executor=self.action_executor,
            sync_coordinator=self.sync_coordinator,
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # LOGS
    # ========================================================

    def show_logs(self):

        self._clear_content()

        self.active_frame = ReportsLogsFrame(
            self.content_area,
            db_manager=self.db_manager,
            user=self.current_user
        )

        self.active_frame.pack(
            fill="both",
            expand=True
        )

        self.update_idletasks()

    # ========================================================
    # SYNC EVENT QUEUE DRAIN (MAIN THREAD ONLY)
    # ========================================================

    def _schedule_sync_poll(self):
        if self._sync_poll_id is not None:
            try:
                self.after_cancel(self._sync_poll_id)
            except Exception:
                pass
            self._sync_poll_id = None
        if self.current_user is not None:
            self._sync_poll_id = self.after(250, self._poll_sync_events)

    def _refresh_sidebar_sync_badge(self, feedback_detail: str = None, feedback_color: str = None):
        if not self.lbl_sync_status or self.current_user is None:
            return
        snap = self.sync_coordinator.get_status_snapshot(self.current_user["id"])
        status = snap["sync_status"]
        label = snap.get("status_message") or status
        text = f"Cloud: {label}"
        if snap.get("pending_outbox"):
            text += f" ({snap['pending_outbox']} pending)"
        hint = feedback_detail or snap.get("last_error")
        if hint:
            text += f"\n{hint[:72]}"
        color = feedback_color or (
            "#2fa572"
            if status == "SYNCED"
            else (
                "orange"
                if status in ("OFFLINE", "SYNCING", "REAUTH_REQUIRED")
                else ("red" if status in ("DEVICE_REVOKED", "ERROR") else "gray")
            )
        )
        self.lbl_sync_status.configure(text=text, text_color=color)

    def _poll_sync_events(self):
        self._sync_poll_id = None
        if self.current_user is None:
            return
        active_uid = self.current_user["id"]
        active_gen = self.sync_coordinator.session_generation

        while True:
            try:
                ev = self.sync_coordinator.ui_queue.get_nowait()
            except queue.Empty:
                break

            if ev.get("local_user_id") != active_uid or ev.get("session_generation") != active_gen:
                continue

            etype = ev.get("type")
            feedback_detail = None
            feedback_color = None
            if etype == "MODEL_ACTIVATED":
                try:
                    self.knn_manager.set_user(active_uid)
                    if hasattr(self.active_frame, "card_model") and self.knn_manager.model is not None:
                        self.active_frame.card_model.configure(text=f"KNN ({self.current_user['username']})")
                except Exception as exc:
                    print("Synced model reload warning:", exc)
            elif etype == "MAPPINGS_UPDATED":
                if self.predictor is not None:
                    self.predictor.refresh_mappings()
            elif etype == "SYNC_ERROR":
                feedback_detail = ev.get("detail") or "Sync failed."
                feedback_color = "red"
                try:
                    self.db_manager.log_event(active_uid, "SYNC_ERROR", feedback_detail[:200])
                except Exception:
                    pass
            elif etype == "SYNC_FEEDBACK":
                feedback_detail = ev.get("detail")
                lvl = ev.get("level", "info")
                feedback_color = "red" if lvl == "error" else ("orange" if lvl == "warning" else "gray")
            elif etype == "SYNC_STATUS":
                st = ev.get("status")
                if st in ("DEVICE_REVOKED", "REAUTH_REQUIRED", "ERROR"):
                    feedback_detail = ev.get("detail")
                    feedback_color = "orange" if st == "REAUTH_REQUIRED" else "red"
                    if feedback_detail:
                        try:
                            self.db_manager.log_event(active_uid, st, feedback_detail[:200])
                        except Exception:
                            pass

            self._refresh_sidebar_sync_badge(
                feedback_detail=feedback_detail,
                feedback_color=feedback_color,
            )
            if hasattr(self.active_frame, "sync_panel") and self.active_frame.sync_panel is not None:
                self.active_frame.sync_panel.handle_sync_event(ev)

        self._schedule_sync_poll()

    # ========================================================
    # LOGOUT
    # ========================================================

    def logout(self):

        if self._sync_poll_id is not None:
            try:
                self.after_cancel(self._sync_poll_id)
            except Exception:
                pass
            self._sync_poll_id = None

        self.sync_coordinator.stop_for_logout()
        self.lbl_sync_status = None

        self._stop_active_frame()

        if self.predictor:

            try:
                self.predictor.set_pointer_mode(
                    False
                )
            except Exception:
                pass

        if self.knn_manager:
            try:
                self.knn_manager.unload_model()
            except Exception:
                pass

        self.current_user = None
        self.predictor = None

        self.show_login_screen()

    # ========================================================
    # CLOSE APPLICATION
    # ========================================================

    def on_closing(self):

        print(
            "Closing SignAssist..."
        )

        if self._sync_poll_id is not None:
            try:
                self.after_cancel(self._sync_poll_id)
            except Exception:
                pass
            self._sync_poll_id = None

        self.sync_coordinator.stop_for_logout()

        self._stop_active_frame()

        # Stop pointer
        if self.predictor:

            try:
                self.predictor.set_pointer_mode(
                    False
                )
            except Exception:
                pass

        # Close MediaPipe
        try:

            self.hand_detector.close()

        except Exception:
            pass

        # Shutdown SQLite connections and checkpoint WAL safely
        try:
            self.db_manager.shutdown()
        except Exception:
            pass

        # Destroy window
        self.destroy()


# ============================================================
# RUN APPLICATION
# ============================================================

if __name__ == "__main__":

    app = SignAssistApp()

    app.mainloop()