
import customtkinter as ctk
import cv2
from PIL import Image
import time


COLORS = {
    "page": "#0B1020",
    "card": "#151D32",
    "card_soft": "#1B2640",
    "navy": "#F1F5F9",
    "purple": "#8B5CF6",
    "purple_dark": "#7C3AED",
    "purple_light": "#292044",
    "text": "#F1F5F9",
    "muted": "#94A3B8",
    "green": "#22C55E",
    "green_light": "#123B30",
    "line": "#293653",
    "blue_light": "#172F4A",
    "orange_light": "#3B2B1B",
}


class DashboardFrame(ctk.CTkFrame):

    def __init__(
        self,
        master,
        db_manager,
        user,
        hand_detector,
        predictor,
        camera_id=0
    ):
        super().__init__(master, fg_color=COLORS["page"])

        self.db_manager = db_manager
        self.user = user
        self.hand_detector = hand_detector
        self.predictor = predictor
        self.camera_id = camera_id

        self.cap = None
        self.is_streaming = False
        self.update_job = None
        self.prev_time = time.time()
        self._display_size = (640, 420)
        self.ctk_img = None

        self.last_gesture = "None"
        self.last_action = "No action yet"

        self.setup_ui()

    # --------------------------------------------------
    # UI HELPERS
    # --------------------------------------------------

    def _card(self, parent, **kwargs):

        options = {
            "fg_color": COLORS["card"],
            "corner_radius": 16,
            "border_width": 1,
            "border_color": COLORS["line"],
        }

        options.update(kwargs)

        return ctk.CTkFrame(parent, **options)

    def _section_title(
        self,
        parent,
        title,
        subtitle=None,
        icon=""
    ):

        row = ctk.CTkFrame(
            parent,
            fg_color="transparent"
        )

        row.pack(
            fill="x",
            padx=15,
            pady=(13, 9)
        )

        heading = f"{icon}  {title}" if icon else title

        ctk.CTkLabel(
            row,
            text=heading,
            font=ctk.CTkFont(
                size=15,
                weight="bold"
            ),
            text_color=COLORS["text"]
        ).pack(side="left")

        if subtitle:

            ctk.CTkLabel(
                row,
                text=subtitle,
                font=ctk.CTkFont(size=11),
                text_color=COLORS["muted"]
            ).pack(side="right")

        return row

    def _status_row(
        self,
        parent,
        label,
        value,
        value_color=None,
        symbol="●"
    ):

        row = ctk.CTkFrame(
            parent,
            fg_color="transparent"
        )

        row.pack(
            fill="x",
            padx=15,
            pady=4
        )

        ctk.CTkLabel(
            row,
            text=f"{symbol}  {label}",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"]
        ).pack(side="left")

        value_label = ctk.CTkLabel(
            row,
            text=value,
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            text_color=value_color or COLORS["green"]
        )

        value_label.pack(side="right")

        return value_label

    # --------------------------------------------------
    # MAIN DASHBOARD
    # --------------------------------------------------

    def setup_ui(self):

        self.grid_columnconfigure(
            0,
            weight=6,
            uniform="dashboard"
        )

        self.grid_columnconfigure(
            1,
            weight=4,
            uniform="dashboard"
        )

        self.grid_rowconfigure(1, weight=5)
        self.grid_rowconfigure(2, weight=3)

        # WELCOME BANNER

        self.welcome_banner = ctk.CTkFrame(
            self,
            fg_color=COLORS["purple_light"],
            corner_radius=18,
            border_width=1,
            border_color=COLORS["line"]
        )

        self.welcome_banner.grid(
            row=0,
            column=0,
            columnspan=2,
            padx=15,
            pady=(15, 10),
            sticky="ew"
        )

        banner_inner = ctk.CTkFrame(
            self.welcome_banner,
            fg_color="transparent"
        )

        banner_inner.pack(
            fill="x",
            padx=20,
            pady=15
        )

        ctk.CTkLabel(
            banner_inner,
            text="👋",
            font=ctk.CTkFont(size=30),
            text_color=COLORS["purple"]
        ).pack(
            side="left",
            padx=(0, 14)
        )

        banner_text = ctk.CTkFrame(
            banner_inner,
            fg_color="transparent"
        )

        banner_text.pack(
            side="left",
            fill="x",
            expand=True
        )

        username = (
            self.user.get("username", "User")
            if isinstance(self.user, dict)
            else "User"
        )

        ctk.CTkLabel(
            banner_text,
            text=f"Welcome back, {username}!",
            font=ctk.CTkFont(
                size=21,
                weight="bold"
            ),
            text_color=COLORS["text"]
        ).pack(anchor="w")

        ctk.CTkLabel(
            banner_text,
            text="Control your computer with simple hand gestures",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["muted"]
        ).pack(
            anchor="w",
            pady=(3, 0)
        )

        ctk.CTkLabel(
            banner_inner,
            text="✦  HAND GESTURE CONTROL",
            font=ctk.CTkFont(
                size=11,
                weight="bold"
            ),
            text_color=COLORS["purple"]
        ).pack(
            side="right",
            padx=8
        )

        # LIVE CAMERA PANEL

        self.cam_frame = self._card(self)

        self.cam_frame.grid(
            row=1,
            column=0,
            padx=(15, 7),
            pady=7,
            sticky="nsew"
        )

        self._section_title(
            self.cam_frame,
            "Live Gesture Detection",
            "● REAL-TIME",
            "▣"
        )

        self.cam_label = ctk.CTkLabel(
            self.cam_frame,
            text="Initializing camera...",
            font=ctk.CTkFont(
                size=15,
                weight="bold"
            ),
            text_color=COLORS["muted"],
            fg_color=COLORS["card_soft"],
            corner_radius=12
        )

        self.cam_label.pack(
            fill="both",
            expand=True,
            padx=14,
            pady=(0, 10)
        )

        self.camera_footer = ctk.CTkFrame(
            self.cam_frame,
            fg_color=COLORS["green_light"],
            corner_radius=10
        )

        self.camera_footer.pack(
            fill="x",
            padx=14,
            pady=(0, 13)
        )

        self.camera_footer_label = ctk.CTkLabel(
            self.camera_footer,
            text="●  Waiting for a hand gesture",
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            text_color=COLORS["green"]
        )

        self.camera_footer_label.pack(pady=9)

        # RIGHT PANEL

        self.right_panel = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )

        self.right_panel.grid(
            row=1,
            column=1,
            padx=(7, 15),
            pady=7,
            sticky="nsew"
        )

        self.right_panel.grid_columnconfigure(
            0,
            weight=1
        )

        self.right_panel.grid_rowconfigure(
            0,
            weight=3
        )

        self.right_panel.grid_rowconfigure(
            1,
            weight=2
        )

        # CURRENT GESTURE

        self.gesture_panel = self._card(
            self.right_panel
        )

        self.gesture_panel.grid(
            row=0,
            column=0,
            sticky="nsew",
            pady=(0, 7)
        )

        self._section_title(
            self.gesture_panel,
            "Current Gesture",
            icon="✦"
        )

        gesture_body = ctk.CTkFrame(
            self.gesture_panel,
            fg_color="transparent"
        )

        gesture_body.pack(
            fill="x",
            padx=15,
            pady=(0, 7)
        )

        self.gesture_icon = ctk.CTkLabel(
            gesture_body,
            text="✋",
            width=76,
            height=76,
            fg_color=COLORS["purple_light"],
            corner_radius=14,
            font=ctk.CTkFont(size=38),
            text_color=COLORS["purple"]
        )

        self.gesture_icon.pack(
            side="left",
            padx=(0, 13)
        )

        gesture_info = ctk.CTkFrame(
            gesture_body,
            fg_color="transparent"
        )

        gesture_info.pack(
            side="left",
            fill="x",
            expand=True
        )

        self.gesture_name_label = ctk.CTkLabel(
            gesture_info,
            text="No gesture yet",
            font=ctk.CTkFont(
                size=17,
                weight="bold"
            ),
            text_color=COLORS["text"]
        )

        self.gesture_name_label.pack(
            anchor="w",
            pady=(7, 4)
        )

        self.gesture_state_label = ctk.CTkLabel(
            gesture_info,
            text="Waiting for detection",
            fg_color=COLORS["purple_light"],
            text_color=COLORS["purple"],
            corner_radius=12,
            font=ctk.CTkFont(
                size=11,
                weight="bold"
            )
        )

        self.gesture_state_label.pack(
            anchor="w",
            padx=0,
            pady=2
        )

        # CONFIDENCE

        confidence_row = ctk.CTkFrame(
            self.gesture_panel,
            fg_color="transparent"
        )

        confidence_row.pack(
            fill="x",
            padx=15,
            pady=(5, 2)
        )

        ctk.CTkLabel(
            confidence_row,
            text="Confidence",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"]
        ).pack(side="left")

        self.confidence_label = ctk.CTkLabel(
            confidence_row,
            text="0%",
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            text_color=COLORS["text"]
        )

        self.confidence_label.pack(side="right")

        self.confidence_bar = ctk.CTkProgressBar(
            self.gesture_panel,
            height=9,
            corner_radius=8,
            progress_color=COLORS["purple"],
            fg_color=COLORS["purple_light"]
        )

        self.confidence_bar.pack(
            fill="x",
            padx=15,
            pady=(2, 8)
        )

        self.confidence_bar.set(0)

        self.card_action = ctk.CTkLabel(
            self.gesture_panel,
            text="Mapped action: None",
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            text_color=COLORS["muted"],
            anchor="w"
        )

        self.card_action.pack(
            fill="x",
            padx=15,
            pady=(2, 10)
        )

        # QUICK ACTIONS

        self.quick_panel = self._card(
            self.right_panel
        )

        self.quick_panel.grid(
            row=1,
            column=0,
            sticky="nsew",
            pady=(7, 0)
        )

        self._section_title(
            self.quick_panel,
            "Quick Actions",
            icon="ϟ"
        )

        quick_grid = ctk.CTkFrame(
            self.quick_panel,
            fg_color="transparent"
        )

        quick_grid.pack(
            fill="both",
            expand=True,
            padx=12,
            pady=(0, 12)
        )

        quick_grid.grid_columnconfigure(0, weight=1)
        quick_grid.grid_columnconfigure(1, weight=1)
        quick_grid.grid_rowconfigure(0, weight=1)
        quick_grid.grid_rowconfigure(1, weight=1)

        self.btn_pointer = ctk.CTkButton(
            quick_grid,
            text="🖱\nMouse Control",
            height=54,
            corner_radius=12,
            fg_color=COLORS["purple_light"],
            hover_color="#392B5C",
            text_color=COLORS["text"],
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            command=self.toggle_pointer_control
        )

        self.btn_pointer.grid(
            row=0,
            column=0,
            padx=4,
            pady=4,
            sticky="nsew"
        )

        self.btn_toggle = ctk.CTkButton(
            quick_grid,
            text="Ⅱ\nPause Recognition",
            height=54,
            corner_radius=12,
            fg_color=COLORS["blue_light"],
            hover_color="#243D59",
            text_color=COLORS["text"],
            font=ctk.CTkFont(
                size=12,
                weight="bold"
            ),
            command=self.toggle_recognition
        )

        self.btn_toggle.grid(
            row=0,
            column=1,
            padx=4,
            pady=4,
            sticky="nsew"
        )

        ctk.CTkLabel(
            quick_grid,
            text="↕  Scroll gestures",
            height=35,
            corner_radius=10,
            fg_color=COLORS["green_light"],
            text_color=COLORS["green"],
            font=ctk.CTkFont(
                size=11,
                weight="bold"
            )
        ).grid(
            row=1,
            column=0,
            padx=4,
            pady=4,
            sticky="nsew"
        )

        ctk.CTkLabel(
            quick_grid,
            text="⌨  Keyboard mappings",
            height=35,
            corner_radius=10,
            fg_color=COLORS["orange_light"],
            text_color="#FDBA74",
            font=ctk.CTkFont(
                size=11,
                weight="bold"
            )
        ).grid(
            row=1,
            column=1,
            padx=4,
            pady=4,
            sticky="nsew"
        )

        # RECENT ACTIVITY

        self.activity_panel = self._card(self)

        self.activity_panel.grid(
            row=2,
            column=0,
            padx=(15, 7),
            pady=(7, 15),
            sticky="nsew"
        )

        self._section_title(
            self.activity_panel,
            "Recent Activity",
            "LATEST EVENTS",
            "◷"
        )

        self.activity_list = ctk.CTkFrame(
            self.activity_panel,
            fg_color="transparent"
        )

        self.activity_list.pack(
            fill="both",
            expand=True,
            padx=12,
            pady=(0, 10)
        )

        self._load_recent_activity()

        # SYSTEM STATUS

        self.system_panel = self._card(self)

        self.system_panel.grid(
            row=2,
            column=1,
            padx=(7, 15),
            pady=(7, 15),
            sticky="nsew"
        )

        self._section_title(
            self.system_panel,
            "System Status",
            icon="▣"
        )

        self.webcam_status = self._status_row(
            self.system_panel,
            "Webcam",
            "Starting",
            COLORS["muted"],
            "▣"
        )

        self.model_status = self._status_row(
            self.system_panel,
            "KNN Model",
            self._model_status_text(),
            COLORS["green"] if self._model_is_ready() else "#F59E0B",
            "⬡"
        )

        self.database_status = self._status_row(
            self.system_panel,
            "Database",
            "Ready" if self.db_manager else "Unavailable",
            COLORS["green"] if self.db_manager else "#F59E0B",
            "▤"
        )

        self.card_fps = ctk.CTkLabel(
            self.system_panel,
            text="Performance: 0 FPS",
            font=ctk.CTkFont(size=11),
            text_color=COLORS["muted"]
        )

        self.card_fps.pack(
            anchor="w",
            padx=16,
            pady=(8, 12)
        )

    # --------------------------------------------------
    # MODEL STATUS
    # --------------------------------------------------

    def _model_is_ready(self):

        try:
            return bool(
                self.predictor is not None
                and hasattr(self.predictor, "knn_manager")
                and self.predictor.knn_manager.model is not None
            )
        except Exception:
            return False

    def _model_status_text(self):

        return (
            "Loaded"
            if self._model_is_ready()
            else "Not trained"
        )

    # --------------------------------------------------
    # RECENT ACTIVITY
    # --------------------------------------------------

    def _load_recent_activity(self):

        try:
            logs = self.db_manager.get_logs(
                self.user["id"],
                limit=4
            )
        except Exception:
            logs = []

        if not logs:

            ctk.CTkLabel(
                self.activity_list,
                text="No recent activity yet. Start using gestures to see events here.",
                font=ctk.CTkFont(size=11),
                text_color=COLORS["muted"],
                wraplength=480,
                justify="left"
            ).pack(
                anchor="w",
                padx=4,
                pady=8
            )

            return

        for log in logs[:4]:

            row = ctk.CTkFrame(
                self.activity_list,
                fg_color="transparent"
            )

            row.pack(
                fill="x",
                pady=3
            )

            level = str(
                log.get("log_level", "INFO")
            ).upper()

            dot_color = (
                COLORS["green"]
                if level == "INFO"
                else (
                    "#F59E0B"
                    if level == "WARNING"
                    else "#EF4444"
                )
            )

            ctk.CTkLabel(
                row,
                text="●",
                text_color=dot_color,
                font=ctk.CTkFont(size=12)
            ).pack(
                side="left",
                padx=(3, 8)
            )

            ctk.CTkLabel(
                row,
                text=str(
                    log.get("message", "Application event")
                ),
                text_color=COLORS["text"],
                font=ctk.CTkFont(size=11),
                anchor="w"
            ).pack(
                side="left",
                fill="x",
                expand=True
            )

            ctk.CTkLabel(
                row,
                text=str(
                    log.get("timestamp", "")
                )[-8:],
                text_color=COLORS["muted"],
                font=ctk.CTkFont(size=10)
            ).pack(
                side="right",
                padx=4
            )

    # --------------------------------------------------
    # CAMERA START
    # --------------------------------------------------

    def start_stream(self):

        if self.is_streaming:
            return

        self.cap = cv2.VideoCapture(
            self.camera_id,
            cv2.CAP_DSHOW
        )

        self.cap.set(
            cv2.CAP_PROP_FRAME_WIDTH,
            640
        )

        self.cap.set(
            cv2.CAP_PROP_FRAME_HEIGHT,
            480
        )

        self.cap.set(
            cv2.CAP_PROP_BUFFERSIZE,
            1
        )

        if not self.cap.isOpened():

            self.cam_label.configure(
                text="Unable to open camera",
                image=None
            )

            self.camera_footer_label.configure(
                text="● Camera unavailable",
                text_color="#EF4444"
            )

            self.webcam_status.configure(
                text="Unavailable",
                text_color="#EF4444"
            )

            self.cap = None

            return

        self.is_streaming = True

        self.webcam_status.configure(
            text="Active",
            text_color=COLORS["green"]
        )

        self.camera_footer_label.configure(
            text="● Camera connected",
            text_color=COLORS["green"]
        )

        self.prev_time = time.time()

        self.update_feed()

    # --------------------------------------------------
    # CAMERA STOP
    # --------------------------------------------------

    def stop_stream(self):

        if self.update_job is not None:

            try:
                self.after_cancel(
                    self.update_job
                )
            except Exception:
                pass

            self.update_job = None

        self.is_streaming = False

        if self.predictor is not None:

            try:
                self.predictor.set_pointer_mode(False)
            except Exception:
                pass

        if self.cap is not None:

            try:
                self.cap.release()
            except Exception:
                pass

            self.cap = None

        self.ctk_img = None

        try:
            self.cam_label.configure(
                image=None,
                text="Camera stopped"
            )

            self.webcam_status.configure(
                text="Stopped",
                text_color=COLORS["muted"]
            )

            self.camera_footer_label.configure(
                text="● Camera stopped",
                text_color=COLORS["muted"]
            )
        except Exception:
            pass

    # --------------------------------------------------
    # LIVE CAMERA AND GESTURE RECOGNITION
    # --------------------------------------------------

    def update_feed(self):

        if not self.is_streaming or self.cap is None:
            return

        ret, frame = self.cap.read()

        if not ret:

            self.update_job = self.after(
                100,
                self.update_feed
            )

            return

        frame = cv2.flip(frame, 1)

        frame = self.hand_detector.find_hands(
            frame,
            draw=True
        )

        all_hands = self.hand_detector.get_all_hands_landmarks(
            frame
        )

        # POINTER CONTROL

        if (
            self.predictor is not None
            and self.predictor.pointer_mode
        ):

            h, w = frame.shape[:2]

            self.predictor.update_pointer(
                all_hands,
                w,
                h
            )

            if all_hands:

                fx, fy = (
                    all_hands[0][8][0],
                    all_hands[0][8][1]
                )

                cv2.circle(
                    frame,
                    (fx, fy),
                    10,
                    (0, 255, 0),
                    cv2.FILLED
                )

        # GESTURE RECOGNITION

        if self.predictor is not None:

            result = self.predictor.process_frame_landmarks(
                all_hands
            )

            if not isinstance(result, dict):
                result = {}

            gesture = str(
                result.get("gesture", "None")
            )

            action = str(
                result.get("action", "None")
            )

            confidence = float(
                result.get("confidence", 0) or 0
            )

            self.last_gesture = gesture
            self.last_action = action

            self.gesture_name_label.configure(
                text=gesture
            )

            self.card_action.configure(
                text=f"Mapped action: {action}"
            )

            self.confidence_label.configure(
                text=f"{confidence * 100:.1f}%"
            )

            self.confidence_bar.set(
                max(0.0, min(1.0, confidence))
            )

            detected = gesture not in (
                "None",
                "",
                "Unknown"
            )

            self.gesture_state_label.configure(
                text=(
                    "●  Active"
                    if detected
                    else "Waiting for detection"
                ),
                fg_color=(
                    COLORS["green_light"]
                    if detected
                    else COLORS["purple_light"]
                ),
                text_color=(
                    COLORS["green"]
                    if detected
                    else COLORS["purple"]
                )
            )

            self.camera_footer_label.configure(
                text=(
                    f"●  Gesture recognized: {gesture}"
                    if detected
                    else "●  Show your hand to the camera"
                )
            )

            self.model_status.configure(
                text=self._model_status_text(),
                text_color=(
                    COLORS["green"]
                    if self._model_is_ready()
                    else "#F59E0B"
                )
            )

        # POINTER BUTTON STATUS

        if (
            self.predictor is not None
            and self.predictor.pointer_mode
        ):

            self.btn_pointer.configure(
                text="🖱\nDisable Pointer",
                fg_color=COLORS["orange_light"],
                text_color="#FDBA74"
            )

        else:

            self.btn_pointer.configure(
                text="🖱\nMouse Control",
                fg_color=COLORS["purple_light"],
                text_color=COLORS["text"]
            )

        # FPS

        curr_time = time.time()

        elapsed = curr_time - self.prev_time

        fps = (
            1.0 / elapsed
            if elapsed > 0
            else 0
        )

        self.prev_time = curr_time

        self.card_fps.configure(
            text=f"Performance: {int(fps)} FPS"
        )

        # CAMERA IMAGE

        frame_small = cv2.resize(
            frame,
            self._display_size,
            interpolation=cv2.INTER_LINEAR
        )

        rgb_img = cv2.cvtColor(
            frame_small,
            cv2.COLOR_BGR2RGB
        )

        pil_img = Image.fromarray(rgb_img)

        if self.ctk_img is None:

            self.ctk_img = ctk.CTkImage(
                light_image=pil_img,
                dark_image=pil_img,
                size=self._display_size
            )

            self.cam_label.configure(
                image=self.ctk_img,
                text=""
            )

        else:

            self.ctk_img.configure(
                light_image=pil_img,
                dark_image=pil_img
            )

        if self.is_streaming:

            self.update_job = self.after(
                33,
                self.update_feed
            )

    # --------------------------------------------------
    # RECOGNITION TOGGLE
    # --------------------------------------------------

    def toggle_recognition(self):

        if self.predictor is None:
            return

        self.predictor.is_active = (
            not self.predictor.is_active
        )

        if self.predictor.is_active:

            self.btn_toggle.configure(
                text="Ⅱ\nPause Recognition",
                fg_color=COLORS["blue_light"],
                hover_color="#243D59",
                text_color=COLORS["text"]
            )

        else:

            self.btn_toggle.configure(
                text="▶\nResume Recognition",
                fg_color=COLORS["green_light"],
                hover_color="#1B493A",
                text_color=COLORS["green"]
            )

    # --------------------------------------------------
    # POINTER CONTROL
    # --------------------------------------------------

    def toggle_pointer_control(self):

        if self.predictor is None:
            return

        new_state = self.predictor.toggle_pointer_mode()

        if new_state:

            self.btn_pointer.configure(
                text="🖱\nDisable Pointer",
                fg_color=COLORS["orange_light"],
                hover_color="#4A3520",
                text_color="#FDBA74"
            )

        else:

            self.btn_pointer.configure(
                text="🖱\nMouse Control",
                fg_color=COLORS["purple_light"],
                hover_color="#392B5C",
                text_color=COLORS["text"]
            )

    # --------------------------------------------------
    # CLEANUP
    # --------------------------------------------------

    def destroy(self):

        self.stop_stream()

        super().destroy()
