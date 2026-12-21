import json
import math
import sys
from pathlib import Path

import numpy as np

# Ensure signassist/ is importable whether loaded as `sync.sample_sync` or `signassist.sync.sample_sync`
_SIGNASSIST_DIR = str(Path(__file__).resolve().parent.parent)
if _SIGNASSIST_DIR not in sys.path:
    sys.path.insert(0, _SIGNASSIST_DIR)

from landmark_utils import extract_two_hand_features  # noqa: E402


COORDINATE_SPACE_PIXEL_V2 = "pixel_int_z_float"
COORDINATE_SPACE_NORMALIZED = "normalized_unit"
MIN_CAPTURE_DIM = 16
MAX_CAPTURE_DIM = 16384


def _validate_capture_dim(val, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be a positive integer.")
    if not (MIN_CAPTURE_DIM <= val <= MAX_CAPTURE_DIM):
        raise ValueError(f"{name} must be between {MIN_CAPTURE_DIM} and {MAX_CAPTURE_DIM}.")
    return val


def validate_v2_sample_payload(
    landmarks_json,
    coordinate_space: str,
    capture_width,
    capture_height,
) -> bool:
    """
    Validates that a sample strictly conforms to lossless Sample Sync v2
    (`pixel_int_z_float`) with verified capture dimensions.
    """
    if coordinate_space != COORDINATE_SPACE_PIXEL_V2:
        raise ValueError(
            f"Unsupported coordinate_space for lossless Phase 1 sync: {coordinate_space!r}"
        )

    w = _validate_capture_dim(capture_width, "capture_width")
    h = _validate_capture_dim(capture_height, "capture_height")

    if not isinstance(landmarks_json, list) or len(landmarks_json) not in (1, 2):
        raise ValueError("landmarks_json must contain 1 or 2 hand detections.")

    for hand_idx, hand in enumerate(landmarks_json):
        if not isinstance(hand, list) or len(hand) != 21:
            raise ValueError(f"Hand {hand_idx} must contain exactly 21 landmarks.")
        for pt_idx, pt in enumerate(hand):
            if not isinstance(pt, (list, tuple)) or len(pt) != 3:
                raise ValueError(f"Hand {hand_idx} point {pt_idx} must have 3 coordinates.")
            x, y, z = pt
            if isinstance(x, bool) or not isinstance(x, int):
                raise ValueError(
                    f"Hand {hand_idx} point {pt_idx} x must be integer pixel coordinate."
                )
            if isinstance(y, bool) or not isinstance(y, int):
                raise ValueError(
                    f"Hand {hand_idx} point {pt_idx} y must be integer pixel coordinate."
                )
            if isinstance(z, bool) or not isinstance(z, (int, float)):
                raise ValueError(
                    f"Hand {hand_idx} point {pt_idx} z must be numeric."
                )
            if math.isnan(z) or math.isinf(z) or not (-10.0 <= float(z) <= 10.0):
                raise ValueError(
                    f"Hand {hand_idx} point {pt_idx} z out of finite depth range [-10.0, 10.0]."
                )
            if not (-w <= x <= 2 * w) or not (-h <= y <= 2 * h):
                raise ValueError(
                    f"Hand {hand_idx} point {pt_idx} ({x}, {y}) outside allowed frame margin for {w}x{h}."
                )
    return True


def extract_sample_feature_vector(landmarks_json) -> np.ndarray:
    """
    Computes the exact Phase 1 127D float32 feature vector using `extract_two_hand_features`.
    """
    if not isinstance(landmarks_json, list) or len(landmarks_json) == 0:
        raise ValueError("Sample has no hand landmarks.")
    if len(landmarks_json) >= 2:
        vec = extract_two_hand_features(landmarks_json[0], landmarks_json[1])
    else:
        vec = extract_two_hand_features(landmarks_json[0], None)
    arr = np.asarray(vec, dtype=np.float32)
    if arr.shape != (127,) or np.isnan(arr).any() or np.isinf(arr).any():
        raise ValueError("Extracted feature vector is invalid (expected finite shape (127,)).")
    return arr


def _make_synthetic_hand(origin_x: int, origin_y: int, scale: int, z_base: float) -> list:
    return [
        [
            int(origin_x + ((i * 7) % 5 - 2) * scale + i * 2),
            int(origin_y + ((i * 3) % 5 - 2) * scale - i * 3),
            float(z_base + (i - 10) * 0.004321),
        ]
        for i in range(21)
    ]


def verify_mathematical_and_knn_parity() -> bool:
    """
    Deterministic fail-closed runtime self-check proving:
    1. Exact JSON roundtrip preservation of pixel (x, y) + float32 z + dimensions.
    2. Zero drift (`max_abs_diff == 0.0`) on Phase 1 127D feature extraction across
       single-hand, dual-hand, and off-frame edge landmarks.
    3. Identical KNN distance-weighted neighbor prediction before and after wire serialization.
    """
    try:
        from sklearn.neighbors import KNeighborsClassifier

        # Construct deterministic multi-class dataset (1-hand + 2-hand + off-frame)
        raw_cases = [
            ([_make_synthetic_hand(300, 240, 10, -0.02)], 640, 480, "HELLO"),
            ([_make_synthetic_hand(304, 243, 10, -0.021)], 640, 480, "HELLO"),
            ([_make_synthetic_hand(296, 237, 10, -0.019)], 640, 480, "HELLO"),
            (
                [
                    [[-41, 650, -0.087654321] if idx == 8 else pt for idx, pt in enumerate(_make_synthetic_hand(160, 280, 16, -0.04))],
                    _make_synthetic_hand(820, 290, 16, 0.0123456),
                ],
                1280,
                720,
                "TWO_HAND",
            ),
            (
                [
                    [[-39, 648, -0.086] if idx == 8 else pt for idx, pt in enumerate(_make_synthetic_hand(163, 282, 16, -0.041))],
                    _make_synthetic_hand(822, 292, 16, 0.012),
                ],
                1280,
                720,
                "TWO_HAND",
            ),
            (
                [
                    [[-43, 652, -0.089] if idx == 8 else pt for idx, pt in enumerate(_make_synthetic_hand(158, 278, 16, -0.039))],
                    _make_synthetic_hand(818, 288, 16, 0.013),
                ],
                1280,
                720,
                "TWO_HAND",
            ),
        ]

        feats_orig = []
        feats_wire = []
        labels = []

        for lm, w, h, label in raw_cases:
            validate_v2_sample_payload(lm, COORDINATE_SPACE_PIXEL_V2, w, h)
            f0 = extract_sample_feature_vector(lm)

            wire_json = json.dumps(
                {
                    "coordinate_space": COORDINATE_SPACE_PIXEL_V2,
                    "capture_width": w,
                    "capture_height": h,
                    "landmarks_json": lm,
                },
                separators=(",", ":"),
            )
            parsed = json.loads(wire_json)
            validate_v2_sample_payload(
                parsed["landmarks_json"],
                parsed["coordinate_space"],
                parsed["capture_width"],
                parsed["capture_height"],
            )
            f1 = extract_sample_feature_vector(parsed["landmarks_json"])

            if not np.array_equal(f0, f1):
                return False

            feats_orig.append(f0)
            feats_wire.append(f1)
            labels.append(label)

        X_orig = np.asarray(feats_orig, dtype=np.float32)
        X_wire = np.asarray(feats_wire, dtype=np.float32)
        y = np.asarray(labels)

        clf_orig = KNeighborsClassifier(n_neighbors=3, weights="distance", metric="euclidean")
        clf_orig.fit(X_orig, y)
        clf_wire = KNeighborsClassifier(n_neighbors=3, weights="distance", metric="euclidean")
        clf_wire.fit(X_wire, y)

        pred_orig = clf_orig.predict(X_orig)
        pred_wire = clf_wire.predict(X_wire)
        prob_orig = clf_orig.predict_proba(X_orig)
        prob_wire = clf_wire.predict_proba(X_wire)

        if not np.array_equal(pred_orig, pred_wire):
            return False
        if not np.allclose(prob_orig, prob_wire, atol=0.0, rtol=0.0):
            return False

        return True
    except Exception:
        return False


class SampleSyncService:
    """
    Parity-gated Sample Sync v2 helper:
    - Enforces lossless `pixel_int_z_float` + `(capture_width, capture_height)` compatibility.
    - Leaves historical (`capture_width IS NULL`) and orphan samples strictly local-only.
    - Excludes foreign `normalized_unit` REST samples from Phase 1 pixel KNN training.
    """

    def __init__(self, db_manager):
        self.db_manager = db_manager
        self._parity_verified = None

    def is_parity_verified(self, force_recheck: bool = False) -> bool:
        if self._parity_verified is None or force_recheck:
            self._parity_verified = verify_mathematical_and_knn_parity()
        return bool(self._parity_verified)

    @staticmethod
    def build_push_payload(
        gesture_uuid: str,
        landmarks_json,
        coordinate_space: str,
        capture_width: int,
        capture_height: int,
        image_path: str = "",
    ) -> dict:
        validate_v2_sample_payload(
            landmarks_json,
            coordinate_space=coordinate_space,
            capture_width=capture_width,
            capture_height=capture_height,
        )
        return {
            "gesture_uuid": str(gesture_uuid),
            "landmarks_json": landmarks_json,
            "coordinate_space": coordinate_space,
            "capture_width": int(capture_width),
            "capture_height": int(capture_height),
            "image_path": image_path or "",
        }

    @staticmethod
    def resolve_server_gesture_id(client, gesture_uuid: str, max_pages: int = 20):
        target_uuid = str(gesture_uuid)
        for page in range(1, max_pages + 1):
            resp = client.list_gestures(page=page, page_size=100)
            results = resp.get("results") if isinstance(resp, dict) else resp
            for item in results or []:
                if str(item.get("uuid")) == target_uuid:
                    return item.get("id")
            if not isinstance(resp, dict) or not resp.get("next"):
                break
        return None

    def pull_samples_for_gesture(
        self, local_user_id: int, client, gesture_uuid: str, max_pages: int = 50
    ) -> dict:
        if not self.is_parity_verified():
            raise RuntimeError(
                "Sample Sync v2 disabled: mathematical/feature/KNN parity verification failed."
            )

        with self.db_manager.get_connection() as conn:
            g_row = conn.execute(
                "SELECT id FROM gestures WHERE uuid = ? AND user_id = ? AND is_deleted = 0",
                (str(gesture_uuid), local_user_id),
            ).fetchone()
        if not g_row:
            return {"pulled": 0, "already_present": 0, "skipped_incompatible": 0}
        local_gesture_id = g_row["id"]

        server_gid = self.resolve_server_gesture_id(client, gesture_uuid)
        if server_gid is None:
            return {"pulled": 0, "already_present": 0, "skipped_incompatible": 0}

        pulled = 0
        already_present = 0
        skipped_incompatible = 0

        for page in range(1, max_pages + 1):
            resp = client.list_gesture_samples(server_gid, page=page, page_size=100)
            results = resp.get("results") if isinstance(resp, dict) else resp
            if not results:
                break

            with self.db_manager.get_connection() as conn:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.cursor()
                for item in results:
                    s_uuid = item.get("uuid")
                    if not s_uuid:
                        skipped_incompatible += 1
                        continue
                    existing = cur.execute(
                        """
                        SELECT s.id
                        FROM gesture_samples s
                        INNER JOIN gestures g ON s.gesture_id = g.id
                        WHERE s.uuid = ? AND g.user_id = ?
                        """,
                        (str(s_uuid), local_user_id),
                    ).fetchone()
                    if existing:
                        already_present += 1
                        continue

                    coord_space = item.get("coordinate_space")
                    cap_w = item.get("capture_width")
                    cap_h = item.get("capture_height")
                    lm = item.get("landmarks_json")

                    try:
                        validate_v2_sample_payload(lm, coord_space, cap_w, cap_h)
                        extract_sample_feature_vector(lm)
                    except ValueError:
                        skipped_incompatible += 1
                        continue

                    cur.execute(
                        """
                        INSERT INTO gesture_samples (
                            gesture_id, landmarks_json, image_path, uuid,
                            capture_width, capture_height, coordinate_space,
                            is_deleted, sync_status
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'CLEAN')
                        """,
                        (
                            local_gesture_id,
                            json.dumps(lm, separators=(",", ":")),
                            item.get("image_path") or "",
                            str(s_uuid),
                            int(cap_w),
                            int(cap_h),
                            coord_space,
                        ),
                    )
                    pulled += 1
                conn.commit()

            if not isinstance(resp, dict) or not resp.get("next"):
                break

        return {
            "pulled": pulled,
            "already_present": already_present,
            "skipped_incompatible": skipped_incompatible,
        }
