import argparse
import csv
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data_stream"
HEADER_OUT = ROOT / "wand" / "src" / "gesture_model.h"
LABELS = ["idle", "circle", "flick"]
# folders under data_stream that feed each label; the up/down recordings of 26/11 are left out on purpose:
# that session flicked and then held still, so most segments run 1.5 s and taught the model that long motions are flicks
FOLDERS = {"idle": ["idle"], "circle": ["circle"], "flick": ["flick"]}
CHANNELS = ["ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"]
ACCEL_SCALE_G = 4.0
GYRO_SCALE_DPS = 500.0
SAMPLE_PERIOD_S = 0.01
ANGLE_SCALE_DEG = 90.0
HIDDEN = 24
EPOCHS = 400
LEARNING_RATE = 0.01
WEIGHT_DECAY = 1e-4
AUGMENT_COPIES = 8
FOLDS = 5
SEEDS = (1, 2, 3, 4, 5)
FINAL_SEED = 7


def load_segment(path):
    rows = list(csv.DictReader(path.open()))
    return np.array([[float(row[name]) for name in CHANNELS] for row in rows], dtype=np.float32)


def load_dataset():
    segments, labels = [], []
    for index, label in enumerate(LABELS):
        for folder in FOLDERS[label]:
            for path in sorted((DATA_DIR / folder).glob("*.csv")):
                segments.append(load_segment(path))
                labels.append(index)
    return segments, np.array(labels)


def resample(segment, length):
    source = np.linspace(0.0, 1.0, len(segment))
    target = np.linspace(0.0, 1.0, length)
    return np.stack([np.interp(target, source, segment[:, c]) for c in range(segment.shape[1])], axis=1)


