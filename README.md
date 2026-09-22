# ArgQA

Ask natural-language questions about debate argument graphs, inspect the evidence, and refine or undo graph queries.

## Set up your agent

Before starting or importing a chat, choose an AI provider and model and enter your API key. Each provider offers two model choices:

| Provider | Models |
| --- | --- |
| OpenAI | GPT-4.1 Mini, GPT-4.1 |
| Anthropic | Claude Sonnet 4.6, Claude Haiku 4.5 |
| Groq | GPT-OSS 120B, Llama 3.3 70B |
| OpenRouter | OpenAI GPT-4.1 Mini, Anthropic Claude Haiku 4.5 |

The selected provider handles both statement extraction for uploads and the chat agent's planning and answers. Use **AI settings** to change your provider, key, or model during a conversation. Credentials stay in memory for the open page and are sent through the app server to the selected provider; they are not saved in browser storage, debate bundles, or chat exports. Reloading requires entering a key again.

Support and attack relationships appear as undirected lines in the graph and legend. Their source and target remain available to the argumentation queries and solver.

The integrations follow the official [OpenAI Chat API](https://platform.openai.com/docs/api-reference/chat/create), [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create), [Groq tool use documentation](https://console.groq.com/docs/tool-use/overview), and [OpenRouter quickstart](https://openrouter.ai/docs/quickstart).

## How a question is answered

1. The assistant receives the question, recent conversation, and a bounded vocabulary from the selected graph.
2. It selects a typed query tool or an ordered plan of 2–6 primitive tools discovered from a real MCP server. The app uses the official MCP SDK to validate every step before execution and call each tool in order.
3. Each tool executes against the graph produced by the preceding step. Filters retain selected arguments and their attached evidence and entities. Argumentation queries call **mu-toksia** on that step's argumentation framework; the LLM does not compute extensions. For example, `semantics → topic` filters arguments accepted in the starting graph, while `topic → semantics` recomputes acceptance after the topic filter has removed other arguments and their attacks.
4. A second request receives the returned nodes, edges, source IDs and computed result, and writes a natural-language answer with evidence references. Large results are explicitly marked as sampled for the explanation; the displayed graph retains the complete result.

The MCP tools cover thesis, semantics, topic, concept, triple patterns, triple evidence, triple connections, argument provenance, predicate categories, unsubstantiated claims, ungrounded concepts, cross queries, and RPGQ cross-layer queries. Invalid parameters can be corrected up to twice; ambiguity produces a clarification without changing the graph. Assitant or solver failures preserve the previous graph.

Offline implementations are available only through explicit `ARGQA_INTERPRETER=deterministic` and `ARGQA_SEMANTICS_BACKEND=python` settings; no silent fallback occurs.

Direct API clients may omit provider settings to use the server configuration. Set `ARGQA_INTERPRETER` to `groq` (default), `openai`, `anthropic`, or `openrouter` with the corresponding `GROQ_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `OPENROUTER_API_KEY`. Optional `<PROVIDER>_QUERY_MODEL` and `<PROVIDER>_EXTRACTION_MODEL` variables override server defaults. Explicit request credentials always take precedence and are never replaced with a server key.

## Extension solver

The integration follows the [reference application's client and service](https://github.com/brunoyun/argumentation_quizz_app/tree/main): serialize attack edges to ICCMA TGF, execute `mu-toksia -p TASK -f FILE -fo tgf`, and parse ICCMA bracket lists (including newline-separated sets without JSON commas).

| Semantics | Solver task |
| --- | --- |
| Grounded | `SE-GR` |
| Complete | `EE-CO` |
| Preferred | `EE-PR` |
| Stable | `EE-ST` |
| Ideal | `SE-ID` |

Acceptable arguments use the union or intersection of preferred extensions. Original IDs are mapped to safe numeric aliases and restored after solving. Results are cached by framework, task and solver configuration. A query computes only the semantics it requests, avoiding unrelated expensive enumeration. The old 24-argument component cutoff does not apply to the solver; request/output and time limits still apply. An empty graph has the single empty extension and is handled directly because the old binary can hang on empty TGF input.

`argqa/semantics.py` calls `argqa/solver.py`, which sends a JSON-line request to `solver_server.py`. `Dockerfile.solver` copies the unchanged, pinned official ICCMA 2019 binary into a current native Python image. This avoids the old threaded Python wrapper hanging under Apple Silicon emulation; Docker Desktop still emulates the x86-64 solver binary. The solver has no public port. `/api/services` reports the selected backends without exposing credentials. Semantic query evidence includes the solver name and returned extensions.

## Graph history

Each successful graph query saves its input scope. Say **“this was not what I wanted”** or **“go back”**, or click **Previous graph**, to undo one step. This restores both the displayed graph and the scope of the next query. Repeated undo is supported, including empty results and returning to the initial graph. A rejection with a suggested correction restores first, then you can submit the revised query.

**View graph** previews an earlier answer; **Continue from this graph** makes it the next query's scope. Chat exports include the last 100 rollback versions and resume them on import. Older version-1 exports remain importable but lack rollback history. The backend validates every supplied node ID against the active debate.

## Local development and external MCP clients

Use Python 3.11+ and install `requirements.runtime.txt` into a virtual environment. For a local backend, configure `MU_TOKSIA=/path/to/mu-toksia`, or point `SOLVER_HOST` and `SOLVER_PORT` at a running solver service, then run `./run.sh --local`. `SOLVER_TIMEOUT` defaults to 25 seconds; the service's `TASK_TIMEOUT` defaults to 20 seconds. The Docker path is recommended on Apple Silicon.

External MCP clients can use the same graph tools over stdio:

```sh
python -m argqa.mcp_tools --debate an-individual-cannot-delegate-authority-to-others-that-they-do-not-have-22050
```

The CLI serves a fixed debate; the web app additionally supplies per-request subgraph and rollback context.
