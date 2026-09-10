# ArgQA-App

Interactive, explainable question answering over argumentation graphs.

ArgQA-App is a web-based prototype that lets users ask natural-language questions over debates. It builds an **Augmented Argumentation Graph (AAG)** combining arguments, their support/attack relations, and extracted OpenIE statements. A deterministic interpreter compiles questions into bounded graph queries that combine content, provenance, and (on request) Dung-style argumentation semantics. Answers come with an interactive evidence subgraph showing the contributing arguments and statements.

**Features**
- Upload debates (JSON) or use bundled examples
- Ask questions across six families: semantics, topic/concept, triple pattern, triple connection, grounding, cross-layer
- Inspect evidence, sources, and graph connections
- Refine questions over previous results and resume exported conversations

**Stack:** LLaMA-3.1-8B-Instruct fine-tuned with LoRA for OpenIE extraction (hosted) + local backend for graph construction, argumentation semantics, and query execution. Runs in a standard browser; bundled debates with precomputed triples work offline.

**Status:** Prototype. Evaluation, broader language coverage, scalability testing, and interactive correction of extracted statements are planned.
