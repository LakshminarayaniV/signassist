import cv2
import mediapipe as mp


# ============================================================
# MediaPipe Landmark Index Constants
# ============================================================

WRIST = 0

THUMB_CMC = 1
THUMB_MCP = 2
THUMB_IP = 3
THUMB_TIP = 4

INDEX_MCP = 5
INDEX_PIP = 6
INDEX_DIP = 7
INDEX_TIP = 8

MIDDLE_MCP = 9
MIDDLE_PIP = 10
MIDDLE_DIP = 11
MIDDLE_TIP = 12

RING_MCP = 13
RING_PIP = 14
RING_DIP = 15
RING_TIP = 16

PINKY_MCP = 17
PINKY_PIP = 18
PINKY_DIP = 19
PINKY_TIP = 20


class HandDetector:
    """
    OpenCV + MediaPipe hand detector.

    Supports:
        - Single hand detection
        - Two hand detection
        - 21 landmarks per hand
        - 3D landmark coordinates
        - Optional landmark drawing
    """

    def __init__(
        self,
        mode=False,
        max_hands=2,
        detection_con=0.6,
        track_con=0.6
    ):
        self.mode = mode
        self.max_hands = max_hands
        self.detection_con = detection_con
        self.track_con = track_con

        # MediaPipe Hands
        self.mp_hands = mp.solutions.hands

        self.hands = self.mp_hands.Hands(
            static_image_mode=self.mode,
            max_num_hands=self.max_hands,
            min_detection_confidence=self.detection_con,
            min_tracking_confidence=self.track_con
        )

        # Drawing utilities
        self.mp_draw = mp.solutions.drawing_utils
        self.mp_styles = mp.solutions.drawing_styles

        # Always initialize results
        self.results = None

    # ============================================================
    # FIND HANDS
    # ============================================================

    def find_hands(self, img, draw=True):
        """
        Detect hands from a BGR OpenCV image.

        Returns:
            Same image, optionally with landmarks drawn.
        """

        if img is None:
            return img

        # Convert BGR -> RGB for MediaPipe
        img_rgb = cv2.cvtColor(
            img,
            cv2.COLOR_BGR2RGB
        )

        # MediaPipe processing
        self.results = self.hands.process(img_rgb)

        # Draw landmarks if requested
        if (
            self.results is not None
            and self.results.multi_hand_landmarks
            and draw
        ):

            for hand_lms in self.results.multi_hand_landmarks:

                self.mp_draw.draw_landmarks(
                    img,
                    hand_lms,
                    self.mp_hands.HAND_CONNECTIONS,
                    self.mp_styles.get_default_hand_landmarks_style(),
                    self.mp_styles.get_default_hand_connections_style()
                )

        return img

    # ============================================================
    # FIND ONE HAND POSITION
    # ============================================================

    def find_position(self, img, hand_no=0):
        """
        Return landmarks for one detected hand.

        Format:

        [
            [x, y, z],
            [x, y, z],
            ...
        ]

        Total = 21 landmarks.
        """

        lm_list = []

        if (
            self.results is None
            or not self.results.multi_hand_landmarks
        ):
            return lm_list

        if hand_no >= len(self.results.multi_hand_landmarks):
            return lm_list

        target_hand = self.results.multi_hand_landmarks[hand_no]

        h, w = img.shape[:2]

        for lm in target_hand.landmark:

            cx = int(lm.x * w)
            cy = int(lm.y * h)
            cz = lm.z

            lm_list.append([
                cx,
                cy,
                cz
            ])

        return lm_list

    # ============================================================
    # GET ALL HANDS
    # ============================================================

    def get_all_hands_landmarks(self, img):
        """
        Return landmarks for all detected hands.

        Example:

        [
            [
                [x, y, z],
                ...
                21 landmarks
            ],

            [
                [x, y, z],
                ...
                21 landmarks
            ]
        ]
        """

        all_hands = []

        if (
            self.results is None
            or not self.results.multi_hand_landmarks
        ):
            return all_hands

        h, w = img.shape[:2]

        for hand_lms in self.results.multi_hand_landmarks:

            lm_list = []

            for lm in hand_lms.landmark:

                cx = int(lm.x * w)
                cy = int(lm.y * h)
                cz = lm.z

                lm_list.append([
                    cx,
                    cy,
                    cz
                ])

            all_hands.append(lm_list)

        return all_hands

    # ============================================================
    # NUMBER OF DETECTED HANDS
    # ============================================================

    def get_hand_count(self):
        """
        Return number of detected hands.
        """

        if (
            self.results is None
            or not self.results.multi_hand_landmarks
        ):
            return 0

        return len(
            self.results.multi_hand_landmarks
        )

    # ============================================================
    # CLOSE MEDIAPIPE
    # ============================================================

    def close(self):
        """
        Release MediaPipe resources.
        """

        try:
            self.hands.close()
        except Exception:
            pass