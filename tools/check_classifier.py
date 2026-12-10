import os
import subprocess
import sys
from pathlib import Path

import numpy as np

import train_gestures as tg

ROOT = Path(__file__).resolve().parent.parent
COMPILER = Path(r"C:\msys64\mingw64\bin\g++.exe")
BINARY = ROOT / "tools" / "classifier_host.exe"
CONFIDENCE_TOLERANCE = 1e-4
ENV = {**os.environ, "PATH": str(COMPILER.parent) + os.pathsep + os.environ["PATH"]}


def build():
    command = [str(COMPILER), "-O2", "-std=c++17", "-I", str(ROOT / "wand" / "src"),
               str(ROOT / "tools" / "classifier_host.cpp"), str(ROOT / "wand" / "src" / "classifier.cpp"),
               "-o", str(BINARY)]
    subprocess.run(command, check=True, env=ENV)


def load_exported_model():
    text = (ROOT / "wand" / "src" / "gesture_model.h").read_text(encoding="utf-8")
    params = {}
    for name, key in (("MEAN", "mean"), ("STD", "std"), ("W1", "w1"), ("B1", "b1"), ("W2", "w2"), ("B2", "b2")):
        body = text.split(f"constexpr float {name}[] = {{")[1].split("};")[0]
        params[key] = np.array([float(v.rstrip("f")) for v in body.split(",")], dtype=np.float32)
    features = params["mean"].size
    classes = params["b2"].size
    params["w1"] = params["w1"].reshape(features, -1)
    params["w2"] = params["w2"].reshape(-1, classes)
    return params


BATCH_SIZE = 50


def main():
    build()
    files = sorted(p for label in tg.LABELS for folder in tg.FOLDERS[label]
                   for p in (tg.DATA_DIR / folder).glob("*.csv"))
    output = []
    # Windows caps a command line near 32 KB, so pass the files in batches
    for start in range(0, len(files), BATCH_SIZE):
        batch = [str(p) for p in files[start:start + BATCH_SIZE]]
        output += subprocess.run([str(BINARY)] + batch, check=True, capture_output=True, text=True,
                                 env=ENV).stdout.splitlines()
    params = load_exported_model()
    mismatches = 0
    correct = 0
    for path, line in zip(files, output):
        _, label, confidence = line.rsplit(",", 2)
        probs = tg.predict(params, tg.extract(tg.load_segment(path))[None])[0]
        same_label = int(label) == int(probs.argmax())
        close = abs(float(confidence) - float(probs.max())) < CONFIDENCE_TOLERANCE
        if not (same_label and close):
            mismatches += 1
            print(f"mismatch {path.name}: c++ {label} {confidence}, python {probs.argmax()} {probs.max():.6f}")
        correct += int(label) == next(i for i, name in enumerate(tg.LABELS) if path.parent.name in tg.FOLDERS[name])
    print(f"{len(files)} files, {mismatches} mismatches between C++ and Python, "
          f"{correct}/{len(files)} match the recorded label (training data, not a test score)")
    sys.exit(1 if mismatches else 0)


if __name__ == "__main__":
    main()
