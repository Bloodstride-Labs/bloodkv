# Earlier TCP scheduling trials

The [current comparison](SERIAL.md) uses revision 71319a2. These earlier trials include [0.10.0](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52814333956), [the first idle estimate](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52815670067) and [an earlier wakeup policy](https://github.com/Bloodstride-Labs/bloodkv/actions/runs/52816605775). Development builds share a 0.10.1 version label. The binary checksums identify individual builds. Compare each candidate with the references inside the same table. Absolute times from different trials are not interchangeable.

### First revision, Ubuntu · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.0 | 60.51 | 73.52 | 83.89 | 107.49 | 1.694 | 15,756 |
| Redis 8.12.2 | 55.05 | 69.39 | 79.67 | 32.87 | 0.570 | 17,336 |
| Valkey 9.2.2 | 55.02 | 69.42 | 79.29 | 32.96 | 0.574 | 17,409 |
| BloodKV 0.9.0 | 69.90 | 81.81 | 92.67 | 91.40 | 1.259 | 13,770 |

[Raw samples and checksums](serial-trial1-ubuntu-wire.json) · 7.0.0-1020-azure · redis-py 4.3.4

### First revision, Ubuntu · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.0 | 94.46 | 112.62 | 123.85 | 168.59 | 1.717 | 10,185 |
| Redis 8.12.2 | 94.99 | 116.41 | 125.78 | 41.21 | 0.417 | 10,116 |
| Valkey 9.2.2 | 96.33 | 117.63 | 127.21 | 41.70 | 0.416 | 9,987 |
| BloodKV 0.9.0 | 94.09 | 112.43 | 122.73 | 144.52 | 1.476 | 10,213 |

[Raw samples and checksums](serial-trial1-ubuntu-client.json) · 7.0.0-1020-azure · redis-py 4.3.4

### First revision, WSL2 · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.0 | 233.13 | 833.93 | 2,558.53 | 406.64 | 1.114 | 2,739 |
| Redis 8.12.2 | 268.22 | 670.49 | 1,681.08 | 166.64 | 0.476 | 2,854 |
| Valkey 9.2.2 | 267.54 | 688.47 | 1,737.20 | 171.63 | 0.481 | 2,804 |
| BloodKV 0.9.0 | 232.47 | 1,146.09 | 3,303.20 | 412.05 | 0.924 | 2,243 |

[Raw samples and checksums](serial-trial1-wsl-wire.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### First revision, WSL2 · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.0 | 339.66 | 910.64 | 1,459.42 | 476.35 | 1.182 | 2,481 |
| Redis 8.12.2 | 415.33 | 873.07 | 1,249.82 | 160.51 | 0.340 | 2,116 |
| Valkey 9.2.2 | 411.98 | 844.30 | 1,121.59 | 159.44 | 0.347 | 2,179 |
| BloodKV 0.9.0 | 647.24 | 1,322.27 | 1,689.67 | 452.74 | 0.660 | 1,459 |

[Raw samples and checksums](serial-trial1-wsl-client.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### Second revision, Ubuntu · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 102.27 | 120.76 | 134.15 | 114.78 | 1.101 | 9,591 |
| Redis 8.12.2 | 84.37 | 103.51 | 113.94 | 49.00 | 0.553 | 11,285 |
| Valkey 9.2.2 | 85.05 | 105.34 | 115.18 | 49.76 | 0.555 | 11,161 |
| BloodKV 0.9.0 | 82.40 | 104.08 | 114.62 | 122.36 | 1.405 | 11,483 |

[Raw samples and checksums](serial-trial2-ubuntu-wire.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Second revision, Ubuntu · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 137.17 | 160.58 | 173.62 | 140.63 | 0.985 | 7,002 |
| Redis 8.12.2 | 129.69 | 154.08 | 165.40 | 54.36 | 0.402 | 7,392 |
| Valkey 9.2.2 | 130.11 | 155.22 | 166.10 | 54.63 | 0.403 | 7,376 |
| BloodKV 0.9.0 | 130.94 | 153.95 | 168.04 | 221.19 | 1.620 | 7,322 |

[Raw samples and checksums](serial-trial2-ubuntu-client.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Second revision, WSL2 · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 258.21 | 823.16 | 1,606.35 | 322.60 | 0.912 | 2,826 |
| Redis 8.12.2 | 205.88 | 586.29 | 1,128.57 | 131.06 | 0.486 | 3,709 |
| Valkey 9.2.2 | 194.29 | 518.75 | 1,002.78 | 121.16 | 0.490 | 4,047 |
| BloodKV 0.9.0 | 182.84 | 761.68 | 1,437.81 | 319.94 | 1.101 | 3,443 |

[Raw samples and checksums](serial-trial2-wsl-wire.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### Second revision, WSL2 · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 339.70 | 1,055.35 | 1,782.47 | 371.81 | 0.834 | 2,244 |
| Redis 8.12.2 | 322.59 | 842.56 | 1,497.42 | 142.65 | 0.360 | 2,525 |
| Valkey 9.2.2 | 316.71 | 865.42 | 1,429.56 | 140.84 | 0.359 | 2,550 |
| BloodKV 0.9.0 | 335.24 | 1,135.58 | 1,871.49 | 382.57 | 0.842 | 2,202 |

[Raw samples and checksums](serial-trial2-wsl-client.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### Third revision, Ubuntu · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 49.37 | 59.19 | 68.57 | 85.59 | 1.656 | 19,351 |
| Redis 8.12.2 | 47.04 | 58.16 | 67.49 | 27.97 | 0.567 | 20,289 |
| Valkey 9.2.2 | 47.56 | 58.64 | 67.61 | 28.03 | 0.565 | 20,157 |
| BloodKV 0.9.0 | 61.00 | 71.05 | 79.70 | 79.63 | 1.268 | 15,929 |

[Raw samples and checksums](serial-trial3-ubuntu-wire.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Third revision, Ubuntu · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 87.32 | 100.98 | 109.92 | 124.92 | 1.378 | 11,035 |
| Redis 8.12.2 | 79.57 | 97.10 | 106.31 | 34.73 | 0.419 | 12,061 |
| Valkey 9.2.2 | 79.94 | 97.13 | 105.06 | 34.80 | 0.418 | 12,014 |
| BloodKV 0.9.0 | 78.82 | 94.52 | 104.22 | 113.40 | 1.374 | 12,115 |

[Raw samples and checksums](serial-trial3-ubuntu-client.json) · 7.0.0-1020-azure · redis-py 4.3.4

### Third revision, WSL2 · direct TLS

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 150.31 | 443.69 | 984.07 | 259.28 | 1.144 | 4,414 |
| Redis 8.12.2 | 163.02 | 392.20 | 651.61 | 96.53 | 0.481 | 4,986 |
| Valkey 9.2.2 | 159.68 | 372.55 | 609.67 | 95.28 | 0.484 | 5,085 |
| BloodKV 0.9.0 | 140.23 | 480.59 | 1,019.07 | 253.88 | 1.223 | 4,817 |

[Raw samples and checksums](serial-trial3-wsl-wire.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4

### Third revision, WSL2 · redis-py

| Engine | Median µs | p95 µs | p99 µs | CPU µs/GET | Cores | GET/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BloodKV 0.10.1 | 257.85 | 634.80 | 1,132.81 | 337.38 | 1.096 | 3,248 |
| Redis 8.12.2 | 301.38 | 679.24 | 1,050.34 | 125.25 | 0.355 | 2,838 |
| Valkey 9.2.2 | 293.97 | 658.46 | 999.22 | 122.64 | 0.361 | 2,943 |
| BloodKV 0.9.0 | 262.62 | 760.15 | 1,237.97 | 344.72 | 1.005 | 2,917 |

[Raw samples and checksums](serial-trial3-wsl-client.json) · 6.18.33.2-microsoft-standard-WSL2 · redis-py 4.3.4
