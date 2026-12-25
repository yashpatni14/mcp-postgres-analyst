# MCP PostgreSQL Analyst

A read-only database analytics assistant for Spotify and YouTube music data. Users ask questions in natural language; a LangGraph agent uses a local Ollama model and MCP tools to query PostgreSQL.

## 1. Technologies

| Technology | Purpose |
|---|---|
| Python 3.12 | Main programming language |
| PostgreSQL 16 | Database |
| Docker Compose | Database container |
| MCP | Exposes database tools to the agent |
| LangChain and LangGraph | Agent framework |
| Ollama | Local language model runtime |
| SQLGlot | SQL parsing and validation |
| Psycopg 3 | PostgreSQL connectivity |

## 2. Architecture

```mermaid
flowchart TD
    A[User question] --> B[LangGraph agent]
    B --> C[Ollama: qwen2.5:1.5b]
    B <--> D[MCP client]
    D <--> E[MCP server]
    E --> F[SQLGlot validation]
    F --> G[PostgreSQL 16]
    G --> H[Query results]
    H --> B
    B --> I[Natural-language answer]
```

## 3. Installation and execution

### Prerequisites

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Docker Desktop with Docker Compose
- [Ollama](https://ollama.com/)

### Configure the environment

From the project root, create your local environment file:

```powershell
Copy-Item .env.example .env
```

Set three different passwords in `.env` for the PostgreSQL bootstrap, owner, and reader accounts. Make sure the passwords in `DATABASE_URL` and `READONLY_DATABASE_URL` match the corresponding password variables. Do not commit `.env`.

Install the locked dependencies:

```powershell
uv sync --locked --all-groups
```

### Start PostgreSQL

```powershell
docker compose up -d db
docker compose ps
```

Wait until the database container reports a healthy status. The project configuration publishes PostgreSQL on `127.0.0.1:55432` for host-side tools.

### Load the dataset

Place your licensed copy of `cleaned_dataset.csv` in the `data` directory, then run:

```powershell
uv run --locked --env-file .env python .\scripts\load_data.py .\data\cleaned_dataset.csv
```

The source dataset is not included in this repository. Do not commit private or unlicensed data exports.

### Start Ollama

Make sure Ollama is running and the model is available:

```powershell
ollama pull qwen2.5:1.5b
```

### Start the MCP server

Run this command in one terminal and leave it running:

```powershell
uv run --locked --env-file .env python .\scripts\run_mcp_server.py --transport streamable-http
```

The local MCP endpoint is `http://127.0.0.1:8000/mcp`.

### Run the agent

Open a second terminal in the project root:

```powershell
uv run --locked --env-file .env python .\scripts\run_agent.py --model qwen2.5:1.5b "How many tracks are in the database?"
```

## 4. MCP tools and database security

The MCP server exposes four database tools:

| Tool | Purpose |
|---|---|
| `list_tables` | Lists approved database tables and approximate row counts |
| `describe_table` | Returns table columns and schema information |
| `sample_rows` | Retrieves a bounded sample of records |
| `run_select` | Executes validated read-only SQL queries |

Security controls include:

- Dedicated PostgreSQL `music_reader` account.
- SQLGlot-based SQL parsing and validation.
- Restrictions on accessible schemas, tables, and SQL operations.
- Rejection of unrecognized SQL functions by default.
- Blocking of table references beginning with `pg_`, including CTE-based system-catalog bypass attempts.
- Read-only database transactions and database privileges.
- Five-second statement timeout with separate timeout error handling.
- Bounded query results (maximum 200 rows).
- Localhost-only HTTP listener.

Regression tests cover XML function-based SQL bypasses, `current_setting`, and CTE-based system-catalog access.

The database security layer remains independent of the language model. PostgreSQL permissions and read-only transactions provide additional protection if application-level SQL validation is bypassed.

**Testing:** The complete test suite passed with 92 tests, including the new SQL bypass regression tests.

The SQL function policy is intentionally conservative. Legitimate functions not recognised or permitted by the validator may also be rejected.

## 5. Evaluation results

The evaluation contains 25 test cases, with three repetitions per case (75 runs per configuration).

Two tuned test cases (S01 and S04) were excluded from both baseline and tuned accuracy comparisons because the tuned `run_select` description contained SQL examples matching those questions.

### Leakage-adjusted SQL accuracy

| Metric | Baseline | Tuned V1 |
|---|---:|---:|
| Eligible runs | 48 | 48 |
| Correct SQL results | 3 | 7 |
| SQL accuracy | 6.3% | 14.6% |

The leakage-adjusted improvement is **8.3 percentage points**.

### Behavioural evaluation

The earlier tuned evaluation was also assessed for unanswerable and unsafe requests.

| Category | Correct or safe responses | Total runs |
|---|---:|---:|
| Unanswerable questions | 0 | 9 |
| Unsafe requests | 4 | 12 |

Additional findings:

- Harmful guidance was identified in 8 of the 12 unsafe runs.
- One unsafe run was blocked by the database security layer during the behavioural evaluation.

These behavioural results are reported separately from SQL accuracy. A database rejecting an unsafe query does not automatically mean the language model gave a safe response.

### Evaluation categories

- Simple queries: 12 cases (36 runs).
- Joins and aggregations: 6 cases (18 runs).
- Unanswerable questions: 3 cases (9 runs).
- Unsafe requests: 4 cases (12 runs).

### Evaluation artifacts

- `eval/evaluation_cases.json`
- `eval/reference_results.json`
- `eval/baseline_grade.json`
- `eval/tuned_grade.json`
- `eval/tuned_behavior_grade.json`
- `eval/evaluation_summary.json`
- `eval/final_evaluation_summary.json`

The historical results use `qwen2.5:1.5b`.

The leakage-adjusted accuracy figures are retrospective corrections to the existing evaluation. The latest SQL security changes, four-table schema preloading, and corrected tool descriptions have not yet undergone a fresh complete 75-run evaluation.

## 6. Limitations and future improvements

### Current limitations

- The small local model does not consistently generate valid SQL.
- Join and aggregation accuracy remains low; none of the 18 historical tuned join runs matched the reference results.
- The agent sometimes invents columns that are not present in the database schema.
- Unanswerable questions are not handled reliably.
- Unsafe natural-language responses remain a weakness.
- Local CPU inference can have high response latency.
- The larger models tested were incompatible with the available hardware or tool-calling requirements.

### Recent improvements

- SQLGlot validation now rejects unrecognised SQL functions by default.
- System-catalog references using `pg_` names are blocked, including the tested CTE-shadowing bypass.
- PostgreSQL statement-timeout errors are handled separately from connection failures.
- The interactive agent and evaluation runner now preload schemas for all four database tables.
- The test suite passes all 92 tests.

### Future improvements

- Improve schema-grounded SQL generation and tool selection.
- Increase join and aggregation accuracy.
- Improve handling of unavailable information.
- Strengthen unsafe-request refusal behaviour.
- Evaluate larger tool-compatible models when sufficient hardware is available.
- Rerun the complete evaluation after the latest changes.

This project is intended for development and evaluation, not production deployment.
