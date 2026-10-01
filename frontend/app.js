const API_BASE = window.AAG_API_BASE ?? (window.location.port === "5500"
  ? `${window.location.protocol}//${window.location.hostname}:8000`
  : window.location.origin);

const COLORS = {
  arg:       { bg: "#f8e2b4", border: "#b18338", font: "#4a351a" },
  thesis:    { bg: "#d5e6f7", border: "#638eba", font: "#1f3e60" },
  argDim:    { bg: "#eeeae0", border: "#b5afa0", font: "#6b6557" },
  entity:    { bg: "#e1e8ee", border: "#728897", font: "#304854" },
};
const PREDICATE_COLORS = {
  prohibition:  { bg: "#f4d8d2", border: "#b8675b", font: "#6b332c" },
  permission:   { bg: "#dcedd4", border: "#71965e", font: "#36512a" },
  definitional: { bg: "#d6ece6", border: "#60998d", font: "#2b554c" },
  causal:       { bg: "#f8e2b4", border: "#b18338", font: "#4a351a" },
  attribution:  { bg: "#e5dff3", border: "#8a77b4", font: "#4e3e75" },
  other:        { bg: "#e3e8ec", border: "#8797a3", font: "#435763" },
};

const EDGE_COLORS = {
  Support: "#548042",
  Attack: "#b85c4e",
  contains: "#88969d",
  co_reference: "#637f92",
  has_subject: "#6b8797",
  has_object: "#6b8797",
  SELECTS: "#ad7627",
};

let messages = [];
let debateBundle = null;
let displayedGraph = null;
let activeDebateId = null;
let currentSubgraph = null;
let currentGraphLabel = "Initial graph";
let graphHistory = new GraphHistory();
let queryPending = false;
let responseCount = 0;
let network = null;
let fullGraph = { nodes: [], edges: [] };
let allNodesDataSet = null;
let allEdgesDataSet = null;
// Credentials stay in page memory, outside chat history, exports, and browser storage.
let aiSettings = null;
let providerOptions = [];
document.addEventListener("DOMContentLoaded", async () => {
  wireButtons();
  wireSetup();
  wireAISetup();
  await Promise.allSettled([populateDebateList(), populateProviders()]);
});

async function populateProviders() {
  const retry = document.getElementById("retry-providers");
  retry.disabled = true;
  try {
    const data = await apiJSON("/api/providers");
    providerOptions = data.providers;
    updateProviderModel();
    retry.hidden = true;
  } catch {
    document.getElementById("ai-model-hint").textContent = "Could not load the available models. Please retry.";
    retry.hidden = false;
  } finally {
    retry.disabled = queryPending;
  }
}

function providerName(provider) {
  return {groq: "Groq", openai: "OpenAI", anthropic: "Anthropic", openrouter: "OpenRouter"}[provider] || provider;
}

function updateProviderModel() {
  const provider = document.getElementById("ai-provider").value;
  const model = document.getElementById("ai-model");
  const config = providerOptions.find(option => option.id === provider);
  model.replaceChildren();
  for (const choice of config?.models || []) {
    const option = document.createElement("option");
    option.value = choice.id;
    option.textContent = choice.name;
    model.appendChild(option);
  }
  if (config) model.value = config.default_model;
  model.disabled = queryPending || !model.options.length;
  document.getElementById("ai-model-hint").textContent = config
    ? "Your selected model handles statement extraction and chat."
    : "Models are unavailable. Please retry loading the provider settings.";
}

function showAISetup() {
  document.getElementById("workspace").hidden = true;
  document.getElementById("welcome").hidden = false;
  document.getElementById("ai-setup").scrollIntoView({block: "start"});
}

function saveAISettings() {
  const provider = document.getElementById("ai-provider").value;
  const key = document.getElementById("ai-key");
  const model = document.getElementById("ai-model");
  const apiKey = key.value.trim();
  const modelId = model.value.trim();
  const status = document.getElementById("ai-settings-status");
  let error = "";
  let field = key;
  if (!apiKey) error = `Enter your ${providerName(provider)} API key before starting chat.`;
  else if (/\s/.test(apiKey)) error = "The API key cannot contain spaces or line breaks.";
  else if (!providerOptions.find(option => option.id === provider)?.models.some(option => option.id === modelId)) {
    error = "Choose an available model before starting chat."; field = model;
  }
  if (error) {
    status.textContent = error;
    showAISetup();
    field.focus();
    return false;
  }
  status.textContent = "";
  aiSettings = {provider, api_key: apiKey, model: modelId};
  document.getElementById("active-ai").textContent = `${providerName(provider)} · ${modelId}`;
  maskAPIKey();
  return true;
}

function maskAPIKey() {
  document.getElementById("ai-key").type = "password";
  document.getElementById("toggle-key").textContent = "Show";
  document.getElementById("toggle-key").setAttribute("aria-label", "Show API key");
  document.getElementById("toggle-key").setAttribute("aria-pressed", "false");
}

function wireAISetup() {
  document.getElementById("ai-provider").addEventListener("change", () => {
    // Never reuse a different provider's key after switching providers.
    document.getElementById("ai-key").value = "";
    maskAPIKey();
    document.getElementById("ai-key").placeholder = `Enter your ${providerName(document.getElementById("ai-provider").value)} API key`;
    document.getElementById("ai-settings-status").textContent = "";
    updateProviderModel();
  });
  document.getElementById("retry-providers").addEventListener("click", populateProviders);
  document.getElementById("toggle-key").addEventListener("click", () => {
    const key = document.getElementById("ai-key");
    const show = key.type === "password";
    key.type = show ? "text" : "password";
    document.getElementById("toggle-key").textContent = show ? "Hide" : "Show";
    document.getElementById("toggle-key").setAttribute("aria-label", show ? "Hide API key" : "Show API key");
    document.getElementById("toggle-key").setAttribute("aria-pressed", String(show));
  });
  document.getElementById("ai-settings").addEventListener("click", () => {
    document.getElementById("setup-status").textContent = "Update your provider, key, or model, then save and return to chat.";
    showAISetup();
    document.getElementById("ai-key").focus();
  });
}

