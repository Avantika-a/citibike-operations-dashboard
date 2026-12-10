"""Download Citi Bike trip data from the public S3 bucket.

    python scripts/download_data.py                 # Jersey City, October 2024 (default, ~4 MB)
    python scripts/download_data.py JC-202409       # another Jersey City month

Jersey City / Hoboken files are small enough for a laptop. NYC monthly files are 100s of MB;
DuckDB can handle them, but downloads take a while.
"""
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


def weather(start="2024-07-01", end="2024-10-31"):
    """Hourly observed weather for Jersey City from Open-Meteo's free archive API (no key needed)."""
    url = ("https://archive-api.open-meteo.com/v1/archive?latitude=40.72&longitude=-74.05"
           f"&start_date={start}&end_date={end}&hourly=temperature_2m,precipitation,wind_speed_10m,relative_humidity_2m"
           "&timezone=America%2FNew_York&format=csv")
    out = RAW / "history" / "weather_jersey_city.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url) as r:
        out.write_bytes(r.read())
    print(f"  -> {out.name}")


def main(names, dest=RAW):
    dest.mkdir(parents=True, exist_ok=True)
    for name in names:
        url = f"https://s3.amazonaws.com/tripdata/{name}-citibike-tripdata.csv.zip"
        print(f"downloading {url}")
        with urllib.request.urlopen(url) as r:
            z = zipfile.ZipFile(io.BytesIO(r.read()))
        for member in z.namelist():
            if member.endswith(".csv") and not member.startswith("__MACOSX"):
                z.extract(member, dest)
                print(f"  -> {member}")


if __name__ == "__main__":
    if sys.argv[1:]:
        main(sys.argv[1:])
    else:
        main(["JC-202410"])                                     # dashboard month
        main(["JC-202407", "JC-202408", "JC-202409"], RAW / "history")   # extra history for the forecast model
        weather()
