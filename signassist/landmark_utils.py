import numpy as np


# ==========================================================
# NORMALIZE ONE HAND
# ==========================================================

def normalize_landmarks(landmarks_2d_or_3d):
    """
    Normalize 21 hand landmarks.

    Steps:
        1. Convert to numpy
        2. Move wrist to origin
        3. Scale according to hand size
        4. Flatten to feature vector

    Output:
        21 * 3 = 63 features
    """

    pts = np.asarray(
        landmarks_2d_or_3d,
        dtype=np.float32
    )

    if pts.ndim != 2:
        raise ValueError(
            "Landmarks must be a 2D array."
        )

    if pts.shape[0] != 21:
        raise ValueError(
            "Exactly 21 landmarks are required."
        )

    if pts.shape[1] not in (2, 3):
        raise ValueError(
            "Landmarks must contain 2 or 3 coordinates."
        )

    # ------------------------------------------------------
    # Wrist = origin
    # ------------------------------------------------------

    wrist = pts[0].copy()

    relative_pts = (
        pts - wrist
    )

    # ------------------------------------------------------
    # Hand scale
    # ------------------------------------------------------

    distances = np.linalg.norm(
        relative_pts,
        axis=1
    )

    max_dist = float(
        np.max(distances)
    )

    if max_dist < 1e-6:

        return relative_pts.flatten()

    # ------------------------------------------------------
    # Scale normalization
    # ------------------------------------------------------

    normalized_pts = (
        relative_pts / max_dist
    )

    return normalized_pts.flatten()


# ==========================================================
# NORMALIZED MATRIX
# ==========================================================

def normalize_landmarks_matrix(
    landmarks_2d_or_3d
):
    """
    Same normalization as normalize_landmarks(),
    but returns shape (21, 2/3).
    """

    pts = np.asarray(
        landmarks_2d_or_3d,
        dtype=np.float32
    )

    if pts.ndim != 2:
        raise ValueError(
            "Landmarks must be a 2D array."
        )

    if pts.shape[0] != 21:
        raise ValueError(
            "Exactly 21 landmarks are required."
        )

    if pts.shape[1] not in (2, 3):
        raise ValueError(
            "Landmarks must contain 2 or 3 coordinates."
        )

    wrist = pts[0].copy()

    relative_pts = (
        pts - wrist
    )

    distances = np.linalg.norm(
        relative_pts,
        axis=1
    )

    max_dist = float(
        np.max(distances)
    )

    if max_dist < 1e-6:

        return relative_pts

    return (
        relative_pts / max_dist
    )


# ==========================================================
# HAND SIZE
# ==========================================================

def _hand_scale(landmarks):

    pts = np.asarray(
        landmarks,
        dtype=np.float32
    )

    wrist = pts[0]

    relative = (
        pts - wrist
    )

    distances = np.linalg.norm(
        relative,
        axis=1
    )

    scale = float(
        np.max(distances)
    )

    return max(
        scale,
        1e-6
    )


# ==========================================================
# TWO-HAND FEATURES
# ==========================================================

def extract_two_hand_features(
    hand1_landmarks,
    hand2_landmarks=None
):
    """
    Creates the final KNN feature vector.

    One-hand input:

        Hand 1 = 63
        Hand 2 = 63 zeros
        Wrist distance = 0

        TOTAL = 127 features

    Two-hand input:

        Hand 1 = 63
        Hand 2 = 63
        Normalized wrist distance = 1

        TOTAL = 127 features
    """

    # ------------------------------------------------------
    # First hand
    # ------------------------------------------------------

    h1_norm = normalize_landmarks(
        hand1_landmarks
    )

    # ------------------------------------------------------
    # Second hand
    # ------------------------------------------------------

    if hand2_landmarks is not None:

        h2_norm = normalize_landmarks(
            hand2_landmarks
        )

        # --------------------------------------------------
        # IMPORTANT:
        # Do NOT use raw pixel wrist distance.
        # Normalize it according to hand size.
        # --------------------------------------------------

        w1 = np.asarray(
            hand1_landmarks[0],
            dtype=np.float32
        )

        w2 = np.asarray(
            hand2_landmarks[0],
            dtype=np.float32
        )

        raw_wrist_distance = float(
            np.linalg.norm(
                w1 - w2
            )
        )

        scale1 = _hand_scale(
            hand1_landmarks
        )

        scale2 = _hand_scale(
            hand2_landmarks
        )

        reference_scale = max(
            (scale1 + scale2) / 2.0,
            1e-6
        )

        wrist_dist = (
            raw_wrist_distance
            /
            reference_scale
        )

    else:

        h2_norm = np.zeros_like(
            h1_norm
        )

        wrist_dist = 0.0

    # ------------------------------------------------------
    # Final feature vector
    # ------------------------------------------------------

    features = np.hstack(
        [
            h1_norm,
            h2_norm,
            [wrist_dist]
        ]
    )

    return np.asarray(
        features,
        dtype=np.float32
    )