function wireButtons() {
  document.getElementById("submit-natural-language-query").addEventListener("click", runNaturalLanguageQuery);
  document.getElementById("natural-language-query").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      runNaturalLanguageQuery();
    }
  });
  document.getElementById("close-node-detail").addEventListener("click", () => {
    document.getElementById("node-detail").hidden = true;
  });
  document.getElementById("undo-graph").addEventListener("click", () => runNaturalLanguageQuery("undo"));
  document.getElementById("reset-view").addEventListener("click", () => {
    document.getElementById("query-scope").value = "initial";
    showGraphSnapshot(fullGraph, "Initial graph");
    updateScope();
  });
  document.getElementById("query-scope").addEventListener("change", () => {
    const initial = document.getElementById("query-scope").value === "initial";
    showGraphSnapshot(initial ? fullGraph : currentSubgraph || fullGraph, initial ? "Initial graph" : currentGraphLabel);
    updateScope();
  });
  document.getElementById("load-debate").addEventListener("click", () => {
    const sel = document.getElementById("debate-select");
    if (sel.value) loadDebate(sel.value);
  });
}
async function populateDebateList() {
  const select = document.getElementById("debate-select");
  try {
    const r = await fetch(`${API_BASE}/api/debates`);
    const d = await r.json();
    select.innerHTML = "";
    if (!d.debates.length) {
      select.innerHTML = `<option value="">no debates found in data/graph + data/triples</option>`;
      return;
    }
    d.debates.forEach((deb) => {
      const opt = document.createElement("option");
      opt.value = deb.id;
      opt.textContent = deb.display_name.replace(/-/g, " ");
      select.appendChild(opt);
    });
    if (d.current) {
      select.value = d.current;

    }
  } catch (e) {
    select.innerHTML = `<option value="">could not reach API — is uvicorn running?</option>`;
    setDebateTitle(null);
  }
}

async function loadDebate(debateId) {
  if (queryPending || !saveAISettings()) return;
  toggleLoading(true);
  setDebateTitle(null, "loading…");
  try {
    const r = await fetch(`${API_BASE}/api/debates/${encodeURIComponent(debateId)}/load`, { method: "POST" });
    if (!r.ok) throw new Error(await r.text());
    await afterDebateLoaded(debateId);

  } catch (e) {
    document.getElementById("setup-status").textContent = "Could not load that debate. " + e.message;
  }
  toggleLoading(false);
}

async function afterDebateLoaded(debateId) {
  const bundle = await apiJSON(`/api/debates/active/bundle?debate_id=${encodeURIComponent(debateId)}`);
  const graph = await apiJSON("/api/graph");
  activateChat({debate_id: debateId, bundle, graph});
}

function activateChat(data) {
  activeDebateId = data.debate_id;
  debateBundle = data.bundle;
  fullGraph = data.graph;
  messages = [];
  document.getElementById("chat-status").textContent = "";
  currentSubgraph = null;
  currentGraphLabel = "Initial graph";
  graphHistory = new GraphHistory();
  responseCount = 0;
  document.getElementById("natural-language-query").value = "";
  document.getElementById("chat-history").replaceChildren();
  document.getElementById("node-detail").hidden = true;
  document.getElementById("query-scope").value = "initial";
  updateScope();
  setDebateTitle(debateBundle.argument_graph.debate_name);
  document.getElementById("welcome").hidden = true;
  document.getElementById("workspace").hidden = false;
  document.getElementById("back-chat").hidden = false;
  showGraphSnapshot(fullGraph, "Initial graph");
  appendMessage("assistant", "Your debate is ready. Ask about its arguments, inspect the extracted evidence, or explore which arguments are accepted.");

}

function setDebateTitle(name, fallback) {
  const el = document.getElementById("debate-title");
  if (name) {
    el.textContent = name.replace(/-/g, " ");
    el.classList.remove("no-debate");
  } else {
    el.textContent = fallback || "no debate loaded";
    el.classList.add("no-debate");
  }
}
function toggleLoading(on) {
  queryPending = on;
  for (const id of ["submit-natural-language-query", "load-debate", "query-scope", "reset-view", "undo-graph", "upload-debate", "import-chat", "import-welcome", "export-chat", "new-debate", "back-chat", "graph-file", "chat-file", "debate-select", "upload-tab", "examples-tab", "ai-provider", "ai-model", "ai-key", "toggle-key", "retry-providers", "ai-settings"]) {
    document.getElementById(id).disabled = on;
  }
  document.getElementById("submit-natural-language-query").textContent = on ? "…" : "Send";
  document.getElementById("chat-history").setAttribute("aria-busy", String(on));
  document.getElementById("ai-model").disabled = on || !providerOptions.length;
  updateScope();
}

function updateScope() {
  const scope = document.getElementById("query-scope");
  scope.options[0].disabled = currentSubgraph === null;
  document.getElementById("undo-graph").disabled = queryPending || !graphHistory.previous();
}

function formatGraphCounts(graph) {
  const formatCount = (count, name) => `${count} ${name}${count === 1 ? "" : "s"}`;
  const nodeTypes = [
    ["argument", "argument"],
    ["triple", "statement"],
    ["entity", "entity"],
  ].map(([layer, name]) => {
    const count = graph.nodes.filter(node => node.layer === layer).length;
    return name === "entity" ? `${count} ${count === 1 ? "entity" : "entities"}` : formatCount(count, name);
  });
  const counts = [
    [graph.edges.filter(edge => edge.type === "Attack").length, "attack"],
    [graph.edges.filter(edge => edge.type === "Support").length, "support"],
  ];
  return [
    `${formatCount(graph.nodes.length, "node")} (${nodeTypes.join(", ")})`,
    ...counts.map(([count, name]) => formatCount(count, name)),
  ].join(" · ");
}

function showGraphSnapshot(graph, label) {
  displayedGraph = {graph: structuredClone(graph), label};
  document.getElementById("node-detail").hidden = true;
  document.getElementById("graph-state").textContent = `${label} · ${formatGraphCounts(graph)}`;
  renderGraph(graph, { initialView: true });
}

