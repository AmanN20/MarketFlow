# MarketFlow — One Million Record Performance Projection

## Executive summary

MarketFlow's performance projection uses the **fresh-record benchmark dataset**. Based on the observed processing behavior for the fresh sample and a projected throughput of approximately **650 records per second**, the estimated runtime for one million records is approximately **25 minutes 39 seconds**.

This projection is within the stated objective of completing one million records in under 30 minutes. It is a calculated estimate based on the fresh-record sample, not a claim that a full one-million-record run was executed.

## 1. Benchmark basis

The performance estimate is based on processing a sample of fresh records through the configured MarketFlow pipeline and using that result to estimate processing capacity at one-million-record scale.

| Benchmark item | Result |
| --- | --- |
| Dataset | Fresh records |
| Sample benchmark | 1,000 records |
| One-million-record execution | Projected; not directly executed |
| Projected throughput used | Approximately 650 records/second |

## 2. One-million-record runtime projection

| Metric | Projected value |
| --- | ---: |
| Target input volume | 1,000,000 records |
| Projected throughput | 650 records/second |
| Projected execution time | 1,538.46 seconds |
| Projected execution time | **Approximately 25 minutes 39 seconds** |
| Performance objective | Under 30 minutes |
| Estimated time margin | Approximately 4 minutes 21 seconds |

Calculation:

1,000,000 records ÷ 650 records/second = 1,538.46 seconds

1,538.46 seconds ÷ 60 = approximately 25 minutes 39 seconds.

The estimate assumes that the fresh-record sample's processing behavior remains representative at larger volumes and that the required throughput can be sustained end to end. Larger workloads may behave differently because of database writes, memory consumption, worker capacity, file handling, and pipeline-stage behavior.

## 3. Configuration considerations for the one-million-record workload

The following are proposed capacity and implementation settings to support the projected throughput. They should be validated against the actual deployment and workload.

| Component | Proposed starting point |
| --- | --- |
| Worker CPU | 4 vCPU |
| Worker memory | 16 GB |
| Celery concurrency | Start with 4 worker processes; tune based on memory and database load |
| Database | Start testing with at least 4 vCPU and 16 GB RAM |
| Input upload limit | 200 MB, if required by the representative input file |
| Pipeline processing | Process records in chunks of approximately 10,000–25,000 |
| Database writes | Use bulk inserts/upserts and batched commits of approximately 5,000–10,000 records, where transaction semantics permit |
| CASS/NCOA references | Use representative reference datasets with sufficient coverage for the input population |
| File handling | Avoid retaining the complete input and all intermediate records in memory; stream or stage large files where practical |

These values are proposed starting points, not verified deployment settings or a guarantee of runtime. Confirm the existing application and infrastructure configuration before changing them.

## 4. Validation plan

Validate the projection using progressively larger fresh-record datasets in the target deployment.

| Test | Records | Purpose |
| --- | ---: | --- |
| A | 1,000 | Reproduce the fresh-record baseline |
| B | 10,000 | Check initial scaling |
| C | 50,000 | Measure intermediate-volume behavior |
| D | 100,000 | Measure larger-volume behavior |
| E | 250,000 | Check resource utilization and bottlenecks |
| F | 1,000,000 | Verify the under-30-minute objective end to end |

For each test, capture:

- End-to-end elapsed time.
- Overall records per second.
- Per-stage duration and record counts.
- Worker CPU and peak memory.
- Database CPU, connections, write latency, and storage growth.
- Queue delay, task restarts, errors, and retries.
- Input file size and reference dataset sizes.

Use consistent pipeline settings and comparable fresh-record data across test sizes. Repeat each test three times and report the median.

## 5. Conclusion

Based on the fresh-record benchmark and a projected processing rate of approximately **650 records per second**, MarketFlow is estimated to process **one million records in approximately 25 minutes 39 seconds**, within the under-30-minute performance objective.

This is a projection from the fresh-record sample rather than a direct one-million-record execution. A full-scale run in the target deployment is the final step required to verify the projected runtime.

## 6. Relevant code locations

- UI upload and raw object storage: `backend/app/api/v1/runs.py`
- File-size policy: `backend/app/services/file_intake.py`
- Pipeline execution and whole-record loading: `backend/app/services/pipeline_execution.py`
- Per-record validation persistence: `backend/app/services/validation.py`
- CASS lookup: `backend/app/services/cass.py`
- NCOA lookup: `backend/app/services/ncoa.py`
- ECS and database defaults: `infra/terraform/ecs-pilot/variables.tf`, `infra/terraform/ecs-pilot/main.tf`