"""Remove the gyro bias from sessions recorded while the wand had skipped its calibration.

Bias at rest was measured from each session's raw stream (still windows: |a| = 1 g, gyro steady).
right-174142 has no stream; it ran on the same boot as left-174047, so it gets that bias.
"""
import csv
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data_stream"
SESSION_BIAS_DPS = {
    ("down", "164531"): (-24.9, -2.7, -0.4),
    ("idle", "171311"): (-26.1, -2.9, -0.3),
    ("left", "174047"): (-25.4, -3.6, -0.3),
    ("right", "174142"): (-25.4, -3.6, -0.3),
}
GYRO_COLUMNS = ("gx_dps", "gy_dps", "gz_dps")


def main():
    for (label, session), bias in SESSION_BIAS_DPS.items():
        files = sorted((DATA / label).glob(f"{label}-*-{session}-s*.csv"))
        for path in files:
            rows = list(csv.DictReader(path.open()))
            fields = list(rows[0].keys())
            for row in rows:
                for column, offset in zip(GYRO_COLUMNS, bias):
                    row[column] = f"{float(row[column]) - offset:g}"
            with path.open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
        print(f"{label}-{session}: {len(files)} files corrected by {bias}")


if __name__ == "__main__":
    main()