function appendMessage(role, text, data = null, validateOnly = false) {
  if (!validateOnly) messages.push({role, text, data: data ? structuredClone(data) : null});
  const item = document.createElement("article");
  item.className = `chat-message ${role}`;
  const label = document.createElement("strong");
  label.textContent = role === "user" ? "You" : "Assistant";
  const body = document.createElement("p");
  body.className = "answer-text";
  const evidence = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "View evidence";
  const meta = document.createElement("div");
  meta.className = "answer-meta";
  evidence.append(summary, meta);
  item.append(label, body);
  if (data?.subgraph && data.details?.natural_language?.interpretation?.family !== "unmatched") {
    const snapshot = structuredClone(data.subgraph);
    const number = validateOnly ? responseCount + 1 : ++responseCount;
    const view = document.createElement("button");
    view.className = "view-graph";
    view.textContent = `View graph · ${formatGraphCounts(snapshot)}`;
    view.setAttribute("aria-label", `View graph for response ${number} · ${formatGraphCounts(snapshot)}`);
    view.addEventListener("click", () => showGraphSnapshot(snapshot, `Response ${number}`));
    item.appendChild(view);
    const resume = document.createElement("button");
    resume.className = "view-graph";
    resume.textContent = "Continue from this graph";
    resume.addEventListener("click", () => {
      if (queryPending) return;
      const useCurrent = document.getElementById("query-scope").value === "current" && currentSubgraph !== null;
      graphHistory.push(useCurrent ? currentSubgraph.nodes.map(node => node.id) : null,
                        useCurrent ? currentGraphLabel : "Initial graph");
      currentSubgraph = structuredClone(snapshot);
      currentGraphLabel = `Response ${number}`;
      document.getElementById("query-scope").value = "current";
      showGraphSnapshot(currentSubgraph, currentGraphLabel);
      updateScope();
      appendMessage("assistant", `Continuing from response ${number}'s graph.`);
    });
    item.appendChild(resume);
  }
  if (data?.node_ids?.length || data?.details?.natural_language) item.appendChild(evidence);
  appendPlanning(item, data);
  setAnswer(text, data, body, meta);
  if (validateOnly) return;
  document.getElementById("chat-history").appendChild(item);
  item.scrollIntoView({ block: "nearest" });
}

function appendPlanning(item, data) {
  const nl = data?.details?.natural_language;
  if (!nl) return;
  const panel = document.createElement("details");
  panel.className = "query-planning";
  const summary = document.createElement("summary");
  summary.textContent = "View planning";
  const content = document.createElement("div");
  content.className = "answer-meta";
  const metadata = document.createElement("dl");
  metadata.className = "planning-meta";
  const add = (label, value) => {
    const term = document.createElement("dt");
    term.textContent = label;
    const detail = document.createElement("dd");
    detail.textContent = value;
    metadata.append(term, detail);
  };
  add("Scope", data.context?.scope === "initial" ? "Initial debate graph" :
    data.context?.scope === "subgraph" ? "Selected subgraph" : "Not recorded in this response");
  if (nl.provider) add("Interpreter", nl.provider === "groq" ? "LLM Agent" : nl.provider);
  if (data.details?.pipeline?.length) add("Execution", "Each step uses the previous result");
  const calls = Array.isArray(nl.tool_calls) ? nl.tool_calls.filter(call => call && typeof call === "object") : [];
  if (calls.length) add("Tool sequence", `${calls.length} recorded ${calls.length === 1 ? "step" : "steps"}`);
  content.appendChild(metadata);
  if (calls.length) {
    const heading = document.createElement("h3");
    heading.textContent = "Tools · execution order";
    content.appendChild(heading);
    const list = document.createElement("ol");
    list.className = "tool-call-list";
    calls.forEach((call, index) => {
      const step = document.createElement("li");
      step.className = "tool-call";
      const header = document.createElement("div");
      header.className = "tool-call-header";
      const name = document.createElement("code");
      name.className = "tool-call-name";
      name.textContent = call.name || "Unknown tool";
      const status = document.createElement("span");
      const rejected = call.executed === false || call.status === "rejected";
      const failed = call.is_error || call.status === "failed";
      status.className = `call-status${rejected ? " rejected" : failed ? " failed" : ""}`;
      status.textContent = rejected ? "Not executed" : failed ? "Failed" : "Completed";
      header.append(name, status);
      const info = [rejected ? "Validation rejected" : call.kind === "planner" || call.name === "clarify_question" ? "Planner action" : "MCP tool"];
      if (Number.isInteger(call.attempt)) info.push(`Attempt ${call.attempt}`);
      if (Number.isFinite(call.duration_ms)) info.push(formatCallDuration(call.duration_ms));
      const detail = document.createElement("p");
      detail.className = "call-detail";
      detail.textContent = info.join(" · ");
      step.append(header, detail);
      if (Number.isInteger(call.input_argument_count) && Number.isInteger(call.output_argument_count)) {
        const scope = document.createElement("p");
        scope.className = "call-detail";
        const inputScope = call.input_scope === "initial" ? "Initial debate graph"
          : call.input_scope === "subgraph" ? "Selected subgraph"
            : /^step_\d+$/.test(call.input_scope || "") ? `Result of step ${call.input_scope.slice(5)}` : "Input graph";
        scope.textContent = `${inputScope} · ${call.input_argument_count} → ${call.output_argument_count} arguments`;
        if (Number.isInteger(call.input_node_count) && Number.isInteger(call.output_node_count)) {
          scope.textContent += ` · ${call.input_node_count} → ${call.output_node_count} nodes`;
        }
        step.appendChild(scope);
      }
      if (call.error) {
        const error = document.createElement("p");
        error.className = "call-detail";
        error.textContent = call.error;
        step.appendChild(error);
      }
      const solverCalls = Array.isArray(call.solver_calls) ? call.solver_calls.filter(solver => solver && typeof solver === "object") : [];
      solverCalls.forEach((solver, solverIndex) => appendSolverCall(step, solver, `${index + 1}.${solverIndex + 1}`));
      if (!solverCalls.length && call.solver?.backend) appendSolverAttribution(step, call.solver);
      const parameters = document.createElement("details");
      parameters.className = "tool-arguments";
      const parametersSummary = document.createElement("summary");
      parametersSummary.textContent = "Input parameters";
      const args = document.createElement("pre");
      args.textContent = JSON.stringify(call.arguments ?? {}, null, 2);
      parameters.append(parametersSummary, args);
      step.appendChild(parameters);
      list.appendChild(step);
    });
    content.appendChild(list);
  } else {
    const empty = document.createElement("p");
    empty.className = "call-detail";
    empty.textContent = "No tool execution trace was recorded for this response.";
    content.appendChild(empty);
  }
  // Older exported chats contain backend attribution but no per-call solver events.
  if (data.details?.solver?.backend && !calls.some(call => call.solver?.backend || call.solver_calls?.length)) {
    appendSolverAttribution(content, data.details.solver);
  }
  panel.append(summary, content);
  item.appendChild(panel);
}

