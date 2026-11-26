"""Train, predict, and evaluate an offline gesture model from labeled CSV clips."""

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from pathlib import Path

from collect_samples import HEADER, LABELS


FEATURES = [
    f"{channel}_{stat}" for channel in HEADER[1:] for stat in ("mean", "std", "range")
]


def recording_features(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        if tuple(next(reader, ())) != HEADER:
            raise ValueError(f"{path.name}: unexpected IMU CSV header")
        times, readings = [], []
        for line_number, row in enumerate(reader, start=2):
            if not row:
                continue
            try:
                if len(row) != len(HEADER):
                    raise ValueError
                timestamp = int(row[0])
                values = tuple(float(value) for value in row[1:])
                if timestamp < 0 or not all(math.isfinite(value) for value in values):
                    raise ValueError
            except ValueError as exc:
                raise ValueError(f"{path.name}: invalid row {line_number}") from exc
            times.append(timestamp)
            readings.append(values)
    if len(readings) < 20 or times[-1] == times[0] or any(
        later < earlier for earlier, later in zip(times, times[1:])
    ):
        raise ValueError(f"{path.name}: need at least 20 samples with increasing timestamps")
    return [
        value for axis in zip(*readings)
        for value in (statistics.fmean(axis), statistics.pstdev(axis), max(axis) - min(axis))
    ]


def dataset(folder):
    if not folder.is_dir():
        raise ValueError(f"Folder not found: {folder}")
    groups = {label: [] for label in LABELS}
    hashes = set()
    for path in sorted(folder.glob("*.csv")):
        label = path.stem.split("_", 1)[0]
        if label not in groups:
            raise ValueError(f"{path.name}: filename must start with idle_, circle_, or flick_")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in hashes:
            raise ValueError(f"{path.name}: duplicate recording")
        groups[label].append(recording_features(path))
        hashes.add(digest)
    return groups, hashes


def center(vectors):
    return [statistics.fmean(column) for column in zip(*vectors)]


def train(folder):
    groups, hashes = dataset(folder)
    for label, vectors in groups.items():
        if len(vectors) < 2:
            raise ValueError(f"Need at least 2 training recordings for {label}; found {len(vectors)}")
    vectors = [row for group in groups.values() for row in group]
    return {
        "version": 1,
        "features": FEATURES,
        "scales": [statistics.pstdev(axis) or 1.0 for axis in zip(*vectors)],
        "centers": {label: center(group) for label, group in groups.items()},
        "training_counts": {label: len(group) for label, group in groups.items()},
        "training_sha256": sorted(hashes),
    }


def validated_vector(vector, *, positive=False):
    return isinstance(vector, list) and len(vector) == len(FEATURES) and all(
        type(value) in (float, int) and math.isfinite(value) and (not positive or value > 0)
        for value in vector
    )


def load_model(path):
    model = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(model, dict) or model.get("version") != 1 or model.get("features") != FEATURES
        or not validated_vector(model.get("scales"), positive=True)
        or not isinstance(model.get("centers"), dict)
        or set(model["centers"]) != set(LABELS)
        or not all(validated_vector(vector) for vector in model["centers"].values())
        or not isinstance(model.get("training_sha256"), list)
        or not all(isinstance(digest, str) for digest in model["training_sha256"])
    ):
        raise ValueError("Unrecognized model file")
    return model


def predict(model, features):
    def distance(label):
        return math.hypot(*(
            (value - mean) / scale
            for value, mean, scale in zip(features, model["centers"][label], model["scales"])
        ))

    return min(LABELS, key=distance)


def evaluate(model, folder):
    groups, hashes = dataset(folder)
    if hashes.intersection(model["training_sha256"]):
        raise ValueError("Evaluation folder contains recordings used for training")
    if not all(groups.values()):
        raise ValueError("Need at least one evaluation recording for each label")
    print("Actual / predicted   " + "  ".join(f"{label:>6}" for label in LABELS))
    correct = total = 0
    for label, group in groups.items():
        counts = dict.fromkeys(LABELS, 0)
        for row in group:
            counts[predict(model, row)] += 1
        print(f"{label:20}" + "  ".join(f"{counts[key]:>6}" for key in LABELS))
        correct += counts[label]
        total += len(group)
    print(f"Accuracy for these evaluation clips: {correct}/{total} ({correct / total:.1%})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    training = modes.add_parser("train")
    training.add_argument("folder", type=Path)
    training.add_argument("model", type=Path)
    prediction = modes.add_parser("predict")
    prediction.add_argument("model", type=Path)
    prediction.add_argument("recording", type=Path)
    evaluation = modes.add_parser("evaluate")
    evaluation.add_argument("model", type=Path)
    evaluation.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        if args.mode == "train":
            model = train(args.folder)
            args.model.parent.mkdir(parents=True, exist_ok=True)
            args.model.write_text(json.dumps(model, indent=2, allow_nan=False) + "\n",
                                  encoding="utf-8")
            print(f"Saved {args.model} with training counts {model['training_counts']}")
        elif args.mode == "predict":
            print(predict(load_model(args.model), recording_features(args.recording)))
        else:
            evaluate(load_model(args.model), args.folder)
    except (OSError, ValueError, ArithmeticError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
