
import os
import cv2
import numpy as np
import customtkinter as ctk
from PIL import Image


class GestureRegistrationFrame(ctk.CTkFrame):

    BG = "#0B1020"
    CARD = "#151D32"
    PURPLE = "#8B5CF6"
    PURPLE_HOVER = "#7C3AED"
    TEXT = "#F1F5F9"
    MUTED = "#94A3B8"
    GREEN = "#22C55E"
    RED = "#EF4444"

    HAND_CONNECTIONS = [
        (0, 1), (1, 2), (2, 3), (3, 4),
        (0, 5), (5, 6), (6, 7), (7, 8),
        (5, 9), (9, 10), (10, 11), (11, 12),
        (9, 13), (13, 14), (14, 15), (15, 16),
        (13, 17), (17, 18), (18, 19), (19, 20),
        (0, 17)
    ]

    def __init__(
        self,
        master,
        db_manager,
        user,
        hand_detector,
        camera_id=0,
        sync_coordinator=None,
    ):

        super().__init__(
            master,
            fg_color=self.BG,
            corner_radius=0
        )

        self.db_manager = db_manager
        self.user = user
        self.hand_detector = hand_detector
        self.camera_id = camera_id
        self.sync_coordinator = sync_coordinator

        self.cap = None
        self.is_capturing = False

        self.samples_collected = 0
        self.target_samples = 200
        self.current_gesture_id = None

        self._sample_buffer = []
        self._capture_dims = None

        self._display_size = (640, 480)
        self.ctk_img = None

        # Latest detected hand landmarks
        self._preview_landmarks = None

        # Preview image folder
        self.gesture_images_dir = os.path.join(
            os.getcwd(),
            "gesture_images"
        )

        os.makedirs(
            self.gesture_images_dir,
            exist_ok=True
        )

        self.setup_ui()

    # ============================================================
    # UI
    # ============================================================

    def setup_ui(self):

        self.grid_columnconfigure(0, weight=4)
        self.grid_columnconfigure(1, weight=6)
        self.grid_rowconfigure(0, weight=1)

        self.form_panel = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )

        self.form_panel.grid(
            row=0,
            column=0,
            padx=(20, 10),
            pady=20,
            sticky="nsew"
        )

        self.cam_panel = ctk.CTkFrame(
            self,
            fg_color=self.CARD,
            corner_radius=16
        )

        self.cam_panel.grid(
            row=0,
            column=1,
            padx=(10, 20),
            pady=20,
            sticky="nsew"
        )

        # Header

        ctk.CTkLabel(
            self.form_panel,
            text="Gesture Registration",
            font=ctk.CTkFont(size=25, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w", pady=(5, 4))

        ctk.CTkLabel(
            self.form_panel,
            text="Create your custom hand gestures",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        ).pack(anchor="w", pady=(0, 20))

        # Gesture Details

        details = ctk.CTkFrame(
            self.form_panel,
            fg_color=self.CARD,
            corner_radius=14
        )

        details.pack(fill="x", pady=(0, 15))

        ctk.CTkLabel(
            details,
            text="Gesture Details",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w", padx=18, pady=(16, 12))

        ctk.CTkLabel(
            details,
            text="GESTURE NAME",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        ).pack(anchor="w", padx=18)

        self.entry_name = ctk.CTkEntry(
            details,
            placeholder_text="Enter gesture name",
            height=42,
            fg_color="#0B1020",
            border_color="#334155",
            text_color=self.TEXT
        )

        self.entry_name.pack(
            fill="x",
            padx=18,
            pady=(6, 15)
        )

        ctk.CTkLabel(
            details,
            text="HAND TYPE",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        ).pack(anchor="w", padx=18)

        self.combo_hand = ctk.CTkOptionMenu(
            details,
            values=["single", "double"],
            height=40,
            fg_color="#273653",
            button_color=self.PURPLE,
            button_hover_color=self.PURPLE_HOVER,
            dropdown_fg_color=self.CARD,
            text_color=self.TEXT
        )

        self.combo_hand.pack(
            fill="x",
            padx=18,
            pady=(6, 18)
        )

        # Sample Configuration

        sample_card = ctk.CTkFrame(
            self.form_panel,
            fg_color=self.CARD,
            corner_radius=14
        )

        sample_card.pack(fill="x", pady=(0, 15))

        ctk.CTkLabel(
            sample_card,
            text="Sample Configuration",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w", padx=18, pady=(16, 12))

        self.lbl_target = ctk.CTkLabel(
            sample_card,
            text="Target Samples: 200",
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=self.TEXT
        )

        self.lbl_target.pack(
            anchor="w",
            padx=18
        )

        self.slider_target = ctk.CTkSlider(
            sample_card,
            from_=100,
            to=300,
            number_of_steps=20,
            command=self._on_slider_change,
            progress_color=self.PURPLE,
            button_color=self.PURPLE,
            button_hover_color=self.PURPLE_HOVER
        )

        self.slider_target.set(200)

        self.slider_target.pack(
            fill="x",
            padx=18,
            pady=12
        )

        self.progress_bar = ctk.CTkProgressBar(
            sample_card,
            progress_color=self.PURPLE,
            fg_color="#273653"
        )

        self.progress_bar.set(0)

        self.progress_bar.pack(
            fill="x",
            padx=18,
            pady=(5, 8)
        )

        self.lbl_progress = ctk.CTkLabel(
            sample_card,
            text="0 / 200 Samples Captured",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        )

        self.lbl_progress.pack(
            anchor="w",
            padx=18,
            pady=(0, 15)
        )

        # Detection Status

        status_card = ctk.CTkFrame(
            self.form_panel,
            fg_color=self.CARD,
            corner_radius=14
        )

        status_card.pack(fill="x", pady=(0, 15))

        ctk.CTkLabel(
            status_card,
            text="Detection Status",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w", padx=18, pady=(14, 8))

        self.lbl_detection = ctk.CTkLabel(
            status_card,
            text="● Waiting for camera",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        )

        self.lbl_detection.pack(
            anchor="w",
            padx=18,
            pady=(0, 14)
        )

        # Buttons

        self.btn_start = ctk.CTkButton(
            self.form_panel,
            text="▶  Start Recording",
            height=45,
            corner_radius=9,
            fg_color=self.PURPLE,
            hover_color=self.PURPLE_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.start_capture
        )

        self.btn_start.pack(fill="x", pady=(5, 8))

        self.btn_stop = ctk.CTkButton(
            self.form_panel,
            text="■  Stop Recording",
            height=42,
            corner_radius=9,
            fg_color="#7F1D2D",
            hover_color="#991B32",
            state="disabled",
            command=self.stop_capture
        )

        self.btn_stop.pack(fill="x")

        # Camera Panel

        cam_header = ctk.CTkFrame(
            self.cam_panel,
            fg_color="transparent"
        )

        cam_header.pack(
            fill="x",
            padx=20,
            pady=(18, 12)
        )

        ctk.CTkLabel(
            cam_header,
            text="Live Camera Preview",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=self.TEXT
        ).pack(side="left")

        self.lbl_camera_status = ctk.CTkLabel(
            cam_header,
            text="● STANDBY",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        )

        self.lbl_camera_status.pack(side="right")

        self.cam_label = ctk.CTkLabel(
            self.cam_panel,
            text="",
            fg_color="#080D19",
            corner_radius=12
        )

        self.cam_label.pack(
            fill="both",
            expand=True,
            padx=20,
            pady=(0, 15)
        )

        self.cam_label.configure(
            text="CAMERA PREVIEW\n\nPress Start Recording to begin",
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=self.MUTED
        )

        footer = ctk.CTkFrame(
            self.cam_panel,
            fg_color="transparent"
        )

        footer.pack(
            fill="x",
            padx=20,
            pady=(0, 15)
        )

        self.lbl_camera_info = ctk.CTkLabel(
            footer,
            text="Resolution: 640 × 480",
            font=ctk.CTkFont(size=10),
            text_color=self.MUTED
        )

        self.lbl_camera_info.pack(side="left")

        self.lbl_sample_info = ctk.CTkLabel(
            footer,
            text="Samples: 0",
            font=ctk.CTkFont(size=10),
            text_color=self.MUTED
        )

        self.lbl_sample_info.pack(side="right")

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
    # CREATE AND SAVE SKELETON PREVIEW
    # ============================================================

    def _save_gesture_preview(self):

        if not self._preview_landmarks:
            print("[GESTURE] No hand landmarks available.")
            return False

        if not self.current_gesture_id:
            return False

        try:

            os.makedirs(
                self.gesture_images_dir,
                exist_ok=True
            )

            width = 640
            height = 480

            # Dark background
            preview = np.zeros(
                (height, width, 3),
                dtype=np.uint8
            )

            all_points = []

            for hand in self._preview_landmarks:

                for point in hand:

                    all_points.append(
                        (point[0], point[1])
                    )

            if not all_points:
                return False

            # Find hand boundaries
            min_x = min(p[0] for p in all_points)
            max_x = max(p[0] for p in all_points)

            min_y = min(p[1] for p in all_points)
            max_y = max(p[1] for p in all_points)

            hand_width = max(max_x - min_x, 1)
            hand_height = max(max_y - min_y, 1)

            # Fit skeleton inside image
            margin = 65

            scale = min(
                (width - 2 * margin) / hand_width,
                (height - 2 * margin) / hand_height
            )

            offset_x = (
                width - hand_width * scale
            ) / 2

            offset_y = (
                height - hand_height * scale
            ) / 2

            # Draw each detected hand
            for hand in self._preview_landmarks:

                points = []

                for landmark in hand:

                    x = int(
                        (landmark[0] - min_x) * scale
                        + offset_x
                    )

                    y = int(
                        (landmark[1] - min_y) * scale
                        + offset_y
                    )

                    points.append((x, y))

                # Draw connecting lines
                for start, end in self.HAND_CONNECTIONS:

                    if (
                        start < len(points)
                        and end < len(points)
                    ):

                        cv2.line(
                            preview,
                            points[start],
                            points[end],
                            (180, 130, 255),
                            5,
                            cv2.LINE_AA
                        )

                # Draw landmark dots
                for point in points:

                    cv2.circle(
                        preview,
                        point,
                        9,
                        (255, 255, 255),
                        -1,
                        cv2.LINE_AA
                    )

                    cv2.circle(
                        preview,
                        point,
                        5,
                        (139, 92, 246),
                        -1,
                        cv2.LINE_AA
                    )

            image_path = os.path.join(
                self.gesture_images_dir,
                f"{self.current_gesture_id}.jpg"
            )

            success = cv2.imwrite(
                image_path,
                preview
            )

            if success:

                print(
                    f"[GESTURE] Skeleton preview saved: {image_path}"
                )

                return True

            print("[GESTURE] Could not save skeleton preview.")

            return False

        except Exception as e:

            print(
                "[GESTURE] Preview save error:",
                e
            )

            return False

    # ============================================================
    # START CAPTURE
    # ============================================================

    def start_capture(self):

        if self.is_capturing:
            return

        name = self.entry_name.get().strip()

        if not name:

            self.lbl_progress.configure(
                text="Please enter a gesture name!",
                text_color=self.RED
            )

            return

        try:

            hand_type = self.combo_hand.get()

            gesture_id, msg = self.db_manager.create_gesture(
                self.user["id"],
                name,
                hand_type
            )

            created_new_gesture = bool(gesture_id)

            if not gesture_id:

                gestures = self.db_manager.get_user_gestures(
                    self.user["id"]
                ) or []

                for gesture in gestures:

                    if gesture["name"] == name:
                        gesture_id = gesture["id"]
                        break

            if not gesture_id:

                self.lbl_progress.configure(
                    text="Unable to create/find gesture.",
                    text_color=self.RED
                )

                return

            self.current_gesture_id = gesture_id

            if (
                created_new_gesture
                and self.sync_coordinator is not None
            ):

                self.sync_coordinator.trigger_manual_sync()

            self.samples_collected = 0
            self._sample_buffer = []
            self._capture_dims = None
            self._preview_landmarks = None

            self.progress_bar.set(0)

            self.lbl_progress.configure(
                text=f"0 / {self.target_samples} Samples Captured",
                text_color=self.TEXT
            )

            self.lbl_detection.configure(
                text="● Initializing camera...",
                text_color="#FBBF24"
            )

            self.cap = cv2.VideoCapture(
                self.camera_id
            )

            if not self.cap.isOpened():

                self.cap.release()
                self.cap = None

                self.lbl_progress.configure(
                    text="Camera could not be opened.",
                    text_color=self.RED
                )

                self.lbl_camera_status.configure(
                    text="● ERROR",
                    text_color=self.RED
                )

                return

            self.cap.set(
                cv2.CAP_PROP_FRAME_WIDTH,
                640
            )

            self.cap.set(
                cv2.CAP_PROP_FRAME_HEIGHT,
                480
            )

            self.is_capturing = True

            self.btn_start.configure(
                state="disabled"
            )

            self.btn_stop.configure(
                state="normal"
            )

            self.lbl_camera_status.configure(
                text="● LIVE",
                text_color=self.GREEN
            )

            self.after(
                10,
                self.update_capture_loop
            )

        except Exception as e:

            self.lbl_progress.configure(
                text=f"Error: {e}",
                text_color=self.RED
            )

    # ============================================================
    # CAPTURE LOOP
    # ============================================================

    def update_capture_loop(self):

        if not self.is_capturing or self.cap is None:
            return

        ret, frame = self.cap.read()

        if not ret:

            self.after(
                50,
                self.update_capture_loop
            )

            return

        frame = cv2.flip(frame, 1)

        detected_frame = self.hand_detector.find_hands(
            frame,
            draw=True
        )

        if detected_frame is not None:
            frame = detected_frame

        hands_landmarks = (
            self.hand_detector.get_all_hands_landmarks(
                frame
            )
        )

        if hands_landmarks:

            self.lbl_detection.configure(
                text=f"● Hand Detected ({len(hands_landmarks)} hand)",
                text_color=self.GREEN
            )

            # Store only hand landmark coordinates
            self._preview_landmarks = hands_landmarks

            if self.samples_collected < self.target_samples:

                self._capture_dims = (
                    frame.shape[1],
                    frame.shape[0]
                )

                self._sample_buffer.append(
                    hands_landmarks
                )

                self.samples_collected += 1

                progress = (
                    self.samples_collected /
                    self.target_samples
                )

                self.progress_bar.set(progress)

                self.lbl_progress.configure(
                    text=(
                        f"{self.samples_collected} / "
                        f"{self.target_samples} Samples Captured"
                    ),
                    text_color=self.TEXT
                )

                self.lbl_sample_info.configure(
                    text=f"Samples: {self.samples_collected}"
                )

        else:

            self.lbl_detection.configure(
                text="● No Hand Detected",
                text_color="#F59E0B"
            )

        # Live camera preview remains unchanged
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

        # Capture completed
        if self.samples_collected >= self.target_samples:

            self.stop_capture(
                save_remaining=True,
                completed=True
            )

            return

        self.after(
            30,
            self.update_capture_loop
        )

    # ============================================================
    # SAVE SAMPLES
    # ============================================================

    def _flush_samples(self):

        if not self._sample_buffer:
            return 0

        if not self.current_gesture_id:
            return 0

        try:

            pending_count = len(self._sample_buffer)

            saved_count = (
                self.db_manager.add_gesture_samples_bulk(
                    self.current_gesture_id,
                    self._sample_buffer,
                    user_id=self.user["id"],
                    capture_dims=self._capture_dims,
                    coordinate_space="pixel_int_z_float"
                )
            )

            saved_count = int(saved_count or 0)

            print(
                f"[GESTURE] Saved {saved_count} samples."
            )

            if saved_count > 0:

                self._sample_buffer = []

                if self.sync_coordinator is not None:

                    self.sync_coordinator.trigger_manual_sync()

                # Save skeleton preview after sample saving
                self._save_gesture_preview()

            if saved_count < pending_count:

                self.lbl_progress.configure(
                    text=(
                        f"Only {saved_count} of "
                        f"{pending_count} samples saved."
                    ),
                    text_color=self.RED
                )

            return saved_count

        except Exception as e:

            print(
                "[GESTURE] ERROR SAVING SAMPLES:",
                e
            )

            self.lbl_progress.configure(
                text=f"Save error: {e}",
                text_color=self.RED
            )

            return 0

    # ============================================================
    # STOP CAPTURE
    # ============================================================

    def stop_capture(
        self,
        save_remaining=True,
        completed=False
    ):

        saved_count = 0

        if save_remaining:
            saved_count = self._flush_samples()

        self.is_capturing = False

        if self.cap is not None:

            self.cap.release()
            self.cap = None

        self.btn_start.configure(
            state="normal"
        )

        self.btn_stop.configure(
            state="disabled"
        )

        if completed:

            if saved_count >= self.target_samples:

                self.lbl_progress.configure(
                    text="✓ Capture Completed & Saved!",
                    text_color=self.GREEN
                )

                self.lbl_detection.configure(
                    text="● Registration Complete",
                    text_color=self.GREEN
                )

                self.lbl_camera_status.configure(
                    text="● COMPLETED",
                    text_color=self.GREEN
                )

            else:

                self.lbl_progress.configure(
                    text=(
                        f"Sample saving incomplete. "
                        f"Saved: {saved_count}"
                    ),
                    text_color=self.RED
                )

                self.lbl_camera_status.configure(
                    text="● SAVE ERROR",
                    text_color=self.RED
                )

        else:

            self.lbl_camera_status.configure(
                text="● STOPPED",
                text_color=self.MUTED
            )

            if self.samples_collected > 0:

                self.lbl_progress.configure(
                    text=(
                        f"Recording stopped. "
                        f"{self.samples_collected} samples captured."
                    ),
                    text_color=self.MUTED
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
