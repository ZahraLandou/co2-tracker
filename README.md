# CO₂ vs. Global Temperature Tracker

A serverless AWS pipeline that downloads two public climate datasets every month, computes how closely they track each other, and publishes an interactive dashboard.

**Live demo:** <https://d3vxs0a5on1ldt.cloudfront.net/>

![Dashboard screenshot](docs/screenshot.png)

## What it shows

- **The long climb:** annual average atmospheric CO₂ (Mauna Loa, Hawaii) plotted against the global temperature anomaly on a dual-axis chart.
- **The yearly sawtooth:** the average seasonal swing in CO₂, which comes from Northern Hemisphere photosynthesis in summer and respiration in winter.
- **A computed correlation:** Pearson's *r* between the two annual series (about 0.97 over 67 years), shown with a caveat: both series trend upward, so a high *r* partly reflects the shared trend and does not by itself prove causation.

## Architecture

```mermaid
flowchart LR
    EB["EventBridge<br/>monthly schedule"] --> L["Lambda (Python 3.12)"]
    NOAA["NOAA GML<br/>Mauna Loa CO₂ CSV"] --> L
    NASA["NASA GISS<br/>GISTEMP v4 CSV"] --> L
    L -->|"writes data.json"| S3[("S3 bucket<br/>private")]
    B["Browser"] -->|HTTPS| CF["CloudFront"]
    CF -->|"Origin Access Control"| S3
```

| Component | Role |
|---|---|
| **EventBridge** | Triggers the Lambda at 06:00 UTC on the 5th of each month |
| **Lambda** | Downloads both CSVs, cleans them, computes annual means, correlation and seasonal cycle, writes `data.json` |
| **S3** | Stores `index.html` and `data.json` |
| **CloudFront** | Serves the site over HTTPS; the bucket stays private and is reachable only through Origin Access Control |
| **Chart.js** | Renders the charts client-side from `data.json` |

## Design decisions

- **Static data file instead of an API.** The datasets change monthly, so the Lambda precomputes everything into one JSON file. The site has no backend to run, scale or secure, and page loads cost almost nothing.
- **Least-privilege IAM.** The Lambda's role can only `s3:PutObject` on this one bucket.
- **Private bucket.** Public access is blocked; CloudFront reads the bucket through Origin Access Control.
- **No dependencies in the Lambda.** Only the standard library and the `boto3` that ships with the runtime, so there is nothing to package.
- **Missing-value handling.** NOAA's negative placeholders and NASA's `***` markers are dropped, and only complete 12-month years enter the annual averages.

## Data sources

- CO₂: [NOAA Global Monitoring Laboratory](https://gml.noaa.gov/ccgg/trends/), monthly mean at Mauna Loa
- Temperature: [NASA GISS Surface Temperature Analysis (GISTEMP v4)](https://data.giss.nasa.gov/gistemp/), anomalies relative to the 1951–1980 average

## Project structure

```
.
├── lambda/lambda_function.py   # data pipeline
├── site/index.html             # dashboard
├── docs/screenshot.png
└── README.md
```

## Deploying it yourself

1. Create a private S3 bucket.
2. Create a Python 3.12 Lambda with a `BUCKET` environment variable, a 30-second timeout, and an inline policy allowing `s3:PutObject` on `arn:aws:s3:::<bucket>/*`. Paste in `lambda/lambda_function.py`.
3. Add an EventBridge schedule: `cron(0 6 5 * ? *)`.
4. Run the Lambda once to create `data.json`, and upload `site/index.html` to the same bucket.
5. Create a CloudFront distribution with the bucket as origin (Origin Access Control, default root object `index.html`) and apply the bucket policy CloudFront generates.

## Cost

At portfolio traffic the monthly cost is expected to stay well under $1. Lambda runs about once a month for roughly a second, and S3, CloudFront and EventBridge usage is minimal. A budget alert is set as a safeguard.

## Limitations and next steps

- Correlation between two trending series is not evidence of cause. The causal mechanism is the greenhouse effect: gases such as CO₂ absorb long-wavelength radiation emitted by the warmed Earth and retain heat in the atmosphere.
- Mauna Loa is a single station, though a widely used benchmark for global CO₂ trends.
- Possible improvements: scatter plot with a trendline, CloudFront cache invalidation after each Lambda run, and defining the whole stack as infrastructure-as-code (AWS SAM or Terraform).