"""
cursor_controller.py

Real OS mouse-pointer control using hand landmarks.

Features:
    - Index finger controls cursor
    - Exponential smoothing
    - Active camera zone
    - Left pinch = click
    - Sustained left pinch = drag
    - Thumb + middle finger = right click
    - Hysteresis prevents pinch flickering
    - Click cooldown prevents repeated clicks
"""


import time

import numpy as np
import pyautogui

from landmark_utils import (
    normalize_landmarks_matrix
)

from HandTrackingModule import (
    THUMB_TIP,
    INDEX_TIP,
    MIDDLE_TIP
)


# ----------------------------------------------------------
# PyAutoGUI performance settings
# ----------------------------------------------------------

pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0


class CursorController:

    def __init__(
        self,
        smoothening=3,
        frame_reduction=80,
        click_threshold=0.15,
        click_cooldown=0.5
    ):

        # ==================================================
        # SCREEN
        # ==================================================

        self.screen_w, self.screen_h = (
            pyautogui.size()
        )

        # ==================================================
        # MOVEMENT
        # ==================================================

        self.smoothening = max(
            1,
            int(smoothening)
        )

        self.frame_reduction = max(
            20,
            int(frame_reduction)
        )

        # ==================================================
        # PINCH
        # ==================================================

        self.click_threshold = float(
            click_threshold
        )

        # --------------------------------------------------
        # HYSTERESIS
        #
        # Enter pinch:
        #     distance < click_threshold
        #
        # Release pinch:
        #     distance > release_threshold
        #
        # This prevents flickering.
        # --------------------------------------------------

        self.release_threshold = (
            self.click_threshold + 0.05
        )

        self.click_cooldown = float(
            click_cooldown
        )

        # ==================================================
        # CURSOR STATE
        # ==================================================

        self.prev_x = (
            self.screen_w / 2
        )

        self.prev_y = (
            self.screen_h / 2
        )

        self.curr_x = self.prev_x
        self.curr_y = self.prev_y

        # --------------------------------------------------
        # Do not call Windows mouse movement for tiny
        # movements.
        # --------------------------------------------------

        self._move_skip_threshold_px = 2.0

        # ==================================================
        # CLICK STATE
        # ==================================================

        self.last_click_time = 0.0

        self.last_right_click_time = 0.0

        self.left_pinch_active = False

        self.right_pinch_active = False

        # ==================================================
        # DRAG STATE
        # ==================================================

        self.is_dragging = False

        self.drag_start_time = 0.0

        self.drag_hold_threshold = 0.35

    # ======================================================
    # CONFIGURATION
    # ======================================================

    def configure(
        self,
        smoothening=None,
        frame_reduction=None,
        click_threshold=None,
        click_cooldown=None
    ):

        if smoothening is not None:

            self.smoothening = max(
                1,
                int(smoothening)
            )

        if frame_reduction is not None:

            self.frame_reduction = max(
                20,
                int(frame_reduction)
            )

        if click_threshold is not None:

            self.click_threshold = float(
                click_threshold
            )

            self.release_threshold = (
                self.click_threshold + 0.05
            )

        if click_cooldown is not None:

            self.click_cooldown = float(
                click_cooldown
            )

    # ======================================================
    # RESET
    # ======================================================

    def reset(self):

        # --------------------------------------------------
        # Release mouse if dragging
        # --------------------------------------------------

        if self.is_dragging:

            try:

                pyautogui.mouseUp()

            except Exception:

                pass

        self.is_dragging = False

        self.left_pinch_active = False

        self.right_pinch_active = False

        self.drag_start_time = 0.0

        # Reset cursor starting point
        # to current center.

        self.prev_x = (
            self.screen_w / 2
        )

        self.prev_y = (
            self.screen_h / 2
        )

        self.curr_x = self.prev_x
        self.curr_y = self.prev_y

    # ======================================================
    # MAP CAMERA TO SCREEN
    # ======================================================

    def _map_to_screen(
        self,
        x,
        y,
        frame_w,
        frame_h
    ):

        fr = self.frame_reduction

        # --------------------------------------------------
        # Ensure valid ranges
        # --------------------------------------------------

        x_min = fr
        x_max = max(
            frame_w - fr,
            fr + 1
        )

        y_min = fr
        y_max = max(
            frame_h - fr,
            fr + 1
        )

        # --------------------------------------------------
        # Map camera coordinate to screen
        # --------------------------------------------------

        sx = np.interp(
            x,
            (x_min, x_max),
            (0, self.screen_w - 1)
        )

        sy = np.interp(
            y,
            (y_min, y_max),
            (0, self.screen_h - 1)
        )

        return (
            float(sx),
            float(sy)
        )

    # ======================================================
    # MOVE CURSOR
    # ======================================================

    def move(
        self,
        hand_landmarks,
        frame_w,
        frame_h
    ):

        if (
            not hand_landmarks
            or len(hand_landmarks) < 21
        ):

            return None

        # --------------------------------------------------
        # Index fingertip
        # Landmark 8
        # --------------------------------------------------

        index_tip = (
            hand_landmarks[
                INDEX_TIP
            ]
        )

        target_x, target_y = (
            self._map_to_screen(
                index_tip[0],
                index_tip[1],
                frame_w,
                frame_h
            )
        )

        # ==================================================
        # SMOOTHING
        # ==================================================

        self.curr_x = (
            self.prev_x
            +
            (
                target_x
                -
                self.prev_x
            )
            /
            self.smoothening
        )

        self.curr_y = (
            self.prev_y
            +
            (
                target_y
                -
                self.prev_y
            )
            /
            self.smoothening
        )

        # --------------------------------------------------
        # Clamp
        # --------------------------------------------------

        self.curr_x = float(
            np.clip(
                self.curr_x,
                0,
                self.screen_w - 1
            )
        )

        self.curr_y = float(
            np.clip(
                self.curr_y,
                0,
                self.screen_h - 1
            )
        )

        # ==================================================
        # PERFORMANCE OPTIMIZATION
        # ==================================================

        moved_far_enough = (
            abs(
                self.curr_x
                -
                self.prev_x
            )
            >=
            self._move_skip_threshold_px
            or
            abs(
                self.curr_y
                -
                self.prev_y
            )
            >=
            self._move_skip_threshold_px
        )

        if moved_far_enough:

            try:

                pyautogui.moveTo(
                    int(self.curr_x),
                    int(self.curr_y),
                    _pause=False
                )

            except Exception:

                pass

        self.prev_x = self.curr_x
        self.prev_y = self.curr_y

        return (
            self.curr_x,
            self.curr_y
        )

    # ======================================================
    # DISTANCE
    # ======================================================

    @staticmethod
    def _normalized_distance(
        norm_pts,
        id_a,
        id_b
    ):

        return float(
            np.linalg.norm(
                norm_pts[id_a][:2]
                -
                norm_pts[id_b][:2]
            )
        )

    # ======================================================
    # CLICK / DRAG
    # ======================================================

    def process_clicks(
        self,
        hand_landmarks
    ):

        if (
            not hand_landmarks
            or len(hand_landmarks) < 21
        ):

            return None

        now = time.time()

        # --------------------------------------------------
        # Normalize ONCE
        # --------------------------------------------------

        norm_pts = (
            normalize_landmarks_matrix(
                hand_landmarks
            )
        )

        # --------------------------------------------------
        # Thumb + index
        # --------------------------------------------------

        left_pinch_dist = (
            self._normalized_distance(
                norm_pts,
                THUMB_TIP,
                INDEX_TIP
            )
        )

        # --------------------------------------------------
        # Thumb + middle
        # --------------------------------------------------

        right_pinch_dist = (
            self._normalized_distance(
                norm_pts,
                THUMB_TIP,
                MIDDLE_TIP
            )
        )

        status = None

        # ==================================================
        # LEFT PINCH STATE
        # ==================================================

        if not self.left_pinch_active:

            # --------------------------------------------------
            # Enter pinch
            # --------------------------------------------------

            if (
                left_pinch_dist
                <
                self.click_threshold
            ):

                self.left_pinch_active = True

                self.drag_start_time = now

                status = "Pinch"

        else:

            # --------------------------------------------------
            # Stay active until release threshold is crossed
            # --------------------------------------------------

            if (
                left_pinch_dist
                <
                self.release_threshold
            ):

                # ==============================================
                # DRAG
                # ==============================================

                if (
                    not self.is_dragging
                    and
                    self.drag_start_time > 0
                    and
                    (
                        now
                        -
                        self.drag_start_time
                    )
                    >=
                    self.drag_hold_threshold
                ):

                    try:

                        pyautogui.mouseDown()

                    except Exception:

                        pass

                    self.is_dragging = True

                    status = "Dragging"

                elif self.is_dragging:

                    status = "Dragging"

                else:

                    status = "Pinch"

            else:

                # ==================================================
                # RELEASE
                # ==================================================

                self.left_pinch_active = False

                # --------------------------------------------------
                # Drag release
                # --------------------------------------------------

                if self.is_dragging:

                    try:

                        pyautogui.mouseUp()

                    except Exception:

                        pass

                    self.is_dragging = False

                    status = "Drag Released"

                # --------------------------------------------------
                # Quick pinch = LEFT CLICK
                # --------------------------------------------------

                else:

                    if (
                        now
                        -
                        self.last_click_time
                        >
                        self.click_cooldown
                    ):

                        try:

                            pyautogui.click()

                        except Exception:

                            pass

                        self.last_click_time = now

                        status = "Left Click"

                self.drag_start_time = 0.0

        # ==================================================
        # RIGHT CLICK
        # ==================================================

        # Only allow right click when the left pinch
        # is NOT active.

        if not self.left_pinch_active:

            if not self.right_pinch_active:

                # ----------------------------------------------
                # Enter right pinch
                # ----------------------------------------------

                if (
                    right_pinch_dist
                    <
                    self.click_threshold
                ):

                    self.right_pinch_active = True

                    if (
                        now
                        -
                        self.last_right_click_time
                        >
                        self.click_cooldown
                    ):

                        try:

                            pyautogui.click(
                                button="right"
                            )

                        except Exception:

                            pass

                        self.last_right_click_time = (
                            now
                        )

                        status = "Right Click"

            else:

                # ----------------------------------------------
                # Stay right-pinched
                # ----------------------------------------------

                if (
                    right_pinch_dist
                    <
                    self.release_threshold
                ):

                    pass

                else:

                    self.right_pinch_active = False

        return status