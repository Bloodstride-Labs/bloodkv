# TCP-only read results for BloodKV 0.9.0

The [hosted run](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52802730114) and a separate WSL2 run used the same Redis 8.12.2 and Valkey 9.2.2 binaries by SHA-256. Each of the four engines used three isolated Linux network namespaces and three stores. All clients and peers used TCP with TLS. The bridge was private to the runner. Each cluster still shared a physical host and kernel. These observations cannot establish cross-machine performance.

## What improved

In the Ubuntu runner tests with 256 GETs in one pipeline the 0.9.0 default in TCP mode used less server CPU per key and had lower p95 and p99 than both references with either client. In the direct TLS run the CPU reductions were about 35% versus Redis and 33% versus Valkey. With redis-py, reductions were about 36% and 37%. At depth 512 the direct TLS results favored BloodKV, while redis-py p99 was higher than both.

The same 256-command depth also had lower CPU per key and lower pooled p95 and p99 than both references on WSL2 with each driver. These were the only measurements to win all three metrics across both hosts and both drivers. Depth 512 improved all three with direct TLS on both machines, but lost on at least one redis-py tail percentile per host. At depth 64 the results were mixed.

Serial GET remains more expensive. The Ubuntu redis-py run had slightly lower p95 and p99 than both references, with more than three times the server CPU per key. The Ubuntu direct TLS serial run lost all three measures. WSL2 serial p95, p99 and CPU per key were higher than both references with either client. The WSL2 serial tail also regressed against the previous release. BloodKV requires a new network confirmation from a second voter. Redis and Valkey serve these GETs from the primary. The distributed measurements do not use the same-host read optimization.

## How to read the tables

Latency columns measure an entire call in microseconds. Only depth 1 measures a single GET. One pipeline contains the specified number of independent RESP2 GET commands for distinct binary records cycled across 16 keys. CPU µs/GET sums all three servers' process CPU time divided by GETs. Cores divide that CPU time by elapsed time. GET/s includes client verification and loop overhead. The CPU column excludes the client and work outside those server processes.

Each client and engine combination verified 970,752 GET replies across 12 rotating rounds. There were 12,288 samples for serial GET and 1,152 complete batches at each larger depth. Percentiles pool the individual calls within each configuration. A p99 for a pipeline depth is sensitive to around a dozen tail samples. The two drivers measure different boundaries. Direct TLS submits a prebuilt frame and times until the last reply byte. The redis-py measurement includes command packing and response parsing.

[Workload, controls and reproduction](TCP.md) · [Aggregation script](tcp_stats.py)

### Ubuntu 24.04 CI runner · Direct TLS

| GETs per call | Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | BloodKV 0.9.0 | 59.07 | 69.14 | 77.91 | 77.398 | 1.263 | 16,318 |
| 1 | Redis 8.12.2 | 47.18 | 58.11 | 67.17 | 27.934 | 0.567 | 20,299 |
| 1 | Valkey 9.2.2 | 47.17 | 57.55 | 67.53 | 27.919 | 0.566 | 20,279 |
| 1 | BloodKV 0.8.0 | 60.87 | 69.68 | 79.32 | 79.563 | 1.272 | 15,985 |
| 64 | BloodKV 0.9.0 | 141.21 | 163.04 | 176.78 | 1.814 | 0.782 | 431,048 |
| 64 | Redis 8.12.2 | 143.84 | 164.97 | 174.11 | 1.880 | 0.801 | 425,812 |
| 64 | Valkey 9.2.2 | 145.95 | 166.04 | 176.51 | 1.904 | 0.802 | 421,070 |
| 64 | BloodKV 0.8.0 | 2,131.74 | 2,250.83 | 2,430.49 | 35.641 | 1.056 | 29,624 |
| 256 | BloodKV 0.9.0 | 318.61 | 341.35 | 417.46 | 1.083 | 0.830 | 766,258 |
| 256 | Redis 8.12.2 | 454.65 | 481.07 | 563.64 | 1.661 | 0.911 | 548,240 |
| 256 | Valkey 9.2.2 | 427.65 | 465.30 | 532.24 | 1.607 | 0.930 | 578,677 |
| 256 | BloodKV 0.8.0 | 8,393.14 | 8,690.83 | 10,843.06 | 34.870 | 1.049 | 30,085 |
| 512 | BloodKV 0.9.0 | 550.52 | 569.20 | 646.23 | 0.958 | 0.858 | 895,160 |
| 512 | Redis 8.12.2 | 902.83 | 935.77 | 1,015.74 | 1.707 | 0.943 | 552,363 |
| 512 | Valkey 9.2.2 | 932.90 | 974.37 | 1,039.55 | 1.793 | 0.957 | 533,835 |
| 512 | BloodKV 0.8.0 | 16,739.63 | 17,201.74 | 19,655.24 | 34.764 | 1.054 | 30,317 |

