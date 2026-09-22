from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from .builder import build_graph_data
from .uploads import DebateBundle, UploadRequest, extract
from .loader import DebateLoader
from .natural_language import NaturalLanguageInterpreter
from .query_engine import QueryEngine
from .solver import SolverError, backend_info
from .llm_interpreter import InterpreterError
from .llm_providers import LLMOptions, PROVIDERS, create_client, openrouter_models, provider_metadata

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False, interpolate=False)

# Compatibility with the original local Groq configuration (never expose the key).
if not os.environ.get("GROQ_API_KEY") and os.environ.get("KEY", "").startswith("gsk_"):
    os.environ["GROQ_API_KEY"] = os.environ["KEY"]

DATA_DIR = os.environ.get("AAG_DATA_DIR", os.path.join(os.path.dirname(__file__), "..", "data"))

app = FastAPI(title="Augmented Argumentation Graph QA API", version="1.2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(InterpreterError)
@app.exception_handler(SolverError)
async def solver_error(request, error):
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):

    return JSONResponse(status_code=422, content={"detail": [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]}
        for item in error.errors()
    ]})


loader = DebateLoader(DATA_DIR)
_state = {"debate_id": None, "graph": None, "engine": None}


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=8_000)


class NaturalLanguageQuery(LLMOptions):


    question: str = Field(min_length=1, max_length=2_000)
    debate_id: Optional[str] = None
    context_node_ids: Optional[list[str]] = Field(default=None, max_length=100_000)
    previous_node_ids: Optional[list[str]] = Field(default=None, max_length=100_000)
    history: list[ConversationMessage] = Field(default_factory=list, max_length=12)
    action: Literal["query", "undo"] = "query"


class RPGQCrossLayerQuery(BaseModel):


    topic: str = Field(min_length=1, max_length=500)
    evidence: str = Field(min_length=1, max_length=500)
    semantics: str = Field(default="preferred", pattern="^(grounded|preferred|complete|stable|ideal|acceptable)$")
    mode: str = Field(default="credulous", pattern="^(credulous|skeptical)$")
    shared_entity_hops: int = Field(default=1, ge=0, le=3)
    evidence_slot: str = Field(default="subject", pattern="^(subject|predicate|object)$")


@app.on_event("startup")
def startup():

    debates = loader.discover()
    if debates:
        _load(debates[0].id)


def _load(debate_id: str):
    graph = loader.load(debate_id)
    _state["debate_id"] = debate_id
    _state["graph"] = graph
    _state["engine"] = QueryEngine(graph)


def get_engine() -> QueryEngine:
    if _state["engine"] is None:
        raise HTTPException(status_code=409, detail="No debate loaded yet. Call GET /api/debates then POST /api/debates/{id}/load.")
    return _state["engine"]


@app.get("/api/debates")
def list_debates():
    debates = loader.discover()
    return {
        "debates": [{"id": d.id, "display_name": d.display_name} for d in debates],
        "current": _state["debate_id"],
    }


@app.get("/api/providers")
def list_providers():
    return {"providers": provider_metadata()}


@app.get("/api/providers/openrouter/models")
def list_openrouter_models():
    return {"models": openrouter_models()}


@app.post("/api/debates/{debate_id}/load")
def load_debate(debate_id: str):
    try:
        _load(debate_id)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"status": "loaded", "debate_id": debate_id, "stats": _state["graph"].stats()}


@app.get("/api/stats")
def stats():
    return get_engine().graph.stats()


@app.get("/api/graph")
def full_graph():
    return get_engine().graph.full_vis_json()


@app.get("/api/semantics/{name}")
def semantics(name: str, mode: str = Query("credulous", pattern="^(credulous|skeptical)$")):
    engine = get_engine()
    res = engine.semantics_query(name, mode)
    if res.answer_text.startswith("Unknown"):
        raise HTTPException(status_code=400, detail=res.answer_text)
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/query/topic")
def topic(keyword: str, polarity: str = Query("any", pattern="^(support|attack|any)$"),
          expand: bool = True):
    engine = get_engine()
    res = engine.topic_query(keyword, polarity, expand_coreference=expand)
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/query/concept")
def concept(entity: str, hops: int = Query(1, ge=0, le=3)):
    engine = get_engine()
    res = engine.concept_query(entity, max_hops=hops)
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/query/predicate-type")
def predicate_type(type: str):
    engine = get_engine()
    res = engine.predicate_type_query(type)
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/predicate-types")
def predicate_types():
    from .predicates import ALL_CATEGORIES
    return {"types": ALL_CATEGORIES}


@app.get("/api/query/unsubstantiated")
def unsubstantiated():
    engine = get_engine()
    res = engine.unsubstantiated_claims()
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/query/ungrounded")
def ungrounded():
    engine = get_engine()
    res = engine.ungrounded_concepts()
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.get("/api/query/cross")
def cross(
    keyword: Optional[str] = None,
    polarity: str = Query("any", pattern="^(support|attack|any)$"),
    semantics_name: Optional[str] = Query(None, alias="semantics"),
    mode: str = Query("credulous", pattern="^(credulous|skeptical)$"),
):
    engine = get_engine()
    res = engine.cross_query(keyword=keyword, polarity=polarity, semantics=semantics_name, mode=mode)
    subgraph = engine.graph.to_vis_json(res.node_ids)
    return {**res.to_dict(), "subgraph": subgraph}