function formatCallDuration(milliseconds) {
  return milliseconds < 1000 ? `${Math.max(0, Math.round(milliseconds))} ms` : `${(milliseconds / 1000).toFixed(2)} s`;
}

function appendSolverCall(parent, solver, order) {
  const section = document.createElement("section");
  section.className = "solver-call";
  const title = document.createElement("strong");
  title.className = "solver-call-title";
  title.textContent = `${order} · ${solver.backend || solver.name || "Semantics"} solver`;
  const description = document.createElement("p");
  const semantics = solver.semantics ? `${solver.semantics} semantics` : "semantics";
  description.textContent = solver.status === "failed"
    ? `${solver.invoked ? "Solver call" : "Solver request"} to compute ${semantics} failed.`
    : solver.empty_framework
      ? "Empty argument graph · the empty extension was returned without invoking the solver."
      : solver.cache_hit
        ? `Reused cached ${semantics} computed by ${solver.backend || solver.name || "the solver"}.`
        : solver.invoked
          ? `Called to compute ${semantics}.`
          : `Requested ${semantics}; solver invocation was not recorded.`;
  const facts = [];
  if (solver.task) facts.push(`Task ${solver.task}`);
  if (solver.invoked && solver.transport) facts.push(solver.transport === "tcp" ? "Solver service" : "Local executable");
  if (Number.isFinite(solver.duration_ms)) facts.push(formatCallDuration(solver.duration_ms));
  if (Number.isInteger(solver.extension_count)) facts.push(`${solver.extension_count} ${solver.extension_count === 1 ? "extension" : "extensions"}`);
  const detail = document.createElement("p");
  detail.className = "call-detail";
  detail.textContent = facts.join(" · ");
  section.append(title, description, detail);
  if (solver.error) {
    const error = document.createElement("p");
    error.className = "call-detail";
    error.textContent = solver.error;
    section.appendChild(error);
  }
  parent.appendChild(section);
}

function appendSolverAttribution(parent, solver) {
  const note = document.createElement("p");
  note.className = "solver-call";
  const title = document.createElement("strong");
  title.className = "solver-call-title";
  title.textContent = `Semantics backend · ${solver.backend}`;
  note.append(title, document.createTextNode(solver.backend === "python"
    ? "Computed using the Python semantics backend."
    : "Solver invocation details were not recorded for this response."));
  parent.appendChild(note);
}

async function runNaturalLanguageQuery(action = "query") {
  action = action === "undo" ? "undo" : "query";
  if (queryPending || !activeDebateId) return;
  if (!aiSettings && !saveAISettings()) return;
  const input = document.getElementById("natural-language-query");
  const question = action === "undo" ? "Go back to the previous graph." : input.value.trim();
  if (action === "undo" && !graphHistory.previous()) return;
  if (!question) { input.focus(); return; }
  const useCurrent = document.getElementById("query-scope").value === "current" && currentSubgraph !== null;
  const contextNodes = useCurrent ? currentSubgraph.nodes.map(node => node.id) : null;
  const previous = graphHistory.previous();
  const previousNodes = previous ? (previous.node_ids ?? fullGraph.nodes.map(node => node.id)) : null;
  const history = messages.slice(-12).map(message => ({role: message.role, text: (message.data?.details?.natural_language?.computed_answer || message.text).slice(0, 8000)}));
  appendMessage("user", question);
  toggleLoading(true);
  try {
    const r = await fetch(`${API_BASE}/api/query/natural-language`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, debate_id: activeDebateId, context_node_ids: contextNodes,
        previous_node_ids: previousNodes, history, action, ...aiSettings }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Question failed. Please try again.");
    appendMessage("assistant", data.answer_text || "The backend returned a response.", data);
    if (action !== "undo") input.value = "";
    if (data.subgraph && data.details?.natural_language?.interpretation?.family !== "unmatched") {
      if (data.details?.action === "undo") {
        const restored = graphHistory.pop();
        currentSubgraph = restored.node_ids === null ? null : data.subgraph;
        currentGraphLabel = restored.label;
        document.getElementById("query-scope").value = restored.node_ids === null ? "initial" : "current";
        showGraphSnapshot(data.subgraph, `Restored · ${currentGraphLabel}`);
      } else {
        graphHistory.push(contextNodes, useCurrent ? currentGraphLabel : "Initial graph");
        currentSubgraph = data.subgraph;
        currentGraphLabel = `Response ${responseCount}`;
        document.getElementById("query-scope").value = "current";
        showGraphSnapshot(currentSubgraph, currentGraphLabel);
      }
      if (currentSubgraph && !currentSubgraph.nodes.length) {
        appendMessage("assistant", "This result is empty. Go back to the previous graph, or choose Initial graph to explore again.");
      }
      updateScope();
    }
  } catch (e) {
    appendMessage("assistant", "Question failed: " + e.message + " Your previous graph is still selected. You can update your key or model in AI settings.");
  } finally {
    toggleLoading(false);
    input.focus();
  }
}
function setAnswer(text, data, body, meta) {
  if (!body) { appendMessage("assistant", text, data); return; }
  body.textContent = text;
  meta.innerHTML = "";
  if (!data) return;

  if (data.details?.natural_language?.computed_answer) {
    const computed = document.createElement("p");
    computed.textContent = data.details.natural_language.computed_answer;
    meta.appendChild(computed);
  }
  if (data.details?.solver) {
    const solver = document.createElement("p");
    solver.textContent = `Extensions computed by ${data.details.solver.backend}.`;
    meta.appendChild(solver);
  }
  if (data.details?.extensions_full) {
    const extensions = document.createElement("pre");
    extensions.textContent = JSON.stringify(data.details.extensions_full, null, 2);
    extensions.style.whiteSpace = "pre-wrap";
    meta.appendChild(extensions);
  }
  if (data.details?.triple_evidence) {
    appendTripleEvidence(meta, data.details);
  }

  if (data.details && data.details.by_predicate_category) {
    const catBlock = document.createElement("div");
    catBlock.style.marginBottom = "8px";
    Object.entries(data.details.by_predicate_category).forEach(([cat, ids]) => {
      const line = document.createElement("div");
      line.textContent = `${cat}: ${ids.length}`;
      catBlock.appendChild(line);
    });
    meta.appendChild(catBlock);
  }

  if (!data.node_ids || data.node_ids.length === 0) return;
  const row = document.createElement("div");
  row.className = "chip-row";
  data.node_ids.forEach((id) => {
    const chip = document.createElement("span");
    chip.className = "chip " + (id.startsWith("arg") ? "arg" : "triple");
    chip.textContent = id;
    chip.addEventListener("click", () => focusNode(id));
    row.appendChild(chip);
  });
  meta.appendChild(row);
}