New BloodKV RPC confirmations at depths 1, 64, 256 and 512 were 12,288, 1,152, 1,152, 1,152. Each serial GET needed its own confirmation. The local read counter remained zero across the timed blocks.

[Raw timings, CPU, confirmation counts and executable hashes](ubuntu-tcp-wire.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Ubuntu 24.04 CI runner · redis-py

| GETs per call | Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | BloodKV 0.9.0 | 77.90 | 93.44 | 101.90 | 111.599 | 1.376 | 12,327 |
| 1 | Redis 8.12.2 | 78.25 | 94.85 | 103.63 | 33.824 | 0.416 | 12,301 |
| 1 | Valkey 9.2.2 | 80.10 | 96.86 | 104.88 | 34.737 | 0.417 | 12,016 |
| 1 | BloodKV 0.8.0 | 78.60 | 93.41 | 101.45 | 112.785 | 1.381 | 12,248 |
| 64 | BloodKV 0.9.0 | 428.39 | 460.61 | 634.93 | 2.044 | 0.285 | 139,652 |
| 64 | Redis 8.12.2 | 425.38 | 472.59 | 642.59 | 1.997 | 0.281 | 140,515 |
| 64 | Valkey 9.2.2 | 430.18 | 452.97 | 500.24 | 2.095 | 0.297 | 141,608 |
| 64 | BloodKV 0.8.0 | 2,478.84 | 2,592.79 | 2,793.09 | 37.768 | 0.959 | 25,391 |
| 256 | BloodKV 0.9.0 | 1,317.05 | 1,360.97 | 1,405.34 | 1.194 | 0.219 | 183,606 |
| 256 | Redis 8.12.2 | 1,420.67 | 1,460.74 | 1,507.45 | 1.865 | 0.320 | 171,319 |
| 256 | Valkey 9.2.2 | 1,423.26 | 1,479.23 | 1,529.48 | 1.905 | 0.325 | 170,717 |
| 256 | BloodKV 0.8.0 | 9,388.89 | 9,611.91 | 10,906.34 | 36.721 | 0.986 | 26,852 |
| 512 | BloodKV 0.9.0 | 2,470.05 | 2,576.96 | 3,534.58 | 1.044 | 0.202 | 193,357 |
| 512 | Redis 8.12.2 | 2,750.57 | 2,816.04 | 2,876.85 | 2.014 | 0.356 | 176,833 |
| 512 | Valkey 9.2.2 | 2,697.06 | 2,753.79 | 2,820.51 | 1.999 | 0.360 | 180,038 |
| 512 | BloodKV 0.8.0 | 18,498.77 | 18,862.28 | 19,988.87 | 36.801 | 1.007 | 27,375 |

New BloodKV RPC confirmations at depths 1, 64, 256 and 512 were 12,288, 1,152, 1,164, 1,155. Each serial GET needed its own confirmation. The local read counter remained zero across the timed blocks.

[Raw timings, CPU, confirmation counts and executable hashes](ubuntu-tcp-client.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Ubuntu 24.04 on WSL2 · Direct TLS

| GETs per call | Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | BloodKV 0.9.0 | 181.69 | 755.52 | 1,095.91 | 300.950 | 1.050 | 3,489 |
| 1 | Redis 8.12.2 | 160.27 | 456.63 | 658.89 | 102.498 | 0.479 | 4,671 |
| 1 | Valkey 9.2.2 | 161.68 | 478.43 | 828.16 | 109.758 | 0.483 | 4,398 |
| 1 | BloodKV 0.8.0 | 163.99 | 464.56 | 1,046.81 | 304.665 | 1.403 | 4,605 |
| 64 | BloodKV 0.9.0 | 484.98 | 1,046.32 | 2,693.52 | 6.246 | 0.639 | 102,298 |
| 64 | Redis 8.12.2 | 380.31 | 799.10 | 1,237.59 | 4.595 | 0.656 | 142,653 |
| 64 | Valkey 9.2.2 | 394.16 | 906.17 | 1,725.02 | 5.040 | 0.666 | 132,227 |
| 64 | BloodKV 0.8.0 | 9,047.30 | 15,996.13 | 24,319.41 | 150.615 | 0.964 | 6,399 |
| 256 | BloodKV 0.9.0 | 787.06 | 1,713.76 | 2,430.61 | 2.547 | 0.675 | 265,164 |
| 256 | Redis 8.12.2 | 1,018.21 | 2,250.32 | 3,324.45 | 3.620 | 0.757 | 209,172 |
| 256 | Valkey 9.2.2 | 932.12 | 1,985.39 | 2,741.83 | 3.530 | 0.793 | 224,669 |
| 256 | BloodKV 0.8.0 | 36,135.39 | 74,233.67 | 111,273.62 | 158.889 | 0.973 | 6,122 |
| 512 | BloodKV 0.9.0 | 1,542.39 | 2,867.68 | 4,986.92 | 2.522 | 0.722 | 286,372 |
| 512 | Redis 8.12.2 | 1,696.89 | 3,275.28 | 6,271.38 | 3.460 | 0.827 | 238,982 |
| 512 | Valkey 9.2.2 | 1,877.83 | 4,310.59 | 9,120.09 | 3.919 | 0.827 | 211,050 |
| 512 | BloodKV 0.8.0 | 71,777.87 | 140,769.49 | 180,937.92 | 157.305 | 0.974 | 6,193 |

New BloodKV RPC confirmations at depths 1, 64, 256 and 512 were 12,288, 1,152, 1,152, 1,162. Each serial GET needed its own confirmation. The local read counter remained zero across the timed blocks.

[Raw timings, CPU, confirmation counts and executable hashes](wsl-tcp-wire.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### Ubuntu 24.04 on WSL2 · redis-py

| GETs per call | Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | BloodKV 0.9.0 | 339.54 | 1,045.54 | 1,982.01 | 388.997 | 0.824 | 2,119 |
| 1 | Redis 8.12.2 | 236.70 | 560.02 | 795.75 | 101.641 | 0.358 | 3,524 |
| 1 | Valkey 9.2.2 | 251.55 | 558.25 | 819.19 | 104.496 | 0.359 | 3,431 |
| 1 | BloodKV 0.8.0 | 255.15 | 904.34 | 1,745.71 | 485.992 | 1.382 | 2,843 |
| 64 | BloodKV 0.9.0 | 1,250.75 | 2,222.29 | 3,180.61 | 7.069 | 0.318 | 45,006 |
| 64 | Redis 8.12.2 | 1,102.85 | 2,061.19 | 2,575.90 | 5.618 | 0.286 | 50,984 |
| 64 | Valkey 9.2.2 | 1,098.03 | 2,288.94 | 3,377.02 | 6.153 | 0.297 | 48,296 |
| 64 | BloodKV 0.8.0 | 10,132.45 | 21,259.39 | 31,081.60 | 167.490 | 0.902 | 5,383 |
| 256 | BloodKV 0.9.0 | 3,381.27 | 6,461.70 | 11,368.54 | 3.512 | 0.225 | 63,992 |
| 256 | Redis 8.12.2 | 3,232.20 | 6,583.19 | 15,110.46 | 4.204 | 0.271 | 64,391 |
| 256 | Valkey 9.2.2 | 3,239.72 | 7,083.05 | 12,536.17 | 4.631 | 0.294 | 63,590 |
| 256 | BloodKV 0.8.0 | 37,454.49 | 71,257.60 | 105,848.01 | 155.180 | 0.933 | 6,014 |
| 512 | BloodKV 0.9.0 | 6,565.58 | 12,099.21 | 16,176.76 | 3.052 | 0.210 | 68,646 |
| 512 | Redis 8.12.2 | 6,327.76 | 11,703.77 | 16,982.51 | 3.916 | 0.273 | 69,703 |
| 512 | Valkey 9.2.2 | 6,367.93 | 11,647.65 | 16,740.59 | 4.117 | 0.285 | 69,153 |
| 512 | BloodKV 0.8.0 | 71,186.40 | 137,013.74 | 182,378.30 | 149.110 | 0.949 | 6,364 |

New BloodKV RPC confirmations at depths 1, 64, 256 and 512 were 12,288, 1,152, 1,165, 1,214. Each serial GET needed its own confirmation. The local read counter remained zero across the timed blocks.

[Raw timings, CPU, confirmation counts and executable hashes](wsl-tcp-client.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

## Recompute

~~~sh
python3 benchmarks/tcp_stats.py benchmarks/ubuntu-tcp-*.json benchmarks/wsl-tcp-*.json
~~~

The driver fails on incomplete values, wrong reply ordering, a term change in a timed block, any local confirmation, or fewer new RPC confirmations than timed calls. It does not require a timing win. The prior 0.8.0 release has no RPC counter. Its local counter is still checked.
