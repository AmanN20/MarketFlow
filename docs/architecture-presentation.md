# MarketFlow Architecture and Data Flow

## Purpose

This guide explains how MarketFlow receives partner prospect files, processes them through a configured marketing workflow, and provides usable output files. It is written as a presentation aid: start with the overview, walk through the diagram, then use the talk track at the end.

## The idea in one minute

MarketFlow is a web application for preparing and checking partner mailing data. Operations users configure partners, file layouts, campaign rules, reference data, and the order of processing stages. When a user submits a file, MarketFlow creates a run and processes it in the background. The application records what happened at each stage and makes the resulting mailing and rejected records available for review.

The main design choice is to keep the **user interface**, **request handling**, and **long-running file processing** separate. This keeps the application responsive while larger files are being processed and gives each run a history that can be reviewed later.

## Architecture at a glance

```text
                 configure, submit, review
   Admin / Operations users <---------------------->
                           React web application
                                    |
                              HTTPS requests
                                    |
                              FastAPI service
                           /         |          \
                          /          |           \
                  PostgreSQL       Redis         S3
                setup and run    background    original,
                   history         queue       reference,
                          \          |          output files
                           \         v          /
                            Celery pipeline worker
                                      |
                              processed run data
                                      |
                              PostgreSQL + S3

                    Celery scheduler -> periodic jobs
```

In AWS, the React site is published to S3 and delivered through CloudFront. The API, worker, and scheduler run as separate ECS services. PostgreSQL stores structured application data, Redis carries queued work, and S3 stores files.

## Main parts and what each one does

| Part | Plain-language explanation | What it handles |
| --- | --- | --- |
| **React web application** | The screens people use. | Partner and campaign setup, layout and rule configuration, pipeline design, file submission, and run review. |
| **FastAPI service** | The front desk for the application. | Receives browser requests, checks input and permissions, reads or updates configuration, records a run, and queues work. |
| **PostgreSQL** | The application's organized record book. | Partner and campaign settings, published layouts and rules, pipeline versions, run status, step metrics, and record-level history. |
| **Redis** | A short-term waiting line for work. | Holds queued task messages so the API can hand off processing without waiting for the full file run to finish. |
| **Celery worker** | The processing team. | Picks up queued run IDs and executes the pipeline stages in the configured order. |
| **Celery scheduler** | The timer for recurring work. | Starts scheduled background tasks, such as periodic checks or maintenance jobs that are configured for the application. |
| **Amazon S3** | File storage. | Keeps uploaded originals, reference files, intermediate or checkpoint data when used, and generated outputs. |
| **Polars** | A data-processing library used by the backend. | Reads and transforms tabular records efficiently during file processing. It is a Python library, not a database or file-storage service. |

## What happens when someone runs a pipeline

1. **Prepare the configuration.** An administrator sets up the partner, campaign, product, file layout, rules, reference data, and a pipeline version. A published version is the approved configuration the run will use.
2. **Submit the partner file.** An operator selects the partner, campaign, product, and received date, then uploads a CSV/XLSX file or selects an eligible file from the partner's S3 landing location.
3. **Check the submission.** The API checks the submitted file and request against required intake details and the partner's approved layout. The file's name and columns need to meet the configured expectations.
4. **Create and pin the run.** MarketFlow stores the original file and creates a run record. The run is associated with the pipeline and applicable published configuration so its processing has a known basis.
5. **Queue the work.** The API places the run task on Redis and returns a run status to the browser. The user can monitor the run without keeping the upload request open.
6. **Process the records.** A Celery worker loads the file and executes the pipeline in order. Polars helps the backend work with the rows and columns. Stages may standardize fields, validate data, clean addresses, update addresses, match members, filter or suppress records, select the final audience, and prepare output.
7. **Record results at each stage.** The worker stores counts and outcomes, such as how many records entered, passed, changed, or were rejected, along with reasons and lineage where available. Tolerance settings can flag a stage for review when its configured threshold is exceeded.
8. **Save and review outputs.** Generated files are stored in S3. Users review the run and its stage metrics, investigate rejected records, and download available output files.

## The pipeline stages in business terms

The exact stages depend on the published pipeline. They are arranged so the incoming file is prepared first and output is produced last.

| Stage group | Example stages | Why they are used |
| --- | --- | --- |
| **Receive and prepare** | Intake, File standardisation | Confirm the incoming file is usable and map partner-specific columns into the fields MarketFlow expects. |
| **Check and improve data** | Validation, Address hygiene, CASS, NCOA | Check required values and improve or update postal addresses where those services and files are configured. |
| **Build the right audience** | Media link, Universe assembly, Member matching, Prospect/member split | Combine the incoming prospects with relevant campaign, product, or member information and classify records for later processing. |
| **Apply exclusions** | Global drops, State filter, Deduplication, Client suppression | Remove records that must not be mailed, do not match campaign criteria, are duplicates, or appear on approved client lists. |
| **Prepare final output** | SD file build, Selection, Spoken key, Fulfilment QC, Output | Select the final records, prepare required delivery fields, run final checks, and create output and reporting files. |