function appendTripleEvidence(meta, details) {
  const evidence = details.triple_evidence;
  if (!Array.isArray(evidence) || evidence.length === 0) return;

  const section = document.createElement("section");
  section.className = "triple-evidence";
  const heading = document.createElement("h3");
  heading.textContent = "OpenIE evidence";
  section.appendChild(heading);

  const plan = details.triple_query;
  if (plan?.triple_required) {
    const trail = document.createElement("p");
    trail.className = "triple-trail";
    trail.textContent = describeTriplePlan(plan);
    section.appendChild(trail);
  }

  const summary = document.createElement("p");
  summary.className = "evidence-summary";
  if (plan?.kind === "pattern") {
    summary.textContent = `${evidence.length} matching OpenIE statement${evidence.length === 1 ? "" : "s"} · slot-aware match`;
  } else if (plan?.kind === "argument_provenance") {
    summary.textContent = `${evidence.length} statement${evidence.length === 1 ? "" : "s"} extracted from this argument`;
  } else {
    const directCount = details.direct_triples?.length ??
      details.direct_connection_triples?.length ??
      details.answer_triple_ids?.length ??
      evidence.length;
    const expandedCount = details.coreference_expanded_triples?.length ??
      Object.keys(details.coreference_connection_paths || {}).length;
    summary.textContent = `${directCount} direct statement${directCount === 1 ? "" : "s"}` +
      (expandedCount ? ` · ${expandedCount} linked through shared entities` : "");
  }
  section.appendChild(summary);

  evidence.slice(0, 10).forEach((triple) => {
    const item = document.createElement("div");
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    item.className = "evidence-item";
    item.addEventListener("click", () => focusNode(triple.id));
    item.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        focusNode(triple.id);
      }
    });

    const source = document.createElement("span");
    source.className = "evidence-source";
    const matchLabel = triple.matched_slots?.length
      ? `matched ${triple.matched_slots.join(" + ")}`
      : triple.match === "direct" ? "direct match" : triple.match;
    source.append(`${triple.id} → `);
    if (triple.derived_from) {
      const argument = document.createElement("button");
      argument.type = "button";
      argument.className = "evidence-argument";
      argument.textContent = triple.derived_from;
      argument.title = "Open the source argument";
      argument.addEventListener("click", (event) => {
        event.stopPropagation();
        focusNode(triple.derived_from);
      });
      source.appendChild(argument);
    } else {
      source.append("no source argument");
    }
    source.append(` · ${triple.match || matchLabel} · ${matchLabel}`);
    item.appendChild(source);

    const statement = document.createElement("span");
    statement.className = "evidence-statement";
    statement.textContent = `${triple.subject} — ${triple.predicate} — ${triple.object}`;
    item.appendChild(statement);

    if (triple.source_argument?.text) {
      const provenance = document.createElement("span");
      provenance.className = "evidence-provenance";
      provenance.textContent = `Source argument: ${truncate(triple.source_argument.text, 145)}`;
      item.appendChild(provenance);
    }

    const path = details.coreference_paths?.[triple.id] || details.coreference_connection_paths?.[triple.id];
    if (path?.length) {
      const bridge = document.createElement("span");
      bridge.className = "evidence-bridge";
      bridge.textContent = `linked via: ${path.map((step) => step.entity).join(" → ")}`;
      item.appendChild(bridge);
    }
    section.appendChild(item);
  });

  appendArgumentRelations(section, details.argument_relations);
  appendRPGQBindings(section, details.rpgq_bindings);

  if (evidence.length > 10) {
    const remainder = document.createElement("p");
    remainder.className = "evidence-summary";
    remainder.textContent = `Showing 10 of ${evidence.length} matching statements.`;
    section.appendChild(remainder);
  }
  meta.appendChild(section);
}

function appendRPGQBindings(section, bindings) {
  if (!Array.isArray(bindings) || bindings.length === 0) return;
  const block = document.createElement("div");
  block.className = "rpgq-bindings";
  const heading = document.createElement("span");
  heading.textContent = "Cross-layer witness";
  block.appendChild(heading);
  bindings.forEach((binding) => {
    const evidencePath = binding.witnesses?.evidence?.[0];
    const topicPath = binding.witnesses?.topic_relation?.[0];
    const row = document.createElement("button");
    row.type = "button";
    row.className = "rpgq-binding";
    const evidenceNodes = evidencePath?.nodes || [];
    const evidenceId = evidenceNodes[evidenceNodes.length - 1] || "statement";
    const topic = formatRPGQPath(topicPath?.nodes || []);
    row.textContent = `${binding.argument}: evidence ${evidenceId} · authority path ${topic}`;
    row.addEventListener("click", () => focusNode(binding.argument));
    block.appendChild(row);
  });
  section.appendChild(block);
}

function formatRPGQPath(nodes) {
  if (!nodes.length) return "not found";
  return nodes.map((node) => node.startsWith("entity:") ? "shared entity" : node).join(" → ");
}

function appendArgumentRelations(section, relations) {
  if (!Array.isArray(relations) || relations.length === 0) return;
  const block = document.createElement("div");
  block.className = "evidence-relations";
  const heading = document.createElement("span");
  heading.textContent = "Argumentation relations";
  block.appendChild(heading);
  relations.slice(0, 8).forEach((relation) => {
    const row = document.createElement("button");
    row.type = "button";
    row.className = `evidence-relation ${relation.type === "Attack" ? "attack" : "support"}`;
    row.textContent = `${relation.from} — ${relation.type} → ${relation.to}`;
    row.addEventListener("click", () => focusNode(relation.to));
    block.appendChild(row);
  });
  if (relations.length > 8) {
    const more = document.createElement("span");
    more.className = "evidence-relation-more";
    more.textContent = `+ ${relations.length - 8} more relation${relations.length === 9 ? "" : "s"}`;
    block.appendChild(more);
  }
  section.appendChild(block);
}

