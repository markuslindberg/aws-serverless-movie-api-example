# Example benchmark result

[Reproduce the benchmark](testing.md). This sample was collected locally on Apple
Silicon with Docker Desktop, .NET SDK 10.0.403 and DynamoDB Local 3.3.0. The suite
seeded 120 movie records, warmed each operation 10 times, then took 50
sequential samples per operation. Timing includes the SDK and emulator.

| Operation | p50 | p95 | p99 | Operations/s | SDK calls | Emulator capacity units |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| First genre page of 50 summaries | 3.04 ms | 5.29 ms | 6.40 ms | 309.5 | 50 | 100 |
| Catalog create with one existing genre | 6.39 ms | 8.86 ms | 11.96 ms | 154.6 | 100 | 150 |

The create path used a reference read and a transaction per sample. These
results are illustrative, not a performance threshold, and cannot be used to
infer Lambda cold starts, cloud latency, production DynamoDB capacity or cost.