@app.post("/api/query/natural-language")
def natural_language_query(payload: NaturalLanguageQuery):

    engine = get_engine()
    full_engine = engine
    debate_id = _state["debate_id"]
    if not payload.question.strip():
        raise HTTPException(status_code=422, detail="Ask a question first.")
    if (payload.context_node_ids is not None or payload.previous_node_ids is not None) and payload.debate_id is None:
        raise HTTPException(status_code=422, detail="A subgraph context requires a debate_id.")
    if payload.debate_id is not None and payload.debate_id != _state["debate_id"]:
        raise HTTPException(status_code=409, detail="The active debate changed. Reload your debate before continuing.")
    if payload.context_node_ids is not None:
        try:
            engine = QueryEngine(engine.graph.induced_subgraph(payload.context_node_ids))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    previous_engine = None
    if payload.previous_node_ids is not None:
        try:
            previous_engine = QueryEngine(full_engine.graph.induced_subgraph(payload.previous_node_ids))
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    if payload.action == "undo":
        if previous_engine is None:
            raise HTTPException(status_code=409, detail="There is no previous graph to restore.")
        from .query_engine import QueryResult
        result = QueryResult(query="restore_previous_graph", answer_text="Restored the previous graph.",
                             node_ids=list(previous_engine.graph.g), details={"action": "undo"})
    else:
        result = NaturalLanguageInterpreter(
            engine, previous_engine, [message.model_dump() for message in payload.history],
            scope="initial" if payload.context_node_ids is None else "subgraph",
            client=create_client(payload.provider, payload.api_key, payload.model) if payload.provider else None,
        ).answer(payload.question)
    if debate_id != _state["debate_id"]:
        raise HTTPException(status_code=409, detail="The active debate changed. Reload before continuing.")
    return {
        **result.to_dict(), "subgraph": full_engine.graph.to_vis_json(result.node_ids),
        "context": {"debate_id": _state["debate_id"],
                    "scope": "initial" if payload.context_node_ids is None else "subgraph",
                    "input_node_count": len(engine.graph.g)},
    }


@app.post("/api/query/rpgq/cross-layer")
def rpgq_cross_layer_query(payload: RPGQCrossLayerQuery):

    engine = get_engine()
    try:
        result = engine.rpgq_cross_layer_query(
            topic=payload.topic,
            evidence=payload.evidence,
            semantics=payload.semantics,
            mode=payload.mode,
            max_shared_entity_hops=payload.shared_entity_hops,
            evidence_slot=payload.evidence_slot,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error))
    return {**result.to_dict(), "subgraph": engine.graph.to_vis_json(result.node_ids)}


@app.get("/api/node/{node_id}")
def node_detail(node_id: str):
    engine = get_engine()
    if node_id not in engine.graph.g.nodes:
        raise HTTPException(status_code=404, detail="node not found")
    data = engine.graph.node(node_id)
    neighborhood_ids = {node_id}
    for u, v, d in engine.graph.g.in_edges(node_id, data=True):
        neighborhood_ids.add(u)
    for u, v, d in engine.graph.g.out_edges(node_id, data=True):
        neighborhood_ids.add(v)
    return {"node": data, "subgraph": engine.graph.to_vis_json(list(neighborhood_ids))}


def _activate_bundle(bundle: DebateBundle):
    data = bundle.model_dump(mode="json")
    graph = build_graph_data(data["argument_graph"], {"statements": data["statements"]})
    debate_id = "upload-" + uuid4().hex
    _state.update(debate_id=debate_id, graph=graph, engine=QueryEngine(graph))
    return {"debate_id": debate_id, "bundle": data,
            "graph": graph.full_vis_json(), "stats": graph.stats()}


@app.get("/api/extraction/status")
def extraction_status():
    provider = os.environ.get("ARGQA_INTERPRETER", "groq")
    if provider not in PROVIDERS:
        provider = "groq"
    return {"available": bool(os.environ.get(provider.upper() + "_API_KEY"))}


@app.post("/api/debates/upload")
def upload_debate(payload: UploadRequest):
    try:
        client = create_client(payload.provider, payload.api_key, payload.model) if payload.provider else None
        bundle = extract(payload.argument_graph, client=client)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error))
    return _activate_bundle(bundle)


class RestoreRequest(BaseModel):
    bundle: DebateBundle
    node_ids: list[str] = Field(default_factory=list, max_length=100000)


@app.post("/api/debates/restore")
def restore_debate(payload: RestoreRequest):
    data = payload.bundle.model_dump(mode="json")
    graph = build_graph_data(data["argument_graph"], {"statements": data["statements"]})
    if set(payload.node_ids) - set(graph.g):
        raise HTTPException(status_code=422, detail="The saved chat references nodes outside its debate.")
    return _activate_bundle(payload.bundle)


@app.get("/api/debates/active/bundle")
def active_bundle(debate_id: str):
    graph = get_engine().graph
    if debate_id != _state["debate_id"]:
        raise HTTPException(status_code=409, detail="The active debate changed. Reload before exporting.")
    return {"argument_graph": {
        "debate_name": graph.debate_name or "Debate", "thesis_id": graph.thesis_id,
        "texts": {key: node["text"] for key, node in graph.g.nodes(data=True) if node.get("layer") == "argument"},
        "relations": [[u, v, data["type"]] for u, v, data in graph.g.edges(data=True) if data.get("type") in {"Support", "Attack"}],
    }, "statements": [{"id": key, "subject": node["subject"], "predicate": node["predicate"],
                        "object": node["object"], "derivedFrom": node["derived_from"]}
                       for key, node in graph.g.nodes(data=True) if node.get("layer") == "triple"]}


@app.get("/api/services")
def services():
    provider = os.environ.get("ARGQA_INTERPRETER", "groq")
    config = PROVIDERS.get(provider, {})
    return {"interpreter": {"provider": provider,
                            "configured": provider == "deterministic" or bool(
                                config and os.environ.get(provider.upper() + "_API_KEY")),
                            "model": os.environ.get(provider.upper() + "_QUERY_MODEL", config.get("default_model"))},
            "solver": backend_info()}


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True), name="frontend")