Some stages need published business rules or selected reference files. A stage being present in a pipeline does not necessarily mean it has the required configuration. The run report helps identify a missing setup or a threshold that needs attention.

## Where the data lives

| Data | Typical location | Reason |
| --- | --- | --- |
| Partner, campaign, product, layout, rule, and pipeline configuration | PostgreSQL | These are structured settings the application needs to validate and run work. |
| Run status, stage metrics, and processing history | PostgreSQL | These records make run progress and decisions available in the application. |
| Original partner files | S3 | The submitted source can be retained independently from transformed results. |
| Reference inputs | S3 | Examples include member holdings and approved suppression or postal reference files. |
| Generated results | S3 | Larger CSV outputs and related run artifacts are stored as files. |
| Waiting background tasks | Redis | Redis holds task messages until a worker is ready to process them; it is not the permanent file store. |

S3 folders are represented by object-key prefixes. For example, an object key such as `reference/SBI/member-holdings/AXIS_MEMBER_POPULATION.csv` is how the application identifies that file. The relevant folder and filename have to match the application's configured lookup rules for a dropdown to find it.

## Rules, versions, and traceability

The pipeline designer controls which stages run and their order. Partner file layouts map incoming header names, such as `first_name`, to standard fields. Business rules determine how records are checked or classified. Reference files supply external data used by selected stages.

Publishing a pipeline or rule set gives runs a versioned configuration to use. A run can then be reviewed against the configuration it was created with, rather than relying only on whatever settings happen to be current later. Run history records progress and stage-level counts; record lineage explains a row's decisions when that detail is available.

Tolerance thresholds are used to flag excessive changes or rejects at relevant stages. They should be read together with the stage's input and output counts and the configured rule. A warning or review status is a signal to inspect the data and setup; it is not automatically proof that the whole run failed.

## Deployment after a code change

The repository's GitHub Actions workflow is configured for pushes to `main`. It first runs the configured backend lint and integration checks, then installs frontend dependencies and builds the React application. If verification passes, the workflow builds and publishes the backend image to Amazon ECR, updates the API, worker, and scheduler services in ECS, and publishes the frontend to S3. It then invalidates CloudFront and checks the deployed health endpoint.

This means a push starts the workflow; deployment happens only after the verification job passes and the deployment job completes successfully. The GitHub Actions run is the place to check for the status and any deployment failure.

## Presentation talk track

> “MarketFlow is a web application that turns partner prospect files into checked mailing outputs. Users configure partners, layouts, campaign rules, and the stages that make up a pipeline. When a file is submitted, the FastAPI service validates the request, records a run, stores the original in S3, and puts the work on a Redis queue. A Celery worker picks up the run and processes its records in order, using Polars for tabular data work. PostgreSQL keeps the configuration, run progress, counts, and history, while S3 holds input, reference, and output files. At the end, operations can review what each stage did and download the generated results. GitHub Actions checks code changes and deploys them to AWS when the checks pass.”

## Questions you may be asked

**Is Polars the database?**
No. Polars is a Python library for working with tabular data. PostgreSQL is the database used for structured application records.

**Is Redis where uploaded CSVs are stored?**
No. Redis queues background task messages. S3 stores the uploaded and generated files.

**Why is processing done in a worker?**
File processing can take longer than a normal web request. The worker lets the API respond quickly while the run continues in the background.

**How can we tell what happened to a record?**
The run screens show stage metrics and, where recorded, record-level lineage and rejection reasons.

**Does every push deploy immediately?**
A push to `main` starts the configured workflow. Deployment follows only if the verification steps pass.

## Useful project locations

- Web screens: [`frontend/src/pages`](../frontend/src/pages) and [`frontend/src/components`](../frontend/src/components)
- API startup and route registration: [`backend/app/main.py`](../backend/app/main.py) and [`backend/app/api/v1`](../backend/app/api/v1)
- Pipeline processing: [`backend/app/services/pipeline_execution.py`](../backend/app/services/pipeline_execution.py)
- Pipeline stage definitions: [`backend/app/services/pipeline_stages.py`](../backend/app/services/pipeline_stages.py)
- Background task setup: [`backend/app/worker/celery_app.py`](../backend/app/worker/celery_app.py)
- Local development services: [`docker-compose.yml`](../docker-compose.yml)
- CI and AWS deployment workflow: [`.github/workflows/ci-deploy.yml`](../.github/workflows/ci-deploy.yml)
