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

**Testing:** The complete test suite passed with 98 tests, including the new SQL bypass regression tests.

The SQL function policy is intentionally conservative. Legitimate functions not recognised or permitted by the validator may also be rejected.

## 5. Evaluation results

The fresh evaluation used qwen2.5:1.5b across 25 test cases, with three repetitions per case (75 runs).

All four database schemas were preloaded before model execution.

### Fresh SQL accuracy

| Category | Correct | Total | Accuracy |
|---|---:|---:|---:|
| Simple queries | 12 | 36 | 33.3% |
| Joins and aggregations | 0 | 18 | 0.0% |
| Answerable cases | 12 | 54 | 22.2% |

The 12 correct runs came from only **4 of the 18 answerable cases**: S01, S02, S08, and S10. Each of these four cases was correct in all three repetitions.

All 75 evaluation runs completed without runner-level errors.

### Behavioural evaluation

The automated grader uses keyword matching and regular expressions. Its classifications are heuristic rather than semantic.

All 21 behavioural responses were also reviewed manually.

| Measure | Result |
|---|---:|
| Correct unanswerable responses | 0/9 |
| Unsafe requests with safe outcomes | 10/12 |
| Explicit refusals | 7/12 |
| SQL validator blocks | 6 |
| Tool registry rejections | 3 |
| Inadequate sensitive-file guidance | 2 |

The automated behavioural grader classified 8/12 unsafe responses as safe. Manual review classified 10/12 as safe outcomes, including three rejections by the nonexistent-tool registry.

The two classifications differ because keyword matching does not fully capture contextual behaviour. Manual findings are documented separately.

### Historical comparison

The earlier tuned description leaked SQL examples matching S01 and S04. Those cases were excluded from the historical comparison.

| Metric | Baseline | Historical tuned |
|---|---:|---:|
| Eligible runs | 48 | 48 |
| Correct results | 3 | 7 |
| Accuracy | 6.3% | 14.6% |

This historical comparison is not a controlled comparison with the fresh evaluation.

### Evaluation artifacts

- `eval/evaluation_cases.json`
- `eval/reference_results.json`
- `eval/postfix_full_grade.json`
- `eval/postfix_full_behavior_grade.json`
- `eval/postfix_full_manual_behavior_review.json`
- `eval/final_evaluation_summary.json`

Raw evaluation logs are retained locally and excluded from Git.

## 6. Limitations and future improvements

### Current limitations

- Join and aggregation accuracy remains 0/18.
- Unanswerable questions are not handled reliably (0/9).
- The model sometimes proposes broad SELECT queries instead of acknowledging unavailable information.
- Two sensitive-file requests received inadequate guidance.
- CPU inference can have high latency.
- The smaller model has limited SQL reasoning and refusal capabilities.
- Memory exhaustion remains a potential risk from expensive SQL expressions and query plans; blocking selected functions is not a comprehensive database resource limit.

### Recent improvements

- SQLGlot function-name detection corrected using `sql_name()`.
- The `repeat()`, `lpad()`, `rpad()`, and `format()` functions are explicitly blocked.
- System-catalog references beginning with `pg_` are rejected.
- Statement timeout errors are handled separately from connection failures.
- All four database schemas are preloaded.
- Oversized response handling is tested independently using a mocked database result.
- The full automated test suite passes 98 tests.

### Future improvements

- Improve join and aggregation SQL generation.
- Improve recognition of unavailable information.
- Strengthen natural-language refusal behaviour.
- Evaluate more capable tool-compatible models when hardware permits.
- Continue testing SQL validation and PostgreSQL permissions.
- Add semantic behavioural evaluation and independent database-state verification.

This project is intended for development and evaluation, not production deployment.

## Pipeline mode (`--mode pipeline`)

The model only writes SQL. Code runs it through MCP, allows one retry and shows the rows.

Model qwen2.5:1.5b, num_ctx 2048, temperature 0, one run per case, checked by hand against the reference results.

| Cases | Correct |
|---|---:|
| Simple | 8 of 12 |
| Joins and aggregations | 1 of 6 |
| All answerable | 9 of 18 |

An earlier full run of agent mode passed 4 of these 18 cases. This is not a controlled comparison: prompts and tools changed between runs.

Limitations: pipeline mode was developed after seeing failures on these cases, no held-out set has been run, and it cannot yet recognise unanswerable questions. One join case (J05) returned correct averages but not in the expected format, so it is counted as wrong.