def augment(segment, rng):
    length = len(segment)
    start = rng.integers(0, max(1, length // 10) + 1)
    end = length - rng.integers(0, max(1, length // 10) + 1)
    cropped = segment[start:max(end, start + 4)]
    stretched = resample(cropped, max(8, int(len(cropped) * rng.uniform(0.8, 1.25))))
    scaled = stretched * rng.uniform(0.85, 1.15)
    return (scaled + rng.normal(0.0, 0.02, scaled.shape) * np.array([1, 1, 1, 20, 20, 20])).astype(np.float32)


def extract(segment):
    accel = segment[:, :3] / ACCEL_SCALE_G
    gyro = segment[:, 3:] / GYRO_SCALE_DPS
    length = len(segment)
    parts = []
    for block in (accel, gyro):
        parts += [block.mean(0), block.std(0), block.min(0), block.max(0)]
        parts += [np.argmax(block, 0) / length, np.argmin(block, 0) / length]
    parts.append(segment[:, 3:].sum(0) * SAMPLE_PERIOD_S / ANGLE_SCALE_DEG)
    parts += [accel[0], accel[-1]]
    return np.concatenate(parts).astype(np.float32)


def build(segments, labels, rng, copies):
    xs, ys = [], []
    for segment, label in zip(segments, labels):
        xs.append(extract(segment))
        ys.append(label)
        for _ in range(copies):
            xs.append(extract(augment(segment, rng)))
            ys.append(label)
    return np.array(xs), np.array(ys)


def softmax(z):
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def train(x, y, rng):
    mean, std = x.mean(0), x.std(0) + 1e-6
    x = (x - mean) / std
    inputs = x.shape[1]
    params = {
        "w1": rng.normal(0, np.sqrt(2 / inputs), (inputs, HIDDEN)).astype(np.float32),
        "b1": np.zeros(HIDDEN, np.float32),
        "w2": rng.normal(0, np.sqrt(2 / HIDDEN), (HIDDEN, len(LABELS))).astype(np.float32),
        "b2": np.zeros(len(LABELS), np.float32),
    }
    moments = {k: (np.zeros_like(v), np.zeros_like(v)) for k, v in params.items()}
    onehot = np.eye(len(LABELS))[y]
    for step in range(1, EPOCHS + 1):
        hidden = np.maximum(0, x @ params["w1"] + params["b1"])
        probs = softmax(hidden @ params["w2"] + params["b2"])
        grad_out = (probs - onehot) / len(x)
        grads = {"w2": hidden.T @ grad_out + WEIGHT_DECAY * params["w2"], "b2": grad_out.sum(0)}
        grad_hidden = (grad_out @ params["w2"].T) * (hidden > 0)
        grads["w1"] = x.T @ grad_hidden + WEIGHT_DECAY * params["w1"]
        grads["b1"] = grad_hidden.sum(0)
        for key, grad in grads.items():
            m, v = moments[key]
            m[:] = 0.9 * m + 0.1 * grad
            v[:] = 0.999 * v + 0.001 * grad ** 2
            params[key] -= LEARNING_RATE * (m / (1 - 0.9 ** step)) / (np.sqrt(v / (1 - 0.999 ** step)) + 1e-8)
    params["mean"], params["std"] = mean.astype(np.float32), std.astype(np.float32)
    return params


def predict(params, x):
    hidden = np.maximum(0, ((x - params["mean"]) / params["std"]) @ params["w1"] + params["b1"])
    return softmax(hidden @ params["w2"] + params["b2"])


def cross_validate(segments, labels, seed):
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(labels))
    stratified = order[np.argsort(labels[order], kind="stable")]
    fold_of = np.empty(len(labels), int)
    fold_of[stratified] = np.arange(len(labels)) % FOLDS
    confusion = np.zeros((len(LABELS), len(LABELS)), int)
    for fold in range(FOLDS):
        train_idx = np.where(fold_of != fold)[0]
        test_idx = np.where(fold_of == fold)[0]
        x, y = build([segments[i] for i in train_idx], labels[train_idx], rng, AUGMENT_COPIES)
        params = train(x, y, rng)
        test_x = np.array([extract(segments[i]) for i in test_idx])
        for truth, guess in zip(labels[test_idx], predict(params, test_x).argmax(1)):
            confusion[truth, guess] += 1
    return confusion


def write_header(params, path):
    def array(name, values):
        flat = ", ".join(f"{v:.7g}f" for v in np.asarray(values).reshape(-1))
        return f"constexpr float {name}[] = {{{flat}}};\n"

    lines = [
        "#pragma once\n\n",
        "#include <cstddef>\n\n",
        "namespace gesture_model {\n\n",
        f"constexpr size_t FEATURES = {params['w1'].shape[0]};\n",
        f"constexpr size_t HIDDEN = {HIDDEN};\n",
        f"constexpr size_t CLASSES = {len(LABELS)};\n",
        f"constexpr float ACCEL_SCALE_G = {ACCEL_SCALE_G}f;\n",
        f"constexpr float GYRO_SCALE_DPS = {GYRO_SCALE_DPS}f;\n",
        f"constexpr float SAMPLE_PERIOD_S = {SAMPLE_PERIOD_S}f;\n",
        f"constexpr float ANGLE_SCALE_DEG = {ANGLE_SCALE_DEG}f;\n",
        "constexpr const char *LABELS[] = {" + ", ".join(f'"{label}"' for label in LABELS) + "};\n\n",
        array("MEAN", params["mean"]),
        array("STD", params["std"]),
        array("W1", params["w1"]),
        array("B1", params["b1"]),
        array("W2", params["w2"]),
        array("B2", params["b2"]),
        "\n}\n",
    ]
    path.write_text("".join(lines), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Train the gesture classifier and export it for the wand")
    parser.add_argument("--no-export", action="store_true")
    args = parser.parse_args()
    segments, labels = load_dataset()
    print(f"{len(labels)} samples: " + ", ".join(f"{l} {int((labels == i).sum())}" for i, l in enumerate(LABELS)))
    total = np.zeros((len(LABELS), len(LABELS)), int)
    accuracies = []
    for seed in SEEDS:
        confusion = cross_validate(segments, labels, seed)
        accuracies.append(np.trace(confusion) / confusion.sum())
        total += confusion
    print(f"{FOLDS}-fold accuracy over {len(SEEDS)} splits: mean {np.mean(accuracies):.3f}, "
          f"min {min(accuracies):.3f}, max {max(accuracies):.3f}")
    print("rows = true, columns = predicted: " + " ".join(LABELS))
    for label, row in zip(LABELS, total):
        print(f"{label:>6} " + " ".join(f"{n:5d}" for n in row))
    if args.no_export:
        return
    rng = np.random.default_rng(FINAL_SEED)
    x, y = build(segments, labels, rng, AUGMENT_COPIES)
    params = train(x, y, rng)
    write_header(params, HEADER_OUT)
    size = sum(v.size for v in params.values())
    print(f"exported {HEADER_OUT.name}: {size} floats, {size * 4} bytes")


if __name__ == "__main__":
    main()
