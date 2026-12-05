import csv
import json
import os
import urllib.request
from datetime import datetime, timezone
import boto3

# Source URLs for the CO2 and global temperature datasets
CO2_URL = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_mm_mlo.csv"
TEMP_URL = "https://data.giss.nasa.gov/gistemp/tabledata_v4/GLB.Ts+dSST.csv"

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Initialize the S3 client used to write the processed data file into the configured bucket
s3 = boto3.client("s3")


def fetch(url):
    """Download a remote CSV file and return its contents as UTF-8 text."""
    # Use a browser-like user agent to reduce the chance of being blocked by remote data providers
    req = urllib.request.Request(url, headers={"User-Agent": "co2-tracker-portfolio"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8")


def parse_co2(text):
    """Convert NOAA's monthly CO2 CSV into a list of (year, month, ppm) tuples."""
    # Ignore blanks and comments at the start of the file before parsing the CSV data.
    lines = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
    rows = []
    for r in csv.DictReader(lines):
        avg = float(r["average"])
        if avg < 0:  # NOAA uses negative values as a missing-data flag.
            continue
        rows.append((int(r["year"]), int(r["month"]), avg))
    return rows


def parse_temp(text):
    """Parse the NASA temperature CSV and keep only valid monthly readings."""
    rows = []
    for r in csv.DictReader(text.splitlines()[1:]):
        year = int(r["Year"])
        for i, m in enumerate(MONTHS, start=1):
            v = (r.get(m) or "").strip()
            if v in ("", "***"):
                continue
            rows.append((year, i, float(v)))
    return rows


def annual_means(rows):
    """Average each year to a single annual value, keeping only complete 12-month years."""
    by_year = {}
    for y, _, v in rows:
        by_year.setdefault(y, []).append(v)
    # Year included only if it has exactly 12 valid monthly values.
    return {y: sum(vs) / 12 for y, vs in by_year.items() if len(vs) == 12}


def pearson(xs, ys):
    """Calculate the Pearson correlation coefficient between two lists of numbers."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    return cov / (vx * vy) ** 0.5


def seasonal_cycle(co2_rows, co2_annual):
    """Compute the average monthly offset of CO2 from each year's mean level."""
    # Track the deviation for each month across all years that have complete annual data.
    devs = {m: [] for m in range(1, 13)}
    for y, m, v in co2_rows:
        if y in co2_annual:
            devs[m].append(v - co2_annual[y])
    return [round(sum(devs[m]) / len(devs[m]), 2) for m in range(1, 13)]


def lambda_handler(event, context):
    """Fetch the latest climate datasets, compute trends, and publish the results to S3."""
    # Pull the latest monthly CO2 data and temperature data from their source endpoints.
    co2 = parse_co2(fetch(CO2_URL))
    temp = [r for r in parse_temp(fetch(TEMP_URL)) if r[0] >= co2[0][0]]

    # Convert monthly observations into yearly averages so both datasets line up by year.
    co2_a, temp_a = annual_means(co2), annual_means(temp)
    years = sorted(set(co2_a) & set(temp_a))

    # Measure how strongly CO2 and temperature covary over the overlapping years.
    r = pearson([co2_a[y] for y in years], [temp_a[y] for y in years])

    # Build the final JSON payload that will be stored in S3 for the website to render.
    payload = {
        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "co2_monthly": [[f"{y}-{m:02d}", v] for y, m, v in co2],
        "temp_monthly": [[f"{y}-{m:02d}", v] for y, m, v in temp],
        "annual": [[y, round(co2_a[y], 2), round(temp_a[y], 3)] for y in years],
        "correlation": {"r": round(r, 4), "n_years": len(years),
                        "from": years[0], "to": years[-1]},
        "seasonal_cycle_ppm": seasonal_cycle(co2, co2_a),
        "latest_co2": {"month": f"{co2[-1][0]}-{co2[-1][1]:02d}", "ppm": co2[-1][2]},
    }

    # Publish the processed dataset to S3 so the front-end site can read it without extra processing.
    s3.put_object(
        Bucket=os.environ["BUCKET"],
        Key="data.json",
        Body=json.dumps(payload, separators=(",", ":")),
        ContentType="application/json",
        CacheControl="max-age=3600",
    )

    # Log the summary values for easier monitoring in CloudWatch.
    print(f"r={r:.3f} over {len(years)} years, latest CO2 {co2[-1]}")
    return {"r": round(r, 4), "years": len(years)}