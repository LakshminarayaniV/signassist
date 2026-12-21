from collections import deque, Counter
import time

from landmark_utils import extract_two_hand_features
from cursor_controller import CursorController


class RealTimeGesturePredictor:
    """
    Real-time gesture prediction pipeline.

    Pipeline:

        Landmarks
            ↓
        Feature extraction
            ↓
        KNN prediction
            ↓
        Confidence check
            ↓
        Distance check
            ↓
        Margin check
            ↓
        Multi-frame stability
            ↓
        Action

    Unknown/unregistered gestures are rejected.
    """

    def __init__(
        self,
        knn_manager,
        action_executor,
        db_manager,
        user_id
    ):

        self.knn_manager = knn_manager

        self.action_executor = (
            action_executor
        )

        self.db_manager = db_manager

        self.user_id = user_id

        # ==================================================
        # RECOGNITION SETTINGS
        # ==================================================

        self.window_size = 5

        self.prediction_queue = deque(
            maxlen=self.window_size
        )

        # --------------------------------------------------
        # Main confidence threshold
        # --------------------------------------------------

        self.confidence_threshold = 0.80

        # --------------------------------------------------
        # Distance rejection
        # --------------------------------------------------

        self.distance_threshold = 0.55

        # --------------------------------------------------
        # Difference between top 2 classes
        # --------------------------------------------------

        self.margin_threshold = 0.15

        self.is_active = True

        # ==================================================
        # ACTION CONTROL
        # ==================================================

        self.action_cooldown = 1.0

        self._last_fired_gesture = None

        self._last_fired_time = 0.0

        # ==================================================
        # POINTER MODE
        # ==================================================

        self.pointer_mode = False

        self.cursor_controller = (
            CursorController()
        )

        self._pointer_toggle_cooldown = 1.2

        self._last_pointer_toggle_time = 0.0

        # ==================================================
        # ACTION MAPPINGS
        # ==================================================

        self.mappings = {}

        self.refresh_mappings()

    # ======================================================
    # SETTINGS
    # ======================================================

    def set_window_size(self, size):

        size = max(
            2,
            int(size)
        )

        if size == self.window_size:
            return

        self.window_size = size

        self.prediction_queue = deque(
            self.prediction_queue,
            maxlen=size
        )

    def set_action_cooldown(
        self,
        seconds
    ):

        self.action_cooldown = max(
            0.1,
            float(seconds)
        )

    def set_confidence_threshold(
        self,
        value
    ):

        self.confidence_threshold = (
            float(value)
        )

    def set_distance_threshold(
        self,
        value
    ):

        self.distance_threshold = (
            float(value)
        )

    def set_margin_threshold(
        self,
        value
    ):

        self.margin_threshold = (
            float(value)
        )

    # ======================================================
    # MAPPINGS
    # ======================================================

    def refresh_mappings(self):

        maps = (
            self.db_manager
            .get_action_mappings(
                self.user_id
            )
        )

        self.mappings = {
            m["gesture_name"]: m
            for m in maps
        }

    # ======================================================
    # POINTER MODE
    # ======================================================

    def set_pointer_mode(
        self,
        active: bool
    ):

        self.pointer_mode = bool(
            active
        )

        # Clear recognition queue
        # when changing modes.

        self.prediction_queue.clear()

        if not self.pointer_mode:

            self.cursor_controller.reset()

    def toggle_pointer_mode(self):

        self.set_pointer_mode(
            not self.pointer_mode
        )

        return self.pointer_mode

    # ======================================================
    # POINTER UPDATE
    # ======================================================

    def update_pointer(
        self,
        hands_landmarks,
        frame_w,
        frame_h
    ):

        if (
            not self.pointer_mode
            or not hands_landmarks
        ):

            return None

        hand = hands_landmarks[0]

        self.cursor_controller.move(
            hand,
            frame_w,
            frame_h
        )

        return (
            self.cursor_controller
            .process_clicks(hand)
        )

    # ======================================================
    # PROCESS FRAME
    # ======================================================

    def process_frame_landmarks(
        self,
        hands_landmarks
    ):

        # --------------------------------------------------
        # No recognition
        # --------------------------------------------------

        if (
            not self.is_active
            or not hands_landmarks
            or self.knn_manager.model is None
        ):

            self.prediction_queue.clear()

            return {
                "gesture": "None",
                "confidence": 0.0,
                "action": "None",
                "executed": False
            }

        # ==================================================
        # FEATURE EXTRACTION
        # ==================================================

        try:

            if len(hands_landmarks) >= 2:

                features = (
                    extract_two_hand_features(
                        hands_landmarks[0],
                        hands_landmarks[1]
                    )
                )

            else:

                features = (
                    extract_two_hand_features(
                        hands_landmarks[0],
                        None
                    )
                )

        except Exception as e:

            print(
                f"[PREDICTOR] "
                f"Feature extraction error: {e}"
            )

            self.prediction_queue.clear()

            return {
                "gesture": "Unknown Gesture",
                "confidence": 0.0,
                "action": "REJECTED",
                "executed": False
            }

        # ==================================================
        # KNN + REJECTION
        # ==================================================

        gesture_name, confidence = (
            self.knn_manager.predict(
                features,
                confidence_threshold=(
                    self.confidence_threshold
                ),
                distance_threshold=(
                    self.distance_threshold
                ),
                margin_threshold=(
                    self.margin_threshold
                )
            )
        )

        # ==================================================
        # UNKNOWN / REJECTED
        # ==================================================

        if gesture_name == "Unknown":

            # IMPORTANT:
            # A rejected frame destroys the current
            # stability sequence.

            self.prediction_queue.clear()

            return {
                "gesture": "Unknown Gesture",
                "confidence": confidence,
                "action": "REJECTED",
                "executed": False
            }

        # ==================================================
        # ADD VALID PREDICTION
        # ==================================================

        self.prediction_queue.append(
            gesture_name
        )

        # ==================================================
        # WAIT FOR STABILITY
        # ==================================================

        if (
            len(self.prediction_queue)
            <
            self.window_size
        ):

            return {
                "gesture": gesture_name,
                "confidence": confidence,
                "action": "Filtering...",
                "executed": False
            }

        # ==================================================
        # MAJORITY VOTE
        # ==================================================

        counts = Counter(
            self.prediction_queue
        )

        stable_gesture, frequency = (
            counts.most_common(1)[0]
        )

        # --------------------------------------------------
        # Require complete consensus
        # --------------------------------------------------

        if frequency < self.window_size:

            return {
                "gesture": gesture_name,
                "confidence": confidence,
                "action": "Stabilizing...",
                "executed": False
            }

        # ==================================================
        # EMERGENCY STOP
        # ==================================================

        if stable_gesture in (
            "Emergency_Stop",
            "Exit_App"
        ):

            self.is_active = False

            self.set_pointer_mode(
                False
            )

            return {
                "gesture": stable_gesture,
                "confidence": confidence,
                "action": "EMERGENCY STOP TRIGGERED",
                "executed": False
            }

        # ==================================================
        # FIND ACTION
        # ==================================================

        mapping = self.mappings.get(
            stable_gesture
        )

        executed = False

        action_desc = (
            "No Action Mapped"
        )

        if mapping:

            category = mapping[
                "category"
            ]

            action_name = mapping[
                "action_name"
            ]

            param = mapping.get(
                "action_param",
                ""
            )

            action_desc = (
                f"{category.upper()} "
                f"-> {action_name}"
            )

            # ==================================================
            # POINTER TOGGLE
            # ==================================================

            if (
                category == "Cursor"
                and
                action_name
                ==
                "Toggle Pointer Mode"
            ):

                now = time.time()

                if (
                    now
                    -
                    self._last_pointer_toggle_time
                    >
                    self._pointer_toggle_cooldown
                ):

                    new_state = (
                        self.toggle_pointer_mode()
                    )

                    self._last_pointer_toggle_time = (
                        now
                    )

                    action_desc = (
                        "CURSOR -> Pointer Mode "
                        +
                        (
                            "ON"
                            if new_state
                            else
                            "OFF"
                        )
                    )

                    executed = True

            # ==================================================
            # POINTER ACTIVE
            # ==================================================

            elif self.pointer_mode:

                action_desc = (
                    "Pointer Mode Active"
                )

            # ==================================================
            # NORMAL ACTION
            # ==================================================

            else:

                now = time.time()

                is_new_gesture = (
                    stable_gesture
                    !=
                    self._last_fired_gesture
                )

                cooldown_finished = (
                    now
                    -
                    self._last_fired_time
                    >
                    self.action_cooldown
                )

                should_fire = (
                    is_new_gesture
                    or
                    cooldown_finished
                )

                if should_fire:

                    try:

                        execution_result = (
                            self.action_executor
                            .execute(
                                category,
                                action_name,
                                param
                            )
                        )

                        # --------------------------------------------------
                        # Support either boolean or tuple return
                        # --------------------------------------------------

                        if isinstance(
                            execution_result,
                            tuple
                        ):

                            executed = bool(
                                execution_result[0]
                            )

                        else:

                            executed = bool(
                                execution_result
                            )

                    except Exception as e:

                        print(
                            "[PREDICTOR] "
                            f"Action execution error: {e}"
                        )

                        executed = False

                    if executed:

                        self._last_fired_gesture = (
                            stable_gesture
                        )

                        self._last_fired_time = (
                            now
                        )

                        try:

                            self.db_manager.log_event(
                                self.user_id,
                                "INFO",
                                f"Triggered Action: "
                                f"{action_desc} "
                                f"via '{stable_gesture}'"
                            )

                        except Exception:
                            pass

                else:

                    action_desc = (
                        f"{action_desc} "
                        "(cooldown)"
                    )

        # ==================================================
        # FINAL RESULT
        # ==================================================

        return {
            "gesture": stable_gesture,
            "confidence": confidence,
            "action": action_desc,
            "executed": executed
        }