# Architectural decisions

| # | Decision | Why | Trade-off / consequence |
|---|---|---|---|
| D1 | Modular monolith: FastAPI + React + PostgreSQL, four logical layers in one repo | Small team, simple deployment, easy local run | Scale by moving worker/training to separate hosts; no microservice overhead yet |
| D2 | SQLite local, PostgreSQL production | Zero-setup local development; robust concurrent production store | SQLite is not for multi-host; schema uses SQLAlchemy portable types |
| D3 | Original tiny decoder-only transformer with PyTorch primitives | Real trainable neural network within CPU limits; fully original | Limited capability; documented as not a general chatbot |
| D4 | Byte-level BPE trained inside the project | No pretrained tokenizer, handles any UTF-8 text, small vocabulary | More tokens per word than subword vocabularies; context window small |
| D5 | Hybrid assistant: deterministic tools + BM25 memory + clearly labeled neural continuation | Reliable arithmetic/retrieval with honest labeling; neural model need not fake skills | User sees “not a general assistant” for open-ended prompts |
| D6 | AES-256-GCM field encryption with key versioning | Authenticated encryption at rest, key rotation without schema change | Searchable fields limited to non-sensitive columns; admin cannot search private text (by design) |
| D7 | Argon2id, hashed opaque session tokens, CSRF header, HttpOnly cookie | Standard secure session model without JWT pitfalls | Browser-only API clients need CSRF token; documented |
| D8 | DB-backed persistent job queue and separate worker process | No extra Redis dependency; jobs and progress are visible in the DB; restart recovery | Claiming is simple polling; suitable for moderate load, not high-throughput streaming |
| D9 | Candidate training in separate version directories; approval-gated promotion; rollback | Safety and auditability for self-modification; production never changes silently | More admin steps; promotion requires explicit approval |
| D10 | Consent + sanitization + admin review before dataset inclusion; grouped splits | Privacy and leakage prevention; no automatic training on chats | Learning is slower and data volume smaller by design |
| D11 | Google OAuth via server-side authorization code flow | Does not trust frontend identity; links by verified email | Requires external credentials and HTTPS; unverified here |
| D12 | Exact dependency set (FastAPI, SQLAlchemy, PyTorch, Argon2, cryptography, React, Vite, lucide-react) | Maintainable, standard, no AI frameworks | No LangChain-style agent framework; cognitive loop is hand-written |
| D13 | Alembic manages the schema with a baseline revision (`0001_initial`); legacy DBs are stamped on upgrade | Versioned upgrade/downgrade path without breaking existing local databases | Only the baseline revision exists; future model changes need new revisions; PostgreSQL migration path is untested |
| D14 | Evidence-driven improvement proposals, no automatic code modification | Requirement: agent may not change production code/permissions/weights autonomously | Self-development is advisory + model-experiment sandbox only |
| D15 | No quotas in code; only capacity and safety controls | Meets unlimited-usage requirement honestly | Physical CPU/RAM and context limits still apply; documented in UI |
| D16 | English-first UI and docs | Scope and clarity for first release | Multilingual UI and Arabic training are roadmap items, not implemented |
| D17 | Optional Cloud AI brain with provider-native web search (OpenAI Responses, Anthropic Messages, OpenRouter plugin, OpenAI-compatible chat); local engine remains default and fallback | User asked for ChatGPT/Claude-class conversation and internet access; native search gives current answers with cited sources | Sends request text and retrieved context to a third party when enabled; requires an admin API key; live provider call is unverified here; compatible mode has no native web search |