function describeTriplePlan(plan) {
  if (plan.kind === "pattern") {
    const slots = [];
    if (plan.plan?.subject) slots.push("subject");
    if (plan.plan?.predicate_terms?.length) slots.push("relation");
    if (plan.plan?.object) slots.push("object");
    return `Triple-native match on ${slots.join(" + ")} → source argument`;
  }
  if (plan.kind === "connection") {
    return "Both concepts must occur in one OpenIE statement → source argument";
  }
  if (plan.kind === "argument_provenance") {
    return "Source argument → extracted OpenIE statement → support/attack neighbours";
  }
  if (plan.kind === "rpgq_cross_layer") {
    return "RPGQ: preferred membership ∧ same argument's OpenIE evidence ∧ topic path";
  }
  return "OpenIE statement match → source argument";
}

function truncate(text, maxLength) {
  return text.length > maxLength ? `${text.slice(0, maxLength - 1)}…` : text;
}
// Detect an undirected forest in the argument layer; evidence links may contain cycles.
function argumentTreeLevels(graph) {
  const args = graph.nodes.filter(n => n.layer === "argument");
  if (!args.length) return null;
  const neighbors = new Map(args.map(n => [n.id, new Set()]));
  const outgoing = new Set();
  for (const edge of graph.edges) {
    if (!["Support", "Attack"].includes(edge.type) || !neighbors.has(edge.from) || !neighbors.has(edge.to)) continue;
    if (edge.from === edge.to) return null;
    neighbors.get(edge.from).add(edge.to);
    neighbors.get(edge.to).add(edge.from);
    outgoing.add(edge.from);
  }
  const levels = new Map();
  const remaining = new Set(neighbors.keys());
  while (remaining.size) {
    const component = new Set();
    const queue = [remaining.values().next().value];
    for (let i = 0; i < queue.length; i++) {
      const id = queue[i];
      if (component.has(id)) continue;
      component.add(id);
      for (const next of neighbors.get(id)) if (!component.has(next)) queue.push(next);
    }
    const edgeCount = [...component].reduce((sum, id) => sum + neighbors.get(id).size, 0) / 2;
    if (edgeCount !== component.size - 1) return null;
    const thesis = debateBundle?.argument_graph?.thesis_id;
    const root = component.has(thesis) ? thesis : [...component].find(id => !outgoing.has(id)) || queue[0];
    const walk = [[root, 0]];
    for (let i = 0; i < walk.length; i++) {
      const [id, depth] = walk[i];
      if (levels.has(id)) continue;
      levels.set(id, depth * 3);
      remaining.delete(id);
      for (const next of neighbors.get(id)) if (!levels.has(next)) walk.push([next, depth + 1]);
    }
  }
  for (const node of graph.nodes) {
    if (levels.has(node.id) || node.layer === "entity") continue;
    const parent = node.raw?.derived_from || graph.edges.find(e => e.type === "contains" && e.to === node.id)?.from;
    levels.set(node.id, (levels.get(parent) ?? 0) + 1);
  }
  for (const node of graph.nodes.filter(n => n.layer === "entity")) {
    const attached = graph.edges.filter(e => e.to === node.id || e.from === node.id)
      .map(e => levels.get(e.from === node.id ? e.to : e.from)).filter(Number.isFinite);
    levels.set(node.id, attached.length ? Math.max(...attached) + 1 : 2);
  }
  return levels;
}

function renderGraph(graphData, opts = {}) {
  if (!window.vis?.DataSet || !window.vis?.Network) {
    showGraphError("The graph renderer could not be loaded. Reload the page and try again.");
    return;
  }

  hideGraphError();
  const levels = argumentTreeLevels(graphData);
  const nodes = graphData.nodes.map(n => ({...toVisNode(n), ...(levels ? {level: levels.get(n.id)} : {})}));
  const edges = graphData.edges.map(toVisEdge);

  allNodesDataSet = new vis.DataSet(nodes);
  allEdgesDataSet = new vis.DataSet(edges);

  const container = document.getElementById("network");
  const data = { nodes: allNodesDataSet, edges: allEdgesDataSet };
  const options = {
    autoResize: true,
    layout: levels ? { hierarchical: { enabled: true, direction: "UD", sortMethod: "directed",
      levelSeparation: 170, nodeSpacing: 220, treeSpacing: 280, shakeTowards: "roots" } } : { improvedLayout: true },
    physics: levels ? false : {
      solver: "forceAtlas2Based",
      forceAtlas2Based: { gravitationalConstant: -60, springLength: 120, springConstant: 0.06 },
      stabilization: { iterations: 150, fit: false },
    },
    interaction: { hover: true, tooltipDelay: 120, zoomView: true },
    nodes: {
      shape: "box",
      shapeProperties: { borderRadius: 3 },
      margin: 8,
      font: { face: "IBM Plex Sans", size: 12 },
      borderWidth: 1.5,
    },
    edges: {
      arrows: { to: { enabled: true, scaleFactor: 0.55 } },
      font: { size: 9, color: "#5a6a75", strokeWidth: 3, strokeColor: "#f7f5f0", face: "IBM Plex Mono" },
      smooth: levels ? { type: "cubicBezier", forceDirection: "vertical", roundness: 0.35 } : { type: "dynamic" },
    },
  };

  if (network) network.destroy();
  network = new vis.Network(container, data, options);

  network.on("click", (params) => {
    if (params.nodes.length > 0) focusNode(params.nodes[0]);
  });

  const renderedNetwork = network;
  let userAdjustedView = false;
  renderedNetwork.on("zoom", () => { userAdjustedView = true; });
  renderedNetwork.on("dragStart", () => { userAdjustedView = true; });
  const setInitialView = () => {
    if (network !== renderedNetwork || userAdjustedView || !graphData.nodes.length) return;
    const thesisId = debateBundle?.argument_graph?.thesis_id;
    const anchor = graphData.nodes.find(node => node.id === thesisId)
      || graphData.nodes.find(node => node.layer === "argument")
      || graphData.nodes[0];
    renderedNetwork.focus(anchor.id, { scale: 1.1, locked: false, animation: false });
  };
  if (opts.initialView) {
    renderedNetwork.once("stabilizationIterationsDone", setInitialView);
  }
  requestAnimationFrame(() => {
    if (network !== renderedNetwork) return;
    renderedNetwork.redraw();
    if (opts.initialView) setInitialView();
  });
}

