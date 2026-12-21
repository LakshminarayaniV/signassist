import customtkinter as ctk
import cv2
from PIL import Image


class GestureRegistrationFrame(ctk.CTkFrame):
    """
    Gesture Registration Module.

    Captures MediaPipe hand landmarks and stores them
    as training samples in SQLite.
    """

    def __init__(
        self,
        master,
        db_manager,
        user,
        hand_detector,
        camera_id=0,
        sync_coordinator=None,
    ):
        super().__init__(master)

        self.db_manager = db_manager
        self.user = user
        self.hand_detector = hand_detector
        self.camera_id = camera_id
        self.sync_coordinator = sync_coordinator

        # Camera
        self.cap = None

        # Capture state
        self.is_capturing = False

        # Sample information
        self.samples_collected = 0
        self.target_samples = 200
        self.current_gesture_id = None

        # In-memory sample buffer
        self._sample_buffer = []

        # Display
        self._display_size = (
            480,
            360
        )

        self.ctk_img = None

        self.setup_ui()

    # ============================================================
    # UI
    # ============================================================

    def setup_ui(self):

        self.grid_columnconfigure(
            0,
            weight=1
        )

        self.grid_columnconfigure(
            1,
            weight=1
        )

        self.grid_rowconfigure(
            0,
            weight=1
        )

        # ========================================================
        # LEFT PANEL
        # ========================================================

        self.form_panel = ctk.CTkFrame(
            self,
            corner_radius=12
        )

        self.form_panel.grid(
            row=0,
            column=0,
            padx=15,
            pady=15,
            sticky="nsew"
        )

        ctk.CTkLabel(
            self.form_panel,
            text="Register New Gesture",
            font=ctk.CTkFont(
                size=20,
                weight="bold"
            )
        ).pack(
            pady=15
        )

        # Gesture name

        self.entry_name = ctk.CTkEntry(
            self.form_panel,
            placeholder_text="Gesture Name",
            width=280
        )

        self.entry_name.pack(
            pady=10
        )

        # Hand type

        self.lbl_hand = ctk.CTkLabel(
            self.form_panel,
            text="Hand Type:"
        )

        self.lbl_hand.pack(
            anchor="w",
            padx=30,
            pady=(10, 0)
        )

        self.combo_hand = ctk.CTkOptionMenu(
            self.form_panel,
            values=[
                "single",
                "double"
            ],
            width=280
        )

        self.combo_hand.pack(
            pady=5
        )

        # Sample target

        self.lbl_target = ctk.CTkLabel(
            self.form_panel,
            text="Target Samples: 200"
        )

        self.lbl_target.pack(
            anchor="w",
            padx=30,
            pady=(10, 0)
        )

        self.slider_target = ctk.CTkSlider(
            self.form_panel,
            from_=100,
            to=300,
            number_of_steps=20,
            command=self._on_slider_change
        )

        self.slider_target.set(200)

        self.slider_target.pack(
            pady=5
        )

        # Progress

        self.progress_bar = ctk.CTkProgressBar(
            self.form_panel,
            width=280
        )

        self.progress_bar.set(0)

        self.progress_bar.pack(
            pady=15
        )

        self.lbl_progress = ctk.CTkLabel(
            self.form_panel,
            text="0 / 200 Samples Captured",
            font=ctk.CTkFont(
                size=12
            )
        )

        self.lbl_progress.pack(
            pady=2
        )

        # Detection status

        self.lbl_detection = ctk.CTkLabel(
            self.form_panel,
            text="Hand Detection: Waiting",
            text_color="gray"
        )

        self.lbl_detection.pack(
            pady=5
        )

        # Start button

        self.btn_start = ctk.CTkButton(
            self.form_panel,
            text="Start Recording Samples",
            command=self.start_capture,
            width=280,
            fg_color="green"
        )

        self.btn_start.pack(
            pady=15
        )

        # ========================================================
        # RIGHT CAMERA PANEL
        # ========================================================

        self.cam_panel = ctk.CTkFrame(
            self,
            corner_radius=12
        )

        self.cam_panel.grid(
            row=0,
            column=1,
            padx=15,
            pady=15,
            sticky="nsew"
        )

        self.cam_label = ctk.CTkLabel(
            self.cam_panel,
            text="Camera Preview Standby",
            font=ctk.CTkFont(
                size=14
            )
        )

        self.cam_label.pack(
            expand=True,
            fill="both",
            padx=10,
            pady=10
        )

    # ============================================================
    # SLIDER
    # ============================================================

    def _on_slider_change(self, value):

        self.target_samples = int(value)

        self.lbl_target.configure(
            text=f"Target Samples: {self.target_samples}"
        )

        self.lbl_progress.configure(
            text=(
                f"{self.samples_collected} / "
                f"{self.target_samples} Samples Captured"
            )
        )

    # ============================================================
    # START CAPTURE
    # ============================================================

    def start_capture(self):

        if self.is_capturing:
            return

        name = self.entry_name.get().strip()

        if not name:

            self.lbl_progress.configure(
                text="Please enter a gesture name first!",
                text_color="red"
            )

            return

        hand_type = self.combo_hand.get()

        # Create gesture
        gesture_id, msg = self.db_manager.create_gesture(
            self.user["id"],
            name,
            hand_type
        )
        created_new_gesture = bool(gesture_id)

        # Gesture already exists
        if not gesture_id:

            gestures = self.db_manager.get_user_gestures(
                self.user["id"]
            )

            for gesture in gestures:

                if gesture["name"] == name:

                    gesture_id = gesture["id"]

                    break

        if not gesture_id:

            self.lbl_progress.configure(
                text="Unable to create/find gesture.",
                text_color="red"
            )

            return

        self.current_gesture_id = gesture_id
        if created_new_gesture and self.sync_coordinator is not None:
            self.sync_coordinator.trigger_manual_sync()

        # Reset capture
        self.samples_collected = 0
        self._sample_buffer = []
        self._capture_dims = None
        self.is_capturing = True

        self.progress_bar.set(0)

        self.lbl_progress.configure(
            text=f"0 / {self.target_samples} Samples Captured",
            text_color="white"
        )

        self.lbl_detection.configure(
            text="Hand Detection: Starting...",
            text_color="yellow"
        )

        self.btn_start.configure(
            state="disabled"
        )

        # Open camera
        self.cap = cv2.VideoCapture(
            self.camera_id
        )

        if not self.cap.isOpened():

            self.is_capturing = False

            self.cap.release()
            self.cap = None

            self.btn_start.configure(
                state="normal"
            )

            self.lbl_progress.configure(
                text="Camera could not be opened.",
                text_color="red"
            )

            return

        # Camera resolution
        self.cap.set(
            cv2.CAP_PROP_FRAME_WIDTH,
            640
        )

        self.cap.set(
            cv2.CAP_PROP_FRAME_HEIGHT,
            480
        )

        # Start loop
        self.after(
            10,
            self.update_capture_loop
        )

    # ============================================================
    # CAPTURE LOOP
    # ============================================================

    def update_capture_loop(self):

        if (
            not self.is_capturing
            or self.cap is None
        ):
            return

        ret, frame = self.cap.read()

        if not ret:

            self.after(
                50,
                self.update_capture_loop
            )

            return

        # Mirror camera
        frame = cv2.flip(
            frame,
            1
        )

        # Detect hands
        frame = self.hand_detector.find_hands(
            frame,
            draw=True
        )

        # Get landmarks
        hands_landmarks = (
            self.hand_detector.get_all_hands_landmarks(
                frame
            )
        )

        # ========================================================
        # HAND DETECTED
        # ========================================================

        if hands_landmarks:

            self.lbl_detection.configure(
                text=(
                    f"Hand Detection: YES "
                    f"({len(hands_landmarks)} hand)"
                ),
                text_color="green"
            )

            if (
                self.samples_collected
                < self.target_samples
            ):

                # Store sample
                self._capture_dims = (frame.shape[1], frame.shape[0])
                self._sample_buffer.append(
                    hands_landmarks
                )

                self.samples_collected += 1

                progress = (
                    self.samples_collected
                    /
                    self.target_samples
                )

                self.progress_bar.set(
                    progress
                )

                self.lbl_progress.configure(
                    text=(
                        f"{self.samples_collected} / "
                        f"{self.target_samples} "
                        f"Samples Captured"
                    ),
                    text_color="white"
                )

        # ========================================================
        # NO HAND
        # ========================================================

        else:

            self.lbl_detection.configure(
                text="Hand Detection: NO HAND",
                text_color="orange"
            )

        # ========================================================
        # DISPLAY CAMERA
        # ========================================================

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

        # ========================================================
        # COMPLETED
        # ========================================================

        if (
            self.samples_collected
            >= self.target_samples
        ):

            self._flush_samples()

            self.stop_capture(
                save_remaining=False
            )

            self.lbl_progress.configure(
                text="Capture Completed & Saved!",
                text_color="green"
            )

            self.lbl_detection.configure(
                text="Hand Detection: Complete",
                text_color="green"
            )

            return

        # Continue
        self.after(
            30,
            self.update_capture_loop
        )

    # ============================================================
    # SAVE SAMPLES
    # ============================================================

    def _flush_samples(self):

        if not self._sample_buffer:
            return

        if not self.current_gesture_id:
            return

        try:

            saved_count = (
                self.db_manager.add_gesture_samples_bulk(
                    self.current_gesture_id,
                    self._sample_buffer,
                    user_id=self.user["id"],
                    capture_dims=getattr(self, "_capture_dims", None),
                    coordinate_space="pixel_int_z_float",
                )
            )

            print(
                f"[GESTURE] Saved {saved_count} samples."
            )

            self._sample_buffer = []
            if saved_count > 0 and self.sync_coordinator is not None:
                self.sync_coordinator.trigger_manual_sync()

        except Exception as e:

            print(
                "[GESTURE] ERROR SAVING SAMPLES:",
                e
            )

            self.lbl_progress.configure(
                text=f"Save error: {e}",
                text_color="red"
            )

    # ============================================================
    # STOP CAPTURE
    # ============================================================

    def stop_capture(
        self,
        save_remaining=True
    ):

        if save_remaining:

            self._flush_samples()

        self.is_capturing = False

        if self.cap is not None:

            self.cap.release()

            self.cap = None

        self.btn_start.configure(
            state="normal"
        )

    # ============================================================
    # FRAME STOP SUPPORT
    # ============================================================

    def stop_stream(self):

        self.stop_capture()

    # ============================================================
    # DESTROY
    # ============================================================

    def destroy(self):

        try:

            self.stop_capture()

        except Exception:
            pass

        super().destroy()