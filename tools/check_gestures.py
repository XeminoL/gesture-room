import csv
import sys
from pathlib import Path

GYRO_LIMIT_DPS = 2000
ACCEL_LIMIT_G = 16
CEILING_RATIO = 0.98


def peak(rows, keys):
    return max(abs(float(row[key])) for row in rows for key in keys)


def main():
    folder = Path(sys.argv[1])
    files = sorted(folder.glob("*.csv"))
    print(f"{len(files)} files in {folder}")
    for path in files:
        rows = list(csv.DictReader(path.open()))
        gyro = peak(rows, ("gx_dps", "gy_dps", "gz_dps"))
        accel = peak(rows, ("ax_g", "ay_g", "az_g"))
        clipped = gyro >= GYRO_LIMIT_DPS * CEILING_RATIO or accel >= ACCEL_LIMIT_G * CEILING_RATIO
        print(f"{path.name:32s} {len(rows):4d} samples  gyro {gyro:5.0f} dps  accel {accel:4.2f} g{'  CLIPPED' if clipped else ''}")


if __name__ == "__main__":
    main()
