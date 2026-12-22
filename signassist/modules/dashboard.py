import customtkinter as ctk
import cv2
from PIL import Image
import time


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

        super().__init__(master)

        self.db_manager = db_manager
        self.user = user
        self.hand_detector = hand_detector
        self.predictor = predictor
        self.camera_id = camera_id

        self.cap = None
        self.is_streaming = False

        # IMPORTANT:
        # Store Tkinter after() callback ID
        self.update_job = None

        self.prev_time = time.time()

        self._display_size = (640, 480)

        self.ctk_img = None

        self.setup_ui()

    # ============================================================
    # UI
    # ============================================================

    def setup_ui(self):

        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)

        # ---------------------------------------------------------
        # WELCOME BANNER (Reference Desktop UI)
        # ---------------------------------------------------------

        self.welcome_banner = ctk.CTkFrame(
            self,
            corner_radius=12,
            fg_color=("#ede9fe", "#2e1065")
        )
        self.welcome_banner.grid(
            row=0,
            column=0,
            columnspan=2,
            padx=15,
            pady=(15, 0),
            sticky="ew"
        )
        ctk.CTkLabel(
            self.welcome_banner,
            text=f"Welcome back, {self.user['username']}!",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=("#1e1b4b", "#f5f3ff")
        ).pack(anchor="w", padx=18, pady=(12, 2))
        ctk.CTkLabel(
            self.welcome_banner,
            text="Control your computer with simple hand gestures",
            font=ctk.CTkFont(size=12),
            text_color=("#475569", "#cbd5e1")
        ).pack(anchor="w", padx=18, pady=(0, 12))

        # ---------------------------------------------------------
        # CAMERA
        # ---------------------------------------------------------

        self.cam_frame = ctk.CTkFrame(
            self,
            corner_radius=12
        )

        self.cam_frame.grid(
            row=1,
            column=0,
            padx=15,
            pady=15,
            sticky="nsew"
        )

        cam_hdr = ctk.CTkFrame(self.cam_frame, fg_color="transparent")
        cam_hdr.pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(
            cam_hdr,
            text="Live Gesture Detection",
            font=ctk.CTkFont(size=15, weight="bold")
        ).pack(side="left")
        ctk.CTkLabel(
            cam_hdr,
            text="● Real-Time",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#16a34a"
        ).pack(side="right")

        self.cam_label = ctk.CTkLabel(
            self.cam_frame,
            text="Initializing Camera...",
            font=ctk.CTkFont(size=16)
        )

        self.cam_label.pack(
            expand=True,
            fill="both",
            padx=10,
            pady=10
        )

        # ---------------------------------------------------------
        # STATUS PANEL
        # ---------------------------------------------------------

        self.stats_panel = ctk.CTkFrame(
            self,
            corner_radius=12
        )

        self.stats_panel.grid(
            row=1,
            column=1,
            padx=15,
            pady=15,
            sticky="nsew"
        )

        ctk.CTkLabel(
            self.stats_panel,
            text="System HUD Status",
            font=ctk.CTkFont(
                size=20,
                weight="bold"
            )
        ).pack(pady=15)

        self.card_user = self._create_card(
            "Current User",
            self.user["username"]
        )

        model_display = "No Model Loaded"
        if (
            self.predictor is not None
            and hasattr(self.predictor, "knn_manager")
            and self.predictor.knn_manager.model is not None
        ):
            model_display = f"KNN ({self.user['username']})"

        self.card_model = self._create_card(
            "Active ML Model",
            model_display
        )

        self.card_fps = self._create_card(
            "Performance FPS",
            "0 FPS"
        )

        self.card_gesture = self._create_card(
            "Detected Gesture",
            "None",
            text_color="#7c3aed"
        )

        self.card_action = self._create_card(
            "Mapped Action",
            "None",
            text_color="#2fa572"
        )

        self.card_status = self._create_card(
            "Recognition Engine",
            "ACTIVE",
            text_color="green"
        )

        self.card_pointer = self._create_card(
            "Pointer Control",
            "OFF",
            text_color="gray"
        )

        # ---------------------------------------------------------
        # RECOGNITION BUTTON
        # ---------------------------------------------------------

        self.btn_toggle = ctk.CTkButton(
            self.stats_panel,
            text="Pause Recognition",
            fg_color="red",
            command=self.toggle_recognition
        )

        self.btn_toggle.pack(
            pady=(20, 8),
            padx=20,
            fill="x"
        )

        # ---------------------------------------------------------
        # POINTER BUTTON
        # ---------------------------------------------------------

        self.btn_pointer = ctk.CTkButton(
            self.stats_panel,
            text="Enable Pointer Control",
            fg_color="#2fa572",
            command=self.toggle_pointer_control
        )

        self.btn_pointer.pack(
            pady=(0, 20),
            padx=20,
            fill="x"
        )

    # ============================================================
    # CARD
    # ============================================================

    def _create_card(
        self,
        title,
        default_val,
        text_color=None
    ):

        card = ctk.CTkFrame(
            self.stats_panel,
            corner_radius=8
        )

        card.pack(
            fill="x",
            padx=15,
            pady=6
        )

        lbl_title = ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=12),
            text_color="gray"
        )

        lbl_title.pack(
            anchor="w",
            padx=10,
            pady=(5, 0)
        )

        kwargs = {
            "font": ctk.CTkFont(
                size=15,
                weight="bold"
            )
        }

        if text_color:
            kwargs["text_color"] = text_color

        lbl_val = ctk.CTkLabel(
            card,
            text=default_val,
            **kwargs
        )

        lbl_val.pack(
            anchor="w",
            padx=10,
            pady=(0, 5)
        )

        return lbl_val

    # ============================================================
    # START CAMERA
    # ============================================================

    def start_stream(self):

        if self.is_streaming:
            return

        self.cap = cv2.VideoCapture(
            self.camera_id,
            cv2.CAP_DSHOW
        )

        # Lower camera resolution = less processing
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

            self.cap = None
            return

        self.is_streaming = True

        self.prev_time = time.time()

        self.update_feed()

    # ============================================================
    # STOP CAMERA
    # ============================================================

    def stop_stream(self):

        # IMPORTANT:
        # Cancel pending Tkinter callback FIRST

        if self.update_job is not None:

            try:
                self.after_cancel(
                    self.update_job
                )
            except Exception:
                pass

            self.update_job = None

        self.is_streaming = False

        # Disable pointer mode
        if self.predictor is not None:

            try:
                self.predictor.set_pointer_mode(False)
            except Exception:
                pass

        # Release camera
        if self.cap is not None:

            try:
                self.cap.release()
            except Exception:
                pass

            self.cap = None

        self.ctk_img = None

    # ============================================================
    # CAMERA LOOP
    # ============================================================

    def update_feed(self):

        if not self.is_streaming:
            return

        if self.cap is None:
            return

        ret, frame = self.cap.read()

        if not ret:

            self.update_job = self.after(
                100,
                self.update_feed
            )

            return

        frame = cv2.flip(
            frame,
            1
        )

        # ---------------------------------------------------------
        # HAND TRACKING
        # ---------------------------------------------------------

        frame = self.hand_detector.find_hands(
            frame,
            draw=True
        )

        all_hands = self.hand_detector.get_all_hands_landmarks(
            frame
        )

        # ---------------------------------------------------------
        # POINTER
        # ---------------------------------------------------------

        pointer_status = None

        if (
            self.predictor is not None
            and self.predictor.pointer_mode
        ):

            h, w = frame.shape[:2]

            pointer_status = (
                self.predictor.update_pointer(
                    all_hands,
                    w,
                    h
                )
            )

            if all_hands:

                fx = all_hands[0][8][0]
                fy = all_hands[0][8][1]

                cv2.circle(
                    frame,
                    (fx, fy),
                    10,
                    (0, 255, 0),
                    cv2.FILLED
                )

        # ---------------------------------------------------------
        # GESTURE PREDICTION
        # ---------------------------------------------------------

        if self.predictor is not None:

            if (
                hasattr(self.predictor, "knn_manager")
                and self.predictor.knn_manager.model is not None
            ):
                self.card_model.configure(
                    text=f"KNN ({self.user['username']})"
                )
            else:
                self.card_model.configure(
                    text="No Model Trained"
                )

            result = (
                self.predictor.process_frame_landmarks(
                    all_hands
                )
            )

            self.card_gesture.configure(
                text=(
                    f"{result['gesture']} "
                    f"({result['confidence'] * 100:.1f}%)"
                )
            )

            self.card_action.configure(
                text=result["action"]
            )

        # ---------------------------------------------------------
        # POINTER HUD
        # ---------------------------------------------------------

        if (
            self.predictor is not None
            and self.predictor.pointer_mode
        ):

            self.card_pointer.configure(
                text=pointer_status or "Tracking...",
                text_color="#2fa572"
            )

        else:

            self.card_pointer.configure(
                text="OFF",
                text_color="gray"
            )

        # ---------------------------------------------------------
        # FPS
        # ---------------------------------------------------------

        curr_time = time.time()

        elapsed = (
            curr_time -
            self.prev_time
        )

        if elapsed > 0:

            fps = 1.0 / elapsed

        else:

            fps = 0

        self.prev_time = curr_time

        self.card_fps.configure(
            text=f"{int(fps)} FPS"
        )

        # ---------------------------------------------------------
        # DISPLAY
        # ---------------------------------------------------------

        frame_small = cv2.resize(
            frame,
            self._display_size,
            interpolation=cv2.INTER_LINEAR
        )

        rgb_img = cv2.cvtColor(
            frame_small,
            cv2.COLOR_BGR2RGB
        )

        pil_img = Image.fromarray(
            rgb_img
        )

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

        # ---------------------------------------------------------
        # NEXT FRAME
        # ---------------------------------------------------------

        if self.is_streaming:

            # 30 FPS instead of ~67 FPS
            self.update_job = self.after(
                33,
                self.update_feed
            )

    # ============================================================
    # RECOGNITION TOGGLE
    # ============================================================

    def toggle_recognition(self):

        if self.predictor is None:
            return

        self.predictor.is_active = (
            not self.predictor.is_active
        )

        if self.predictor.is_active:

            self.card_status.configure(
                text="ACTIVE",
                text_color="green"
            )

            self.btn_toggle.configure(
                text="Pause Recognition",
                fg_color="red"
            )

        else:

            self.card_status.configure(
                text="PAUSED",
                text_color="orange"
            )

            self.btn_toggle.configure(
                text="Resume Recognition",
                fg_color="green"
            )

    # ============================================================
    # POINTER TOGGLE
    # ============================================================

    def toggle_pointer_control(self):

        if self.predictor is None:
            return

        new_state = (
            self.predictor.toggle_pointer_mode()
        )

        if new_state:

            self.btn_pointer.configure(
                text="Disable Pointer Control",
                fg_color="red"
            )

        else:

            self.btn_pointer.configure(
                text="Enable Pointer Control",
                fg_color="#2fa572"
            )