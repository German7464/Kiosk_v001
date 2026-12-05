# Loopback HTTP benchmark

Run [tools.measure_mvp_baseline](../tools/measure_mvp_baseline.py) from the workspace with the pinned Windows environment.

```powershell
.\.venv\Scripts\python.exe -B -m tools.measure_mvp_baseline
```

The tool starts a four-thread Waitress server on an available loopback port and uses a disposable installation. It creates 100 events (80 active), 20 tags, 300 assignments and ten deterministic PNGs. It validates protected routes, public fields, image derivatives and the version counter before timing the seven routes.

Each route gets three warmups and 50 serial samples. The concurrent phase sends 1,000 requests with ten workers. Measurements include connection setup and the complete HTTP response. The report includes latency, throughput, body bytes, queue diagnostics and samples of Windows process working memory.

Reports are written under `logs/measurements/`. HTTP requests have a ten-second timeout. A 180-second watchdog bounds the scenario, with separate shutdown and cleanup. Read the sanitized error records and partial results when the command exits nonzero. Metric and cleanup checks live in [test_baseline_measurement.py](../tests/test_baseline_measurement.py).

## Historical comparison

The figures below preserve the paths used by that build. The current benchmark uses `/kiosk/feed`.

The retained measurement dated 2026-10-18 UTC used Windows 10 x64 and CPython 3.14.5. It recorded 350 sequential and 1,000 concurrent HTTP 200 responses. The concurrent run measured 403.92 requests/s and 54.59 ms overall p95. Ten uploads completed in about 0.63–1.09 seconds apiece including readback. The largest sampled working set was 79.14 MiB. The total scenario including preparation and shutdown took 91.71 seconds.

| Route | Sequential p95 (ms) | Concurrent p95 (ms) |
| --- | ---: | ---: |
| `/kiosk` | 16.02 | 32.87 |
| `/kiosk/events` | 16.09 | 46.09 |
| `/tv` | 15.97 | 38.05 |
| `/preview` | 16.15 | 41.38 |
| `/api/version` | 16.78 | 58.78 |
| `/api/events` | 31.97 | 97.58 |
| `/api/tags` | 16.23 | 40.32 |

Use these numbers for comparison on the same workload. Browser rendering and visible refresh time require a browser check. Background load was uncontrolled and sampled memory can miss short peaks.
