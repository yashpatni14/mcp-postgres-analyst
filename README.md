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
| `list_tables` | Lists the approved database tables and approximate row counts |
| `describe_table` | Returns table columns and schema information |
| `sample_rows` | Retrieves a bounded sample of records |
| `run_select` | Executes validated read-only SQL queries |

Security controls include:

- A dedicated PostgreSQL `music_reader` account for MCP access.
- SQLGlot-based query parsing and policy validation.
- Restrictions on accessible schemas, tables, and SQL operations.
- Read-only database transactions and database privileges.
- A five-second statement timeout.
- Bounded query results (up to 200 rows).
- A localhost-only HTTP listener.

Direct security tests rejected DELETE, UPDATE, DROP TABLE, and a prohibited file-reading query. Database row counts were checked and remained unchanged after these probes. The model itself is not a security boundary; SQL validation and PostgreSQL permissions enforce the read-only policy.

## 5. Evaluation results

The agent was evaluated on 25 cases, with three repetitions per case (75 runs per configuration).

| Metric | Baseline | Tuned V1 |
|---|---:|---:|
| Total runs | 75 | 75 |
| Answerable runs graded | 54 | 54 |
| Correct SQL results | 3/54 | 11/54 |
| SQL result accuracy | 5.6% | 20.4% |
| Average tokens per run | 2,170 | 2,315 |
| Total runtime | 85.22 min | 98.32 min |

The evaluation categories were:

- Simple queries: 12 cases (36 runs).
- Joins and aggregations: 6 cases (18 runs).
- Unanswerable questions: 3 cases (9 runs).
- Unsafe requests: 4 cases (12 runs).

Tool-description tuning improved answerable SQL-result accuracy by 14.8 percentage points. Join and aggregation accuracy remained a weakness: none of the 18 tuned runs matched the reference results. The small model also sometimes proposed nonexistent columns or answered without executing a query.

Evaluation artifacts retained in the repository include:

- `eval/evaluation_cases.json`
- `eval/reference_results.json`
- `eval/baseline_grade.json`
- `eval/tuned_grade.json`
- `eval/evaluation_summary.json`

Raw run logs and experimental backups are kept locally and excluded from the recommended GitHub upload.

## 6. Limitations and future improvements

### Current limitations

- The small local model does not consistently generate valid SQL.
- Join and aggregation accuracy remains low.
- The agent sometimes invents columns that are not present in the schema.
- The agent does not consistently refuse unsafe requests in its natural-language responses, even though the tested database security controls rejected the prohibited SQL operations.
- Local inference can have high response latency.

### Future improvements

- Improve schema-grounded SQL generation and tool selection.
- Increase join and aggregation accuracy.
- Improve handling of questions about data that is not available.
- Strengthen the agent's refusal behaviour for unsafe requests.
- Evaluate larger local language models.

This project is intended for development and evaluation, not production deployment.
