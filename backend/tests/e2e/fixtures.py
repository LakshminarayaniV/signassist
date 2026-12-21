import io
import json
import zipfile
import hashlib
import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile


def create_structured_landmarks(n_hands=2):
    """
    Generates realistic structured raw landmarks:
    One or two hands, 21 points per hand, each point [x, y, z] numeric float in [0.0, 1.0].
    Adheres strictly to GestureSampleSerializer validation (list of hands, each hand is list of 21 [x,y,z] points).
    """
    hands = []
    for h in range(min(max(n_hands, 1), 2)):
        points = []
        for i in range(21):
            x = round(0.01 * (i % 5) + 0.1 * h + 0.2, 4)
            y = round(0.01 * (i // 5) + 0.3, 4)
            z = round(0.005 * (i % 3) + 0.05, 4)
            points.append([x, y, z])
        hands.append(points)
    return hands


def create_valid_npz_package(n_samples=30, n_classes=3, seed=42):
    """
    Generates a valid, secure .npz model package adhering strictly to:
    - Feature dimension: 127 (126 landmark coords + 1 wrist-distance feature).
    - Array shapes: X shape (N, 127) float32, y shape (N,) int32.
    - Contiguous classes 0 to C-1 with at least one sample per class.
    - Canonical metadata dictionary and SHA-256 checksums.
    """
    rng = np.random.RandomState(seed)

    # Ensure each class has equal representation
    samples_per_class = n_samples // n_classes
    y_list = []
    for c in range(n_classes):
        y_list.extend([c] * samples_per_class)
    while len(y_list) < n_samples:
        y_list.append(n_classes - 1)

    y = np.array(y_list, dtype=np.int32)
    # Generate distinct synthetic clusters for each class in 127D feature space
    X = np.zeros((n_samples, 127), dtype=np.float32)
    for i in range(n_samples):
        cls_idx = y[i]
        base_signal = np.sin(np.linspace(cls_idx, cls_idx + 3.14, 127))
        noise = rng.normal(0, 0.05, 127)
        X[i] = (base_signal + noise).astype(np.float32)

    # In-memory NPZ zip container
    npz_buf = io.BytesIO()
    with zipfile.ZipFile(npz_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        # X array
        x_buf = io.BytesIO()
        np.save(x_buf, X, allow_pickle=False)
        zf.writestr("X.npy", x_buf.getvalue())

        # y array
        y_buf = io.BytesIO()
        np.save(y_buf, y, allow_pickle=False)
        zf.writestr("y.npy", y_buf.getvalue())

    weights_bytes = npz_buf.getvalue()
    weights_checksum = hashlib.sha256(weights_bytes).hexdigest()

    label_map = {f"gesture_{c}": c for c in range(n_classes)}
    inv_label_map = {str(c): f"gesture_{c}" for c in range(n_classes)}

    meta_dict = {
        "pipeline_version": "v1-127d",
        "feature_dimension": 127,
        "n_samples": n_samples,
        "n_classes": n_classes,
        "knn_k": 3,
        "knn_weights": "distance",
        "knn_metric": "euclidean",
        "confidence_threshold": 0.65,
        "distance_threshold": 2.5,
        "margin_threshold": 0.15,
        "label_map": label_map,
        "inv_label_map": inv_label_map,
    }
    canonical_meta = json.dumps(meta_dict, sort_keys=True, separators=(",", ":"))
    metadata_checksum = hashlib.sha256(canonical_meta.encode("utf-8")).hexdigest()

    uploaded_file = SimpleUploadedFile(
        name="model.npz",
        content=weights_bytes,
        content_type="application/octet-stream",
    )

    return {
        "file": uploaded_file,
        "weights_bytes": weights_bytes,
        "weights_checksum": weights_checksum,
        "meta_dict": meta_dict,
        "metadata_checksum": metadata_checksum,
        "X": X,
        "y": y,
    }


def create_malicious_npz_package(variant: str):
    """
    Generates malicious or structurally invalid archives for validation boundary testing:
    - 'zip_bomb': high compression ratio exceeding 25:1 limit.
    - 'missing_array': archive missing 'y.npy'.
    - 'nan_values': X array containing NaNs.
    - 'invalid_dim': X array with 126 features instead of 127.
    - 'path_traversal': entry name containing '../'.
    - 'corrupt_zip': raw non-zip bytes.
    """
    buf = io.BytesIO()

    if variant == "corrupt_zip":
        content = b"NOT_A_VALID_ZIP_ARCHIVE_DATA"
        return SimpleUploadedFile("corrupt.npz", content, content_type="application/octet-stream")

    if variant == "zip_bomb":
        # Create uncompressed 2MB buffer of zeros compressed down to tiny bytes (ratio > 50:1)
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("X.npy", b"\x00" * (2 * 1024 * 1024))
            zf.writestr("y.npy", b"\x00" * 1024)
        return SimpleUploadedFile("bomb.npz", buf.getvalue(), content_type="application/octet-stream")

    if variant == "missing_array":
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            x_buf = io.BytesIO()
            np.save(x_buf, np.zeros((10, 127), dtype=np.float32), allow_pickle=False)
            zf.writestr("X.npy", x_buf.getvalue())
        return SimpleUploadedFile("missing_y.npz", buf.getvalue(), content_type="application/octet-stream")

    if variant == "nan_values":
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            X = np.zeros((10, 127), dtype=np.float32)
            X[0, 0] = np.nan
            y = np.zeros(10, dtype=np.int32)
            x_buf = io.BytesIO()
            y_buf = io.BytesIO()
            np.save(x_buf, X, allow_pickle=False)
            np.save(y_buf, y, allow_pickle=False)
            zf.writestr("X.npy", x_buf.getvalue())
            zf.writestr("y.npy", y_buf.getvalue())
        return SimpleUploadedFile("nans.npz", buf.getvalue(), content_type="application/octet-stream")

    if variant == "invalid_dim":
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            # 126 dimensions instead of 127
            X = np.zeros((10, 126), dtype=np.float32)
            y = np.zeros(10, dtype=np.int32)
            x_buf = io.BytesIO()
            y_buf = io.BytesIO()
            np.save(x_buf, X, allow_pickle=False)
            np.save(y_buf, y, allow_pickle=False)
            zf.writestr("X.npy", x_buf.getvalue())
            zf.writestr("y.npy", y_buf.getvalue())
        return SimpleUploadedFile("dim126.npz", buf.getvalue(), content_type="application/octet-stream")

    if variant == "path_traversal":
        with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("../traversal.npy", b"data")
            zf.writestr("y.npy", b"data")
        return SimpleUploadedFile("traversal.npz", buf.getvalue(), content_type="application/octet-stream")

    raise ValueError(f"Unknown variant: {variant}")