function showGraphError(message) {
  const error = document.getElementById("graph-error");
  error.textContent = message;
  error.hidden = false;
}

function hideGraphError() {
  document.getElementById("graph-error").hidden = true;
}

function toVisNode(n) {
  const isArg = n.layer === "argument";
  const isEntity = n.layer === "entity";
  const isThesis = isArg && n.id === debateBundle?.argument_graph?.thesis_id;
  const palette = isArg
    ? (isThesis ? COLORS.thesis : COLORS.arg)
    : isEntity ? COLORS.entity : (PREDICATE_COLORS[n.raw?.predicate_type] || PREDICATE_COLORS.other);
  return {
    id: n.id,
    label: isThesis ? `Thesis · ${n.label}` : n.label,
    borderWidth: isThesis ? 3 : 1.5,
    title: escapeHtml(n.title),
    shape: isArg ? "box" : isEntity ? "diamond" : "ellipse",
    color: {
      background: palette.bg,
      border: palette.border,
      highlight: { background: palette.bg, border: "#315f73" },
      hover: { background: palette.bg, border: "#315f73" },
    },
    borderWidthSelected: 4,
    font: { color: palette.font },
    size: isArg ? undefined : isEntity ? 12 : 14,
  };
}

function toVisEdge(e) {
  const color = EDGE_COLORS[e.type] || "#6b7a84";
  const dashed = e.type === "contains" ? [4, 3]
    : e.type === "co_reference" ? [1, 3]
    : e.type === "has_subject" || e.type === "has_object" ? [2, 2] : false;
  return {
    from: e.from,
    to: e.to,
    color: { color, highlight: "#315f73", hover: "#315f73", opacity: e.type === "co_reference" ? 0.8 : 0.9 },
    dashes: dashed,
    width: e.type === "Support" || e.type === "Attack" ? 2 : 1,
    label: e.type === "Support" || e.type === "Attack" ? e.type : "",
    arrows: ["Support", "Attack", "co_reference"].includes(e.type) ? "" : "to",
  };
}
async function focusNode(nodeId) {
  try {
    const r = await fetch(`${API_BASE}/api/node/${encodeURIComponent(nodeId)}`);
    if (!r.ok) return;
    const data = await r.json();
    showNodeDetail(nodeId, data.node);
    if (network) {
      network.selectNodes([nodeId]);
      network.focus(nodeId, { scale: 1.1, animation: { duration: 300 } });
    }
  } catch (e) {  }
}

function showNodeDetail(nodeId, node) {
  const panel = document.getElementById("node-detail");
  const body = document.getElementById("node-detail-body");
  panel.hidden = false;

  if (node.layer === "argument") {
    body.innerHTML = `
      <span class="n-id">${escapeHtml(nodeId)} · argument</span>
      <div class="n-text">${escapeHtml(node.text || "")}</div>
    `;
  } else if (node.layer === "entity") {
    body.innerHTML = `
      <span class="n-id">${escapeHtml(nodeId)} · entity</span>
      <div class="triple-row"><b>${escapeHtml(node.name || node.text || "")}</b></div>
      <div class="n-text">Exact normalised value: ${escapeHtml(node.normalized || "")}</div>
    `;
  } else {
    body.innerHTML = `
      <span class="n-id">${escapeHtml(nodeId)} · statement (from ${escapeHtml(node.derived_from || "?")})</span>
      <span class="pred-badge pred-${escapeHtml(node.predicate_type || "other")}">${escapeHtml(node.predicate_type || "other")}</span>
      <div class="triple-row">
        <b>${escapeHtml(node.subject)}</b> — ${escapeHtml(node.predicate)} — <b>${escapeHtml(node.object)}</b>
      </div>
    `;
  }
}

function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
async function apiJSON(path, payload) {
  const response = await fetch(API_BASE + path, payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail :
      Array.isArray(data.detail) ? data.detail.map(item => item.msg).join("; ") : "Request failed.";
    throw new Error(detail);
  }
  return data;
}

function downloadJSON(value, filename) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url; link.download = filename; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function readJSON(file) {
  if (!file) throw new Error("Choose a JSON file first.");
  if (file.size > 10 * 1024 * 1024) throw new Error("Please choose a file smaller than 10 MB.");
  try { return JSON.parse(await file.text()); }
  catch { throw new Error("This file is not valid JSON. Check its format and try again."); }
}

function wireSetup() {
  function selectTab(name) {
    for (const tab of ["upload", "examples"]) {
      const selected = name === tab;
      document.getElementById(`${tab}-tab`).setAttribute("aria-selected", String(selected));
      document.getElementById(`${tab}-tab`).tabIndex = selected ? 0 : -1;
      document.getElementById(`${tab}-option`).hidden = !selected;
    }
    document.getElementById("setup-status").textContent = "";
  }
  for (const name of ["upload", "examples"]) {
    const button = document.getElementById(`${name}-tab`);
    button.addEventListener("click", () => selectTab(name));
    button.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? "upload" : event.key === "End" ? "examples" : name === "upload" ? "examples" : "upload";
      selectTab(next); document.getElementById(`${next}-tab`).focus();
    });
  }
  document.getElementById("upload-debate").addEventListener("click", uploadDebate);
  document.getElementById("new-debate").addEventListener("click", () => {
    document.getElementById("workspace").hidden = true;
    document.getElementById("welcome").hidden = false;
    document.getElementById("setup-status").textContent = "Export your current chat before starting another if you want to keep it.";
  });
  document.getElementById("back-chat").addEventListener("click", () => {
    if (queryPending || !saveAISettings()) return;
    document.getElementById("welcome").hidden = true;
    document.getElementById("workspace").hidden = false;
    if (network) network.redraw();
  });
  for (const id of ["import-welcome", "import-chat"]) document.getElementById(id).addEventListener("click", () => {
    if (!queryPending && saveAISettings()) document.getElementById("chat-file").click();
  });
  document.getElementById("chat-file").addEventListener("change", importChat);
  document.getElementById("export-chat").addEventListener("click", () => {
    if (queryPending || !debateBundle) return;
    downloadJSON({format: "argument-graph-chat", version: 1, exported_at: new Date().toISOString(),
      bundle: debateBundle, messages, graph_versions: graphHistory.export(), current_graph_label: currentGraphLabel, current_node_ids: currentSubgraph?.nodes.map(node => node.id) ?? null,
      scope: document.getElementById("query-scope").value,
      displayed: displayedGraph ? {node_ids: displayedGraph.graph.nodes.map(node => node.id), label: displayedGraph.label} : null,
      draft: document.getElementById("natural-language-query").value,
    }, "argument-graph-chat.json");
    document.getElementById("chat-status").textContent = "Chat exported, including its debate and evidence.";
  });
  document.getElementById("download-template").addEventListener("click", () => downloadJSON({
    debate_name: "Public transport", thesis_id: "arg1",
    texts: {arg1: "Cities should invest in public transport.", arg2: "Public transport reduces traffic congestion."},
    relations: [["arg2", "arg1", "Support"]],
  }, "argument-graph-example.json"));
}

async function uploadDebate() {
  if (queryPending || !saveAISettings()) return;
  const status = document.getElementById("setup-status");
  toggleLoading(true);
  try {
    status.textContent = "Checking your JSON…";
    const argument_graph = await readJSON(document.getElementById("graph-file").files[0]);
    status.textContent = "Extracting statements then building your graph. This may take a few minutes for a large debate…";
    const data = await apiJSON("/api/debates/upload", {argument_graph, ...aiSettings});
    activateChat(data);
    const covered = new Set(data.bundle.statements.map(statement => statement.derivedFrom));
    const skipped = Object.keys(data.bundle.argument_graph.texts).filter(id => !covered.has(id));
    appendMessage("assistant", `Extracted ${data.bundle.statements.length} statements from ${covered.size} arguments.` +
      (skipped.length ? ` No statements were extracted for: ${skipped.join(", ")}. These arguments remain in the graph.` : ""));
    status.textContent = "";
  } catch (error) { status.textContent = error.message; }
  finally { toggleLoading(false); }
}

function validateChat(chat) {
  if (!chat || chat.format !== "argument-graph-chat" || chat.version !== 1 || !chat.bundle ||
      !Array.isArray(chat.messages) || chat.messages.length > 10000 ||
      !["initial", "current"].includes(chat.scope) || typeof chat.draft !== "string" || chat.draft.length > 2000) {
    throw new Error("This is not a supported chat export (version 1).");
  }
  new GraphHistory().restore(chat.graph_versions || []);
  if (chat.current_graph_label !== undefined && (typeof chat.current_graph_label !== "string" || chat.current_graph_label.length > 200)) throw new Error("Invalid current graph label.");
  const graphInput = chat.bundle.argument_graph;
  if (!graphInput?.texts || !Array.isArray(chat.bundle.statements)) throw new Error("The saved debate is missing.");
  const idList = value => Array.isArray(value) && value.every(id => typeof id === "string");
  if (chat.current_node_ids !== null && !idList(chat.current_node_ids)) throw new Error("Invalid saved query scope.");
  if (chat.scope === "current" && chat.current_node_ids === null) throw new Error("The saved subgraph is missing.");
  if (chat.displayed !== null && (!chat.displayed || !idList(chat.displayed.node_ids) || typeof chat.displayed.label !== "string")) throw new Error("Invalid saved graph view.");
  for (const message of chat.messages) {
    if (!["user", "assistant"].includes(message.role) || typeof message.text !== "string" ||
        (message.data !== null && (typeof message.data !== "object" || Array.isArray(message.data)))) throw new Error("Invalid chat message.");
    if (message.data) {
      if (!idList(message.data.node_ids) || !Array.isArray(message.data.subgraph?.nodes) || !Array.isArray(message.data.subgraph?.edges)) throw new Error("Invalid saved evidence.");
      for (const node of message.data.subgraph.nodes) {
        if (!node || typeof node.id !== "string" || typeof node.label !== "string" || typeof node.title !== "string") throw new Error("Invalid saved graph node.");
      }
      for (const edge of message.data.subgraph.edges) {
        if (!edge || typeof edge.from !== "string" || typeof edge.to !== "string") throw new Error("Invalid saved graph edge.");
      }
      appendMessage(message.role, message.text, message.data, true);
    }
  }
}

async function importChat(event) {
  if (queryPending || !event.target.files[0]) return;
  if (!saveAISettings()) { event.target.value = ""; return; }
  toggleLoading(true);
  const status = document.getElementById(document.getElementById("welcome").hidden ? "chat-status" : "setup-status");
  try {
    status.textContent = "Checking and restoring your chat…";
    const chat = await readJSON(event.target.files[0]);
    validateChat(chat);
    const references = [...(chat.current_node_ids || []), ...(chat.displayed?.node_ids || []),
      ...(chat.graph_versions || []).flatMap(version => version.node_ids || [])];
    for (const message of chat.messages) if (message.data) references.push(...message.data.node_ids, ...message.data.subgraph.nodes.map(node => node.id), ...message.data.subgraph.edges.flatMap(edge => [edge.from, edge.to]));
    const data = await apiJSON("/api/debates/restore", {bundle: chat.bundle, node_ids: [...new Set(references)]});
    activateChat(data);
    messages = []; responseCount = 0;
    document.getElementById("chat-history").replaceChildren();
    for (const message of chat.messages) appendMessage(message.role, message.text, message.data);
    function snapshot(ids) {
      const selected = new Set(ids);
      return {nodes: fullGraph.nodes.filter(node => selected.has(node.id)),
        edges: fullGraph.edges.filter(edge => selected.has(edge.from) && selected.has(edge.to))};
    }
    currentSubgraph = chat.current_node_ids === null ? null : snapshot(chat.current_node_ids);
    currentGraphLabel = chat.current_graph_label || `Response ${responseCount}`;
    graphHistory.restore(chat.graph_versions || []);
    document.getElementById("query-scope").value = chat.scope;
    document.getElementById("natural-language-query").value = chat.draft;
    updateScope();
    showGraphSnapshot(chat.displayed ? snapshot(chat.displayed.node_ids) : fullGraph, chat.displayed?.label || "Initial graph");
    document.getElementById("chat-status").textContent = "Chat restored. Continue from your saved query scope.";
    if (status.id !== "chat-status") status.textContent = "Chat restored.";
  } catch (error) { status.textContent = "Could not import chat: " + error.message; }
  finally { event.target.value = ""; toggleLoading(false); }
}
