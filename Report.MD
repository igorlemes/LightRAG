# LightRAG Enterprise Re-architecture Report

## Executive Summary

This report analyzes LightRAG's current architecture and provides recommendations for building a more performant, enterprise-grade system with proper logging, traceability, and fine-grained access control.

**Key Findings:**
- Current codebase has 40+ configuration fields, 3500+ line monolithic orchestrator
- No structured logging, tracing, or metrics collection
- Basic tag-based ACL without relationship-based permissions
- No query caching or semantic caching
- Static prompts with no automatic optimization

**Recommended Technologies:**
| Technology | Category | Recommendation |
|------------|----------|----------------|
| DSPy | Prompt Optimization | **Strongly Recommended** |
| OpenFGA | Access Control | **Strongly Recommended** for multi-tenant |
| GPTCache | Semantic Caching | **Recommended** |
| OpenTelemetry + Prometheus | Observability | **Essential** |
| LangExtract | Extraction | **Optional** - hybrid approach |

---

## Part 0: Aura Already Implemented Features

This section documents features already implemented in Aura that make certain report recommendations redundant.

### 0.1 Already Implemented: OpenFGA Authorization

**Status:** ✅ Fully Implemented

Aura has a complete OpenFGA integration with:

```python
# backend/src/core/authorization.py
class AuthorizationService:
    @staticmethod
    async def check_file_access(user_id: str, file_id: str, permission: Permission) -> bool
    
    @staticmethod
    async def list_accessible_files(user_id: str, permission: Permission) -> List[str]
    
    @staticmethod
    async def get_user_acl_filter(user_id: str) -> List[str]
```

Features:
- Permission hierarchy: `OWNER > EDITOR > VIEWER`
- Permission inheritance via folder hierarchy
- External permission translator (Google Drive, SharePoint)
- ACL filter generation for database queries

### 0.2 Already Implemented: Hatchet Workflow Orchestration

**Status:** ✅ Fully Implemented

```python
# backend/src/workflows/worker.py
def create_worker() -> Hatchet:
    hatchet = Hatchet()
    hatchet.register_workflow(LLMGenerationWorkflow())
    hatchet.register_workflow(SyncPipelineWorkflow())
```

Features:
- LLM generation workflow
- Document sync pipeline
- PostgreSQL-backed durable execution

### 0.3 Already Implemented: Multi-Tenancy Architecture

**Status:** ✅ Fully Implemented

```python
# backend/src/engine/lightrag_factory.py
class TenantLightRAGFactory:
    async def get_lightrag_instance(self, tenant_id: str) -> LightRAG:
        # Physical isolation:
        # - Neo4j: Separate database per tenant
        # - Qdrant: Tenant-prefixed collections
        # - Redis: Tenant-prefixed keys
```

Features:
- Physical storage isolation (not just logical)
- Tenant context management
- Dynamic configuration per tenant

### 0.4 Already Implemented: LiteLLM Abstraction

**Status:** ✅ Fully Implemented

```python
async def litellm_completion_func(prompt: str, ...) -> str:
    provider = settings.LLM_PROVIDER.lower()
    if provider == "deepinfra":
        model = f"hosted_vllm/{settings.DEEPINFRA_LLM_MODEL}"
    elif provider == "gemini":
        model = f"gemini/{os.getenv('GEMINI_MODEL')}"
    elif provider == "deepseek":
        model = f"deepseek/{os.getenv('DEEPSEEK_MODEL')}"
    elif provider == "openai":
        model = f"openai/{os.getenv('OPENAI_MODEL')}"
```

Features:
- Unified interface for multiple LLM providers
- Easy provider switching via environment
- Semaphore-based concurrency control

### 0.5 Already Implemented: Reranking Pipeline

**Status:** ✅ Fully Implemented

```python
def _create_rerank_func(self) -> Optional[Callable]:
    if provider == "local":
        return get_local_rerank_func(
            model_name=settings.RERANK_MODEL,
            use_cross_encoder=settings.RERANK_USE_CROSS_ENCODER,
        )
    elif provider == "deepinfra":
        return partial(parallel_deepinfra_rerank, ...)
```

Features:
- Local reranking (BGE, cross-encoder) - no API calls
- API-based reranking (DeepInfra, Cohere, Jina)
- Parallel batch processing
- Configurable candidate limits

### 0.6 Already Implemented: Hybrid Embedding Strategy

**Status:** ✅ Fully Implemented

```python
if settings.EMBEDDING_HYBRID_MODE:
    hybrid_func = create_hybrid_embedding_func(
        local_model=settings.EMBEDDING_LOCAL_MODEL,  # Fast local for queries
        api_model=settings.EMBEDDING_API_MODEL,      # Parallel API for documents
    )
```

Features:
- Local embeddings for queries (~136ms latency)
- API embeddings for batch document processing
- Configurable device (CPU/GPU)

### 0.7 Already Implemented: Document Sync Pipeline

**Status:** ✅ Fully Implemented

Files: `backend/src/services/sync/`

Features:
- Differential ingestion via Merkle tree change detection
- Traffic controller (fast/heavy lane separation)
- Google Drive connector
- SharePoint connector
- PostgreSQL sync state tracking

### 0.8 Already Implemented: PostgreSQL Chat Persistence

**Status:** ✅ Fully Implemented

Files: `backend/src/db/pg_chat_repository.py`, `backend/src/services/chat/`

Features:
- Chat history storage
- Stream buffer management
- Message entity tracking

### 0.9 Report Recommendations Status Summary

| Recommendation | Aura Status | Action |
|----------------|-------------|--------|
| OpenFGA Access Control | ✅ Implemented | Skip |
| Hatchet Workflow Engine | ✅ Implemented | Skip |
| Multi-Tenancy | ✅ Implemented | Skip |
| LiteLLM Abstraction | ✅ Implemented | Skip |
| Local Reranking | ✅ Implemented | Skip |
| Hybrid Embedding | ✅ Implemented | Skip |
| Document Sync Pipeline | ✅ Implemented | Skip |
| Chat Persistence | ✅ Implemented | Skip |
| OpenTelemetry | ❌ Not Implemented | Implement |
| Semantic Caching | ❌ Not Implemented | Implement |
| DSPy Prompt Optimization | ❌ Not Implemented | Implement |
| OIDC/SSO | ⚠️ Partial (Zitadel) | Discussion needed |

---

## Part 1: Current Architecture Analysis

### 1.1 Core Architecture Gaps

#### Monolithic Orchestrator (`lightrag/lightrag.py`)
- **3,500+ lines** in single class
- **40+ configuration fields** - configuration explosion
- **Tight coupling** - storage implementations instantiated directly
- **No dependency injection** - hard to test and extend

**File References:**
- Main class: `lightrag/lightrag.py:128-444`
- Initialization: `lightrag/lightrag.py:445-713`
- Query processing: `lightrag/lightrag.py:2565-2965`

#### Query Pipeline Anti-patterns (`lightrag/operations/query.py`)
```
Stage 1: _perform_kg_search()    -> Raw entity/relation retrieval
Stage 2: _apply_token_truncation() -> Token-based filtering  
Stage 3: _merge_all_chunks()       -> Chunk aggregation
Stage 4: _build_context_str()      -> LLM context building
```

**Issues:**
1. **No query caching** - Repeated queries re-execute full pipeline
2. **Synchronous VDB calls** - Vector lookups are sequential, not parallel
3. **Memory pressure** - No streaming for large result sets

### 1.2 Observability Gaps

#### Current Logging (`lightrag/utils.py:76-87`)
```python
logger = logging.getLogger("lightrag")
logger.propagate = False
logger.setLevel(logging.INFO)
```

**Missing:**
| Feature | Current State | Enterprise Need |
|---------|---------------|-----------------|
| Structured logging | Plain text | JSON with fields |
| Correlation IDs | None | Request tracing |
| Log sampling | None | Cost control |
| Context propagation | None | Async boundaries |

#### Tracing: **Minimal/None**
- Only Langfuse integration for OpenAI calls
- No OpenTelemetry instrumentation
- No span hierarchy for pipeline stages
- No timing metrics

#### Metrics: **Limited**
- Basic `statistic_data` counters only
- No Prometheus/OpenMetrics export
- No latency histograms
- No business metrics

### 1.3 Access Control Gaps

#### Current Implementation (`lightrag/api/auth.py`)
- JWT-based authentication only
- No OAuth2, OIDC, or SSO integration
- No RBAC - only `user` and `guest` roles
- No token revocation

#### ACL System (`lightrag/kg/neo4j_impl.py:630`)
```python
"ANY(tag IN n.access_control_tags WHERE tag IN $acl_filter)"
```

**Issues:**
1. Flat tag matching - no relationship traversal
2. O(n) tag matching per query
3. No permission inheritance
4. No blocklist/deny support
5. No audit trail

---

## Part 2: Technology Recommendations

### 2.1 DSPy - Prompt Optimization

**Verdict: STRONGLY RECOMMENDED**

DSPy transforms prompt engineering from string manipulation to programmatic signatures that can be automatically optimized.

#### Problems Solved

| LightRAG Issue | DSPy Solution |
|----------------|---------------|
| Static prompts in `prompt.py` (517 lines) | Declarative signatures |
| Manual few-shot example curation | `BootstrapFewShot` auto-generates |
| Model-specific tuning required | Automatic adaptation per model |
| No evaluation feedback loop | Built-in metrics and optimization |

#### Architecture Comparison

**Current (LightRAG):**
```python
PROMPTS["entity_extraction_system_prompt"] = """---Role---
You are a Knowledge Graph Specialist...
---Instructions---
1. Entity Extraction & Output:...
"""
```

**With DSPy:**
```python
class EntityExtraction(dspy.Signature):
    """Extract entities and relationships from text."""
    text: str = dspy.InputField()
    entities: list[dict] = dspy.OutputField()
    relationships: list[dict] = dspy.OutputField()

extractor = dspy.ChainOfThought(EntityExtraction)
optimizer = dspy.MIPROv2(metric=extraction_quality_metric)
optimized = optimizer.compile(extractor, trainset=labeled_examples)
```

#### Implementation Roadmap

| Phase | Tasks | Effort |
|-------|-------|--------|
| 1 | Define signatures for extraction, query | 1 week |
| 2 | Wrap LLM operations in DSPy modules | 2 weeks |
| 3 | Add optimization pipeline | 2 weeks |
| 4 | Evaluation metrics and datasets | 2 weeks |

**Files to Modify:**
- `lightrag/operations/extraction.py` - Replace with DSPy modules
- `lightrag/operations/query.py` - Wrap in DSPy
- `lightrag/prompt.py` - Convert to signatures or deprecate
- New: `lightrag/dspy_signatures.py`, `lightrag/dspy_metrics.py`

**ROI:** 10-30% quality improvement on extraction/query accuracy

---

### 2.2 OpenFGA - Fine-Grained Access Control

**Verdict: STRONGLY RECOMMENDED for multi-tenant deployments**

OpenFGA (CNCF graduated, Google Zanzibar-inspired) provides relationship-based authorization that solves LightRAG's flat tag-based ACL limitations.

#### Authorization Model for LightRAG

```
model
  schema 1.1

type user

type organization
  relations
    define member: [user]
    define admin: [user] or member from admin_role

type workspace  
  relations
    define parent: [organization]
    define member: [user, organization#member]
    define admin: [user] or admin from parent
    define viewer: [user, workspace#member]

type document
  relations
    define parent: [workspace, folder]
    define owner: [user]
    define editor: [user] or editor from parent
    define viewer: [user] or viewer from parent or editor
    define can_query: viewer
    define can_delete: owner or admin from parent

type chunk
  relations
    define parent: [document]
    define can_access: can_access from parent
```

#### Integration Flow

```
┌─────────────────────────────────────────────────────────────────┐
│                      LightRAG + OpenFGA Flow                    │
├─────────────────────────────────────────────────────────────────┤
│  1. Document Insert:                                            │
│     lightrag.insert(doc, workspace="acme")                      │
│              ↓                                                  │
│     OpenFGA: Write tuple (user, owner, document:id)             │
│                                                                 │
│  2. Query Request:                                              │
│     lightrag.query("...", user="alice")                         │
│              ↓                                                  │
│     OpenFGA: ListObjects(user:alice, can_query, document)       │
│              ↓                                                  │
│     Returns: ["document:doc-1", "document:doc-3", ...]         │
│              ↓                                                  │
│     Vector/Graph search filtered to authorized documents        │
└─────────────────────────────────────────────────────────────────┘
```

#### Gap Analysis

| Gap | LightRAG Current | OpenFGA Solution |
|-----|------------------|------------------|
| Relationship-based permissions | Flat tag matching | Hierarchical traversal |
| Permission inheritance | None | Parent-child cascade |
| Dynamic permissions | Re-tag all documents | Single tuple change |
| Audit trail | None | Built-in tuple history |
| Role explosion | Tags multiply | Computed relations |
| Blocklist/deny | Not supported | Native modeling |

#### Implementation Roadmap

| Phase | Tasks | Duration |
|-------|-------|----------|
| 1 | Deploy OpenFGA, design auth model | 1-2 weeks |
| 2 | Tuple sync layer (doc insert/delete) | 2-3 weeks |
| 3 | Query integration (ListObjects) | 1-2 weeks |
| 4 | Migration tooling | 1 week |

**New Files:**
- `lightrag/auth/openfga_client.py`
- `lightrag/auth/authorization_middleware.py`

---

### 2.3 LangExtract - Structured Extraction

**Verdict: OPTIONAL - Hybrid Approach Recommended**

LangExtract (Google) provides structured extraction with source grounding. Useful for regulated domains but not essential for core functionality.

#### Comparison

| Dimension | LightRAG | LangExtract |
|-----------|----------|-------------|
| Purpose | Knowledge graph construction | General extraction |
| Schema | Fixed (entity/relationship) | User-defined via examples |
| Source Traceability | Chunk-level | Character-level spans |
| Visualization | None | Interactive HTML |
| Batch Processing | No | Vertex AI Batch API |

#### When to Use LangExtract

- Healthcare/clinical document processing
- Legal contract analysis
- Regulatory compliance extraction
- Scenarios requiring visual QA of extractions

#### When to Keep LightRAG Native

- High-throughput knowledge graph building
- Minimal dependency requirements
- Custom entity types already defined

**Recommendation:** Add as optional extractor backend, not replacement.

---

### 2.4 Observability Stack

**Verdict: ESSENTIAL**

#### Recommended Stack

| Component | Library | Purpose |
|-----------|---------|---------|
| Tracing | OpenTelemetry | Distributed tracing |
| Metrics | Prometheus | Time-series metrics |
| Logging | structlog | Structured JSON logs |
| Visualization | Grafana | Dashboards |
| Storage | Tempo/Loki | Trace/log backend |

#### Implementation Pattern

```python
# Tracing setup
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

provider = TracerProvider()
provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
trace.set_tracer_provider(provider)
FastAPIInstrumentor.instrument_app(app)

# Structured logging with correlation
import structlog
from structlog.contextvars import bind_contextvars

@app.middleware("http")
async def add_correlation_id(request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID", str(uuid4()))
    bind_contextvars(correlation_id=correlation_id)
    return await call_next(request)

# Key RAG metrics
from prometheus_client import Histogram, Counter

QUERY_LATENCY = Histogram('lightrag_query_duration_seconds', 'Query latency',
    ['mode', 'status'], buckets=[0.1, 0.5, 1, 2, 5, 10, 30, 60])
TOKENS_USED = Counter('lightrag_tokens_total', 'Tokens', ['type', 'provider'])
CACHE_HITS = Counter('lightrag_cache_hits_total', 'Cache hits', ['cache_type'])
```

#### Key Metrics to Track

| Metric | Type | Purpose |
|--------|------|---------|
| `query_duration_seconds` | Histogram | Query latency distribution |
| `llm_duration_seconds` | Histogram | LLM API latency |
| `tokens_total` | Counter | Token usage by type/provider |
| `cache_hits_total` | Counter | Cache effectiveness |
| `documents_indexed` | Gauge | Index size |
| `errors_total` | Counter | Error rate by component |

---

### 2.5 Semantic Caching - GPTCache

**Verdict: RECOMMENDED**

#### Architecture

```
┌─────────────────────┐
│  Application Layer  │
├─────────────────────┤
│  Semantic Cache     │ ← GPTCache
├─────────────────────┤
│  Vector Database    │ ← Milvus / Qdrant / PGVector
├─────────────────────┤
│  Cache Storage      │ ← Redis / PostgreSQL
└─────────────────────┘
```

#### Implementation

```python
from gptcache import cache
from gptcache.embedding import Onnx
from gptcache.manager import CacheBase, VectorBase, get_data_manager

onnx = Onnx()  # Local embeddings - no API calls
data_manager = get_data_manager(
    CacheBase("postgresql"),
    VectorBase("milvus", dimension=onnx.dimension)
)
cache.init(
    embedding_func=onnx.to_embeddings,
    data_manager=data_manager,
    similarity_evaluation=SearchDistanceEvaluation(),
)
```

#### Multi-Level Cache Strategy

```
Level 1: Exact query match (Redis)        -> ~1ms
Level 2: Semantic similarity (GPTCache)   -> ~10ms
Level 3: Full RAG pipeline                -> ~500ms+
```

**Target:** >60% cache hit ratio for cost savings

---

## Part 3: Multi-Tenancy Architecture

**Verdict: CRITICAL for Enterprise Deployments**

Multi-tenancy is essential for enterprise RAG systems but was not addressed in the original LightRAG architecture. Aura implements physical isolation, the most secure approach.

### 3.1 Isolation Strategies Comparison

| Strategy | Security | Cost | Complexity | Use Case |
|----------|----------|------|------------|----------|
| **Physical Isolation** | Highest | Higher | Medium | Regulated industries, strict compliance |
| **Logical Isolation** | Medium | Lowest | Low | Trusted environments, internal tools |
| **Hybrid** | High | Medium | High | Most enterprise scenarios |

### 3.2 Physical Isolation Architecture (Aura Approach)

```
┌─────────────────────────────────────────────────────────────────┐
│                      TENANT REQUEST                               │
│                         │                                         │
│                         ▼                                         │
│              ┌─────────────────────┐                              │
│              │  Tenant Context     │                              │
│              │  (Middleware)       │                              │
│              └─────────────────────┘                              │
│                         │                                         │
│                         ▼                                         │
│              ┌─────────────────────┐                              │
│              │  TenantLightRAG      │                              │
│              │  Factory             │                              │
│              │  (Cached Instance)   │                              │
│              └─────────────────────┘                              │
│                         │                                         │
│     ┌───────────────────┼───────────────────┐                    │
│     ▼                   ▼                   ▼                    │
│ ┌─────────┐       ┌─────────┐       ┌─────────┐                  │
│ │ Neo4j   │       │ Qdrant  │       │ Redis   │                  │
│ │ tenant_ │       │ tenant_ │       │ tenant_ │                  │
│ │ 123_db  │       │ 123_col │       │ 123:*   │                  │
│ └─────────┘       └─────────┘       └─────────┘                  │
└─────────────────────────────────────────────────────────────────┘
```

### 3.3 Implementation Pattern

```python
class TenantLightRAGFactory:
    def __init__(self):
        self._instances: Dict[str, LightRAG] = {}
        self._lock = asyncio.Lock()
    
    async def get_lightrag_instance(self, tenant_id: str) -> LightRAG:
        cache_key = f"{tenant_id}_{id(asyncio.get_running_loop())}"
        
        if cache_key in self._instances:
            return self._instances[cache_key]
        
        async with self._lock:
            config = tenant_isolation.get_tenant_config(tenant_id)
            
            addon_params = {
                "neo4j_database": config["neo4j_database"],
                "neo4j_driver": await get_shared_neo4j_driver(),
                "qdrant_collection_prefix": tenant_id,
                "redis_workspace_prefix": tenant_id,
            }
            
            instance = LightRAG(
                working_dir=config["workdir"],
                workspace=tenant_id,
                addon_params=addon_params,
            )
            
            await instance.initialize_storages()
            self._instances[cache_key] = instance
            return instance
```

### 3.4 Neo4j Tenant Isolation

```python
# Enterprise: Separate database per tenant
CREATE DATABASE tenant_123 IF NOT EXISTS

# Community: Label-based isolation
CALL db.createLabel($tenant_label)
```

### 3.5 Qdrant Tenant Isolation

```python
def create_tenant_collection(tenant_id: str, vector_size: int):
    collection_name = f"{tenant_id}_lightrag_vdb_chunks"
    client.create_collection(
        collection_name=collection_name,
        vectors_config=VectorParams(
            size=vector_size,
            distance=Distance.COSINE,
        ),
    )
```

### 3.6 Redis Tenant Isolation

```python
# Key namespacing pattern
TENANT_KEY_PREFIX = "{tenant_id}:"
# Results in keys like: "tenant_123:doc_status:abc123"
```

### 3.7 Tenant Context Middleware

```python
@app.middleware("http")
async def tenant_context_middleware(request: Request, call_next):
    tenant_id = extract_tenant_from_token(request)
    
    # Set context for the request
    tenant_context = TenantContext(
        tenant_id=tenant_id,
        neo4j_database=f"tenant_{tenant_id}",
        qdrant_collection=f"tenant_{tenant_id}_vdb",
        redis_prefix=f"tenant_{tenant_id}:",
    )
    
    set_tenant_context(tenant_context)
    
    try:
        response = await call_next(request)
    finally:
        clear_tenant_context()
    
    return response
```

### 3.8 Benefits of Physical Isolation

| Benefit | Description |
|---------|-------------|
| **Data Security** | Complete separation - tenant A cannot access tenant B's data |
| **Compliance** | Meets GDPR, HIPAA, SOC2 requirements for data segregation |
| **Performance** | No noisy neighbor queries impacting other tenants |
| **Backup/Restore** | Per-tenant backup and restore |
| **Deletion** | Full tenant deletion without complex cleanup |
| **Migration** | Easy to migrate single tenant to dedicated infrastructure |

---

## Part 4: Superior Solutions to Current Problems

### 4.1 Configuration Management

**Current Problem:** 40+ fields in single dataclass

**Solution:** Hierarchical configuration with Pydantic

```python
# Instead of flat config
@dataclass
class LightRAG:
    llm_model: str
    llm_model_max_token_size: int
    embedding_model: str
    embedding_dim: int
    # ... 36 more fields

# Use hierarchical config
class LLMConfig(BaseModel):
    model: str = "gpt-4"
    max_tokens: int = 4096
    temperature: float = 0.0

class StorageConfig(BaseModel):
    graph: GraphStorageConfig
    vector: VectorStorageConfig
    kv: KVStorageConfig

class LightRAGConfig(BaseModel):
    llm: LLMConfig
    storage: StorageConfig
    cache: CacheConfig
    observability: ObservabilityConfig
```

### 4.2 Dependency Injection

**Current Problem:** Direct instantiation in `__post_init__`

**Solution:** Use dependency-injector or factory pattern

```python
from dependency_injector import containers, providers

class Container(containers.DeclarativeContainer):
    config = providers.Configuration()
    
    graph_storage = providers.Factory(
        Neo4JStorage,
        uri=config.graph.uri,
        user=config.graph.user,
    )
    
    vector_storage = providers.Factory(
        QdrantStorage,
        url=config.vector.url,
    )
    
    lightrag = providers.Factory(
        LightRAG,
        graph_storage=graph_storage,
        vector_storage=vector_storage,
    )
```

### 4.3 Async Task Queue

**Current Problem:** In-process semaphore-based parallelism

**Solution:** External task queue (Celery/Dramatiq/ARQ)

```python
# For large document processing
from celery import Celery

app = Celery('lightrag', broker='redis://localhost:6379')

@app.task(bind=True, max_retries=3)
def process_document(self, doc_id: str):
    try:
        # Long-running extraction
        result = extract_and_index(doc_id)
    except Exception as exc:
        raise self.retry(exc=exc, countdown=60)
```

### 4.4 Secret Management

**Current Problem:** Environment variables and config files

**Solution:** HashiCorp Vault or cloud secret managers

```python
# Instead of
API_KEY = os.environ.get("OPENAI_API_KEY")

# Use
import hvac
client = hvac.Client(url='https://vault.example.com')
secret = client.secrets.kv.v2.read_secret_version(path='lightrag/openai')
api_key = secret['data']['data']['api_key']
```

### 4.5 API Versioning

**Current Problem:** Single version endpoint

**Solution:** Router-based versioning

```python
from fastapi import APIRouter

api_v1 = APIRouter(prefix="/v1")
api_v2 = APIRouter(prefix="/v2")

@api_v1.post("/query")
async def query_v1(request: QueryRequest):
    # Legacy implementation
    pass

@api_v2.post("/query")
async def query_v2(request: QueryRequest):
    # New implementation with features
    pass

app.include_router(api_v1)
app.include_router(api_v2)
```

### 4.6 Rate Limiting

**Current Problem:** None

**Solution:** Token bucket per user/workspace

```python
from fastapi_limiter import FastAPILimiter
from fastapi_limiter.depends import RateLimiter

@app.post("/query", dependencies=[Depends(RateLimiter(times=100, seconds=60))])
async def query(request: QueryRequest):
    pass

# Per-user rate limiting
@app.post("/query")
async def query(request: QueryRequest, user: User = Depends(get_current_user)):
    await check_rate_limit(user.id, limit=100, window=60)
```

---

## Part 5: LLM Abstraction Layer

**Verdict: STRONGLY RECOMMENDED**

Direct LLM provider SDKs create vendor lock-in and complicate provider switching. LiteLLM provides unified interface across all major providers.

### 5.1 Problems with Provider-Specific Code

```
❌ Current Approach:
├── openai_client.py      # OpenAI specific
├── anthropic_client.py   # Anthropic specific
├── gemini_client.py      # Google specific
├── deepinfra_client.py   # DeepInfra specific
└── Each with different:
    ├── Authentication
    ├── Error handling
    ├── Rate limiting
    └── Response parsing
```

### 5.2 LiteLLM Unified Interface

```python
# Aura Implementation Pattern
async def litellm_completion_func(
    prompt: str,
    system_prompt: Optional[str] = None,
    response_schema: Optional[Type[BaseModel]] = None,
    **kwargs: Any,
) -> str:
    provider = settings.LLM_PROVIDER.lower()
    
    if provider == "deepinfra":
        model = f"hosted_vllm/{settings.DEEPINFRA_LLM_MODEL}"
        litellm.api_key = os.getenv("DEEPINFRA_API_KEY")
        litellm.api_base = settings.DEEPINFRA_LLM_BASE_URL
    elif provider == "gemini":
        model = f"gemini/{os.getenv('GEMINI_MODEL')}"
        litellm.api_key = os.getenv("GEMINI_API_KEY")
    elif provider == "deepseek":
        model = f"deepseek/{os.getenv('DEEPSEEK_MODEL')}"
        litellm.api_key = os.getenv("DEEPSEEK_API_KEY")
    elif provider == "openai":
        model = f"openai/{os.getenv('OPENAI_MODEL')}"
    
    response = await litellm.acompletion(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return response.choices[0].message.content
```

### 5.3 Supported Providers

| Provider | Model Prefix | Features |
|----------|--------------|----------|
| OpenAI | `openai/` | Full API support |
| Anthropic | `claude/` | Full API support |
| Google | `gemini/` | Full API support |
| DeepInfra | `hosted_vllm/` | Open-source models |
| DeepSeek | `deepseek/` | Reasoning models |
| Azure OpenAI | `azure/` | Enterprise deployments |
| Ollama | `ollama/` | Local inference |
| vLLM | `hosted_vllm/` | High-throughput serving |

### 5.4 Concurrency Control

```python
# Semaphore-based rate limiting per provider
_llm_semaphore = asyncio.Semaphore(max_concurrent)

async with _llm_semaphore:
    response = await litellm.acompletion(...)
```

### 5.5 JSON Structured Output

```python
# Schema-enforced output
if response_schema is not None:
    request_kwargs["response_format"] = {"type": "json_object"}
    response = await litellm.acompletion(**request_kwargs)
    # Parse and validate against schema
```

---

## Part 6: Reranking Pipeline

**Verdict: STRONGLY RECOMMENDED for Retrieval Quality**

Reranking significantly improves retrieval quality by re-scoring initial results with a more sophisticated model.

### 6.1 Why Reranking Matters

```
Initial Retrieval (Vector Search):
├── Fast (~50ms for 100k+ documents)
├── Approximate similarity
└── Quality: ~60-70% relevant

After Reranking:
├── Slower (~200ms for top-60 candidates)
├── Cross-encoder scoring (exact matching)
└── Quality: ~85-95% relevant
```

### 6.2 Local vs API Reranking

| Approach | Latency | Cost | Privacy | Quality |
|-----------|---------|------|---------|---------|
| **Local Cross-Encoder** | ~100ms | Free | Full | High |
| **API (Cohere/Jina)** | ~200ms | $/request | Data sent | Highest |
| **Hybrid** (Aura) | Adaptive | Mixed | Configurable | Optimal |

### 6.3 Aura Implementation Pattern

```python
class TenantLightRAGFactory:
    def _create_rerank_func(self) -> Optional[Callable]:
        if not settings.RERANK_ENABLED:
            return None
        
        provider = settings.RERANK_PROVIDER.lower()
        
        # LOCAL: No API calls, runs on CPU/GPU
        if provider == "local":
            from src.engine.local_rerank import get_local_rerank_func
            return get_local_rerank_func(
                model_name=settings.RERANK_MODEL,  # BAAI/bge-reranker-v2-m3
                use_cross_encoder=settings.RERANK_USE_CROSS_ENCODER,
            )
        
        # API: Higher quality, pay per request
        elif provider == "deepinfra":
            return partial(
                parallel_deepinfra_rerank,
                model=settings.RERANK_MODEL,
                api_key=settings.DEEPINFRA_API_KEY,
                batch_size=settings.RERANK_BATCH_SIZE,
                max_concurrent=settings.RERANK_MAX_CONCURRENT,
            )
        
        elif provider == "cohere":
            return partial(cohere_rerank, ...)
        
        elif provider == "jina":
            return partial(jina_rerank, ...)
```

### 6.4 Recommended Models

| Model | Type | Size | Quality | Speed |
|-------|------|------|---------|-------|
| **BAAI/bge-reranker-v2-m3** | Local Cross-Encoder | 560M | Excellent | Fast |
| **BAAI/bge-reranker-large** | Local Cross-Encoder | 330M | Good | Faster |
| **Cohere rerank-v3.5** | API | - | Best | Medium |
| **Jina reranker-v2-base** | Local/API | 140M | Good | Fastest |

### 6.5 Reranking Configuration

```python
# Recommended settings
RERANK_ENABLED: bool = True
RERANK_PROVIDER: str = "local"  # Start free, scale to API
RERANK_MODEL: str = "BAAI/bge-reranker-v2-m3"
RERANK_TOP_K: int = 30          # Keep top-30 after reranking
MIN_RERANK_SCORE: float = 0.0   # Minimum score threshold
RERANK_MAX_CANDIDATES: int = 60 # Candidates to rerank
RERANK_BATCH_SIZE: int = 50     # Parallel API batches
```

---

## Part 7: Hybrid Embedding Strategy

**Verdict: RECOMMENDED for Cost-Performance Balance**

Hybrid embedding combines local models for query latency with API models for batch document processing.

### 7.1 The Latency-Cost Tradeoff

```
Query Path (User-facing):
├── Must be fast (<200ms total)
├── Single embedding per query
├── Local model: ~136ms on CPU
└── API model: ~500ms + network latency

Document Path (Background):
├── Can be slower (batch processing)
├── Thousands of chunks per document
├── Local model: CPU bottleneck
└── API model: Parallel batch (128+ concurrent)
```

### 7.2 Hybrid Implementation

```python
# Aura hybrid_embedding.py
def create_hybrid_embedding_func(
    local_model: str,      # e.g., "google/embeddinggemma-300m"
    api_model: str,        # e.g., "google/embeddinggemma-300m"
    device: str = "cpu",
    max_concurrent: int = 128,
):
    local_embedder = HuggingFaceEmbedding(model_name=local_model, device=device)
    api_embedder = LiteLLMEmbedding(model_name=api_model)
    
    async def hybrid_embed(texts: List[str], mode: str = "query") -> List[List[float]]:
        if mode == "query":
            # Use local for queries (fast, no API)
            return await local_embedder(texts)
        else:
            # Use API for documents (parallel batch)
            return await api_embedder(texts, batch_size=max_concurrent)
    
    hybrid_embed.embedding_dim = local_embedder.get_embedding_dim()
    return hybrid_embed
```

### 7.3 Cost Analysis

| Scenario | Local Only | API Only | Hybrid |
|----------|------------|----------|--------|
| 1000 queries/day | Free | ~$0.10/day | Free |
| 10000 docs/day | ~2 hours (CPU) | ~$0.50/day | ~$0.50/day |
| Latency (P99) | ~200ms | ~800ms | ~200ms |
| **Total** | Slow + Free | Fast + Cost | Fast + Low Cost |

### 7.4 Configuration

```python
# settings.py
EMBEDDING_HYBRID_MODE: bool = True
EMBEDDING_LOCAL_MODEL: str = "google/embeddinggemma-300m"
EMBEDDING_API_MODEL: str = "google/embeddinggemma-300m"
EMBEDDING_DEVICE: str = "cpu"  # or "cuda" for GPU
FORCE_CPU: bool = True
```

---

## Part 8: OIDC/SSO Integration - Recommendation

### 8.1 Current State

- **Aura**: Uses **Zitadel** for authentication (OIDC/OAuth2)
- **LightRAG**: Only supports basic JWT-based auth without full OIDC flows

### 8.2 Platform Comparison (State of the Art 2026)

| Platform | License | Stars | Multi-Tenancy | OIDC | SAML | SCIM | MFA/Passkeys | Self-Host | Cloud |
|----------|---------|-------|---------------|------|------|------|--------------|-----------|-------|
| **Zitadel** | AGPL-3.0 | 13.1k | ✅ Native | ✅ Certified | ✅ | ✅ | ✅ | ✅ | ✅ |
| **Keycloak** | Apache-2.0 | 33k | ⚠️ Realms | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ |
| **Auth0** | Commercial | - | ⚠️ Limited | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| **Okta** | Commercial | - | ⚠️ Limited | ✅ | ✅ | ✅ | ✅ | ❌ | ✅ |
| **Supabase Auth** | Apache-2.0 | 70k+ | ✅ Row-level | ✅ | ❌ | ❌ | ✅ | ✅ | ✅ |
| **Clerk** | Commercial | - | ✅ | ✅ | ❌ | ❌ | ✅ | ❌ | ✅ |

### 8.3 Detailed Analysis

#### Zitadel (Aura's Choice)

**Strengths:**
- **Infrastructure-level multi-tenancy**: Instances > Organizations > Projects hierarchy
- **OpenID Connect Certified**: Full OIDC compliance
- **Event-sourced audit trail**: Every mutation logged immutably
- **API-first design**: gRPC + REST + connectRPC
- **Modern stack**: Go backend, TypeScript console
- **Zero-downtime updates**: Horizontal scalability without external session stores
- **Passkeys/FIDO2**: Native WebAuthn support
- **SaaS + self-host parity**: Same codebase
- **SCIM 2.0 Server**: User provisioning automation

**Weaknesses:**
- AGPL-3.0 license (commercial use requires consideration)
- Smaller community than Keycloak
- Newer project (founded 2019)

**Best for:** B2B SaaS, multi-tenant platforms, teams wanting modern API-first IAM

```python
# Zitadel integration pattern
ZITADEL_DOMAIN = "https://auth.yourcompany.com"
ZITADEL_PROJECT_ID = "your-project-id"

# Multi-tenant organization mapping
tenant_org_map = {
    "tenant-123": "org-456",  # Maps internal tenant to Zitadel org
}

# Token validation
async def validate_zitadel_token(token: str) -> dict:
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{ZITADEL_DOMAIN}/oauth/v2/userinfo",
            headers={"Authorization": f"Bearer {token}"}
        )
        return response.json()
```

#### Keycloak

**Strengths:**
- ** battle-tested**: 20+ years of development
- **Apache 2.0 license**: Permissive for commercial use
- **CNCF graduated project**: Enterprise-grade support
- **SAML expertise**: Industry leader for SAML integrations
- **Massive community**: 33k+ stars, 8k+ forks
- **Red Hat support**: Enterprise SLA available

**Weaknesses:**
- **Legacy architecture**: Java-based, heavier resource usage
- **Multi-tenancy complexity**: Realms have scaling limits
- **Complex setup**: Many configuration options
- **No managed cloud**: Must self-host or use third-party
- **Dated UI**: Less modern developer experience

**Best for:** Enterprises with SAML requirements, teams comfortable with Java ecosystem

#### Auth0 (Okta)

**Strengths:**
- **Zero-config start**: Get running in minutes
- **Excellent documentation**: Best-in-class guides
- **Enterprise connections**: Pre-built integrations (AD, LDAP, SAML)
- **Actions/hooks**: Extensible pipeline

**Weaknesses:**
- **Cost escalates**: Per-user pricing at scale
- **Vendor lock-in**: Proprietary extensions
- **Limited self-hosting**: Only cloud option
- **B2C/B2B splitting**: Different product tiers

**Best for:** Startups, quick prototypes, teams wanting managed solution

### 8.4 Recommendation for LightRAG

**Primary Recommendation: Zitadel**

For enterprise RAG systems with multi-tenancy requirements, **Zitadel** is recommended for the following reasons:

| Criteria | Zitadel | Keycloak | Auth0 |
|----------|---------|----------|-------|
| **Multi-tenancy** | Native, unlimited realms | Realms (scaling limits) | Plan-dependent |
| **API-first** | gRPC + REST + connectRPC | REST only | REST only |
| **Self-host option** | ✅ Full parity with cloud | ✅ Only option | ❌ |
| **License (commercial)** | ⚠️ AGPL-3.0 (consider) | ✅ Apache-2.0 | Commercial |
| **Developer DX** | Modern, TypeScript | Legacy, Java | Modern |
| **Audit trail** | Event-sourced, complete | Audit logs | Audit logs |

**Decision Matrix:**

```
┌─────────────────────────────────────────────────────────────────┐
│                    PLATFORM SELECTION                            │
├─────────────────────────────────────────────────────────────────┤
│  IF you need...                    THEN use...                   │
├─────────────────────────────────────────────────────────────────┤
│  Multi-tenant SaaS                 Zitadel (native)              │
│  SAML federation                   Keycloak (mature)             │
│  Quick start / prototype           Auth0 or Supabase            │
│  Air-gapped / on-prem              Keycloak or Zitadel          │
│  Permissive license                Keycloak (Apache 2.0)        │
│  Modern API-first                  Zitadel                       │
│  Enterprise support                Keycloak (Red Hat)           │
└─────────────────────────────────────────────────────────────────┘
```

### 8.5 Implementation Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    AUTHENTICATION FLOW                           │
├─────────────────────────────────────────────────────────────────┤
│  1. User → Authorization Server (Zitadel/Keycloak)              │
│  2. Authorization Server → OIDC Token (JWT)                      │
│  3. API Gateway → Validate Token → Extract Claims               │
│  4. Claims → Tenant ID, User ID, Roles                          │
│  5. Request → Tenant Context → LightRAG Instance                │
│  6. OpenFGA → Permission Check → Query Execution               │
└─────────────────────────────────────────────────────────────────┘
```

### 8.6 Key Integration Points

```python
# Token validation middleware
from fastapi_security_oidc import OIDCIdentityProvider

oidc = OIDCIdentityProvider(
    issuer=settings.ZITADEL_DOMAIN,
    client_id=settings.ZITADEL_CLIENT_ID,
)

@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    
    # Validate OIDC token
    claims = await oidc.validate_token(token)
    
    # Extract tenant and user
    request.state.tenant_id = claims.get("org_id")
    request.state.user_id = claims.get("sub")
    request.state.roles = claims.get("roles", [])
    
    return await call_next(request)
```

### 8.7 Service Accounts for Connectors

```python
# Machine-to-machine authentication
async def get_service_account_token(service_id: str) -> str:
    """Get JWT for service account (Google Drive, SharePoint connectors)"""
    async with httpx.AsyncClient() as client:
        response = await client.post(
            f"{ZITADEL_DOMAIN}/oauth/v2/token",
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": generate_jwt_assertion(service_id),
                "scope": "openid profile",
            }
        )
        return response.json()["access_token"]
```

### 8.8 Role Synchronization to OpenFGA

```python
# Sync roles from IdP to OpenFGA
async def sync_zitadel_roles_to_openfga(org_id: str):
    """Sync organization roles to OpenFGA for fine-grained auth"""
    client = await get_openfga_client()
    
    # Get roles from Zitadel
    roles = await zitadel_client.get_organization_roles(org_id)
    
    # Write to OpenFGA
    for role in roles:
        await client.write_tuple(
            user=f"user:{role.user_id}",
            relation=role.role_name,
            object_type="organization",
            object_id=org_id,
        )
```

---

## Part 9: Document Sync & Differential Ingestion

**Verdict: ESSENTIAL for Enterprise Deployments**

Enterprise RAG systems must efficiently sync documents from external sources without reprocessing unchanged content.

### 9.1 Problem: Naive Full Reprocessing

```
Problem:
├── 10,000 documents in SharePoint
├── Daily sync job runs
├── Reprocess all 10,000 docs = ~$50/day in LLM costs
└── Only ~50 docs actually changed!
```

### 9.2 Solution: Merkle Tree Change Detection

```python
# sync/merkle.py
class MerkleTree:
    """Content-addressable change detection"""
    
    def compute_hash(self, content: str, metadata: dict) -> str:
        # Include content + metadata in hash
        data = f"{content}:{json.dumps(metadata, sort_keys=True)}"
        return hashlib.sha256(data.encode()).hexdigest()
    
    def has_changed(self, file_id: str, current_hash: str) -> bool:
        stored_hash = self.storage.get_hash(file_id)
        return stored_hash != current_hash
```

### 9.3 Traffic Controller Pattern

```
┌─────────────────────────────────────────────────────────────┐
│                    SYNC COORDINATOR                          │
├─────────────────────────────────────────────────────────────┤
│  ┌─────────────────┐      ┌─────────────────┐              │
│  │  Fast Lane      │      │  Heavy Lane      │              │
│  │  (Metadata)     │      │  (Content)       │              │
│  │  ~100ms/file    │      │  ~5-30s/file     │              │
│  └─────────────────┘      └─────────────────┘              │
│         │                          │                        │
│         ▼                          ▼                        │
│  ┌─────────────────┐      ┌─────────────────┐              │
│  │  Changed?       │──────▶  Extract        │              │
│  │  (Merkle check) │      │  Entities       │              │
│  └─────────────────┘      │  Embeddings      │              │
│         │                │  KG update        │              │
│         ▼                └─────────────────┘              │
│  ┌─────────────────┐                                      │
│  │  Skip           │                                      │
│  │  (No change)    │                                      │
│  └─────────────────┘                                      │
└─────────────────────────────────────────────────────────────┘
```

### 9.4 Aura Implementation

```python
# sync/traffic_controller.py
class TrafficController:
    async def process_file(self, file: ExternalFile):
        # Fast lane: Check if file changed
        current_hash = self.merkle.compute_hash(file.content, file.metadata)
        
        if not self.merkle.has_changed(file.id, current_hash):
            self.metrics.increment("sync.skipped")
            return SyncResult(status="skipped", reason="no_change")
        
        # Heavy lane: Process changed file
        self.metrics.increment("sync.processed")
        
        # Queue to Hatchet workflow
        await self.hatchet_client.run_workflow(
            "document-ingestion",
            {"file_id": file.id, "content": file.content}
        )
        
        # Update hash after successful processing
        await self.merkle.update_hash(file.id, current_hash)
```

### 9.5 Performance Impact

| Metric | Full Reprocess | Differential |
|--------|----------------|--------------|
| Daily cost (10k docs) | ~$50/day | ~$0.25/day |
| Processing time | ~2 hours | ~5 minutes |
| LLM API calls | 10,000 | ~50 |
| Storage writes | 10,000 | ~50 |

---

## Part 10: PostgreSQL Chat Persistence

**Verdict: RECOMMENDED for Enterprise**

Chat history persistence enables conversation continuity, audit trails, and analytics.

### 10.1 Schema Design

```sql
CREATE TABLE chat_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id VARCHAR(255) NOT NULL,
    user_id VARCHAR(255) NOT NULL,
    title VARCHAR(500),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    metadata JSONB
);

CREATE TABLE chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID REFERENCES chat_sessions(id),
    role VARCHAR(50) NOT NULL,  -- 'user', 'assistant', 'system'
    content TEXT NOT NULL,
    tokens_used INT,
    model VARCHAR(100),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    metadata JSONB  -- citations, references, etc.
);

CREATE INDEX idx_chat_sessions_tenant ON chat_sessions(tenant_id);
CREATE INDEX idx_chat_messages_session ON chat_messages(session_id, created_at);
```

### 10.2 Repository Pattern

```python
# db/pg_chat_repository.py
class ChatRepository:
    async def create_session(
        self, tenant_id: str, user_id: str, title: Optional[str] = None
    ) -> ChatSession:
        async with self.pool.acquire() as conn:
            session = await conn.fetchrow(
                """
                INSERT INTO chat_sessions (tenant_id, user_id, title)
                VALUES ($1, $2, $3)
                RETURNING *
                """,
                tenant_id, user_id, title
            )
            return ChatSession.from_row(session)
    
    async def add_message(
        self,
        session_id: UUID,
        role: str,
        content: str,
        tokens_used: Optional[int] = None,
        metadata: Optional[dict] = None,
    ) -> ChatMessage:
        ...
    
    async def get_session_history(
        self, session_id: UUID, limit: int = 100
    ) -> List[ChatMessage]:
        ...
```

### 10.3 Stream Buffer for Real-Time

```python
# services/chat/stream_buffer.py
class StreamBuffer:
    """Buffer for streaming responses before persistence"""
    
    def __init__(self):
        self._buffer: Dict[str, List[str]] = {}
    
    async def append(self, session_id: str, chunk: str):
        if session_id not in self._buffer:
            self._buffer[session_id] = []
        self._buffer[session_id].append(chunk)
    
    async def flush(self, session_id: str) -> str:
        content = "".join(self._buffer.pop(session_id, []))
        return content
```

### 10.4 Analytics Queries

```sql
-- Most active sessions
SELECT s.id, s.title, COUNT(m.id) as message_count
FROM chat_sessions s
JOIN chat_messages m ON s.id = m.session_id
WHERE s.tenant_id = $1
GROUP BY s.id
ORDER BY message_count DESC
LIMIT 10;

-- Token usage by model
SELECT model, SUM(tokens_used) as total_tokens
FROM chat_messages
WHERE created_at > NOW() - INTERVAL '7 days'
AND session_id IN (
    SELECT id FROM chat_sessions WHERE tenant_id = $1
)
GROUP BY model;
```

---

## Part 11: Document Processing Pipeline Comparison

### 11.1 Overview

Document processing is critical for RAG systems. The choice of PDF/document parser significantly impacts quality.

### 11.2 Comparison Table

| Feature | MinerU | Docling | PaddleOCR |
|---------|--------|---------|-----------|
| **License** | AGPL-3.0 | MIT | Apache-2.0 |
| **Stars** | 55k+ | 54k+ | 71k+ |
| **Language** | Python | Python | Python |
| **Primary Focus** | PDF → Markdown/JSON | Multi-format → DoclingDocument | OCR + Document Understanding |
| **PDF Processing** | Excellent | Excellent | Good |
| **OCR Languages** | 109 | Multilingual | 100+ |
| **Table Extraction** | Yes (HTML) | Yes (with structure) | Yes (PP-Structure) |
| **Formula Extraction** | Yes (LaTeX) | Yes | No |
| **Layout Analysis** | Advanced | Advanced (Heron model) | PP-Structure |
| **CPU Support** | Yes | Yes | Yes |
| **GPU Acceleration** | Yes | Yes | Yes |
| **NPU Support** | Yes (Ascend, etc.) | No | No |
| **Output Formats** | MD, JSON, HTML | MD, JSON, HTML, DocTags | JSON, MD |
| **License Risk** | ⚠️ AGPL (commercial concerns) | ✅ MIT (permissive) | ✅ Apache (permissive) |

### 11.3 MinerU (OpenDataLab)

**Strengths:**
- Excellent PDF parsing with layout preservation
- Formula extraction to LaTeX
- Table extraction to HTML
- Cross-page table merging
- GPU/NPU acceleration (Ascend, Hygon, MooreThreads, etc.)
- 109 language OCR

**Weaknesses:**
- AGPL-3.0 license (commercial use requires careful consideration)
- Larger resource footprint
- More complex setup

```python
# MinerU usage
from mineru.pdf_parse import parse_pdf

result = parse_pdf(
    "document.pdf",
    output_format="markdown",
    enable_ocr=True,
    enable_formula=True,
)
```

### 11.4 Docling (IBM)

**Strengths:**
- MIT license (permissive for commercial use)
- Multi-format support (PDF, DOCX, PPTX, XLSX, HTML, images, LaTeX)
- VLM backend option (GraniteDocling)
- MCP server support
- Good integration ecosystem (LangChain, LlamaIndex, CrewAI, Haystack)
- Lightweight deployment

**Weaknesses:**
- Formula extraction less mature than MinerU
- No NPU support

```python
# Docling usage
from docling.document_converter import DocumentConverter

converter = DocumentConverter()
result = converter.convert("document.pdf")
print(result.document.export_to_markdown())
```

### 11.5 PaddleOCR (Baidu)

**Strengths:**
- Largest user base (71k+ stars)
- 100+ language support
- PP-Structure for document layout
- Excellent heavy OCR (handwriting, low-quality scans)
- LangChain integration
- Active development

**Weaknesses:**
- Less focused on PDF structure preservation
- Table extraction quality lower than alternatives
- No built-in formula support

```python
# PaddleOCR usage
from paddleocr import PaddleOCR

ocr = PaddleOCR(use_angle_cls=True, lang='en')
result = ocr.ocr("document.png", cls=True)
```

### 11.6 Recommendation by Use Case

| Use Case | Recommended | Reason |
|----------|-------------|--------|
| **Commercial RAG** | Docling | MIT license, good enough quality |
| **Scientific Papers** | MinerU | Best formula extraction |
| **Multi-format Enterprise** | Docling | Broad format support |
| **Heavy OCR (scans)** | PaddleOCR | Best handwriting/low-quality |
| **Chinese Documents** | PaddleOCR | Extensive Chinese optimization |
| **Air-gapped/On-prem** | Docling or MinerU | Both support local deployment |
| **GPU-constrained** | PaddleOCR | Efficient CPU inference |

### 11.7 Integration Pattern

```python
# document_processor.py
from abc import ABC, abstractmethod
from typing import List
from pydantic import BaseModel

class ParsedDocument(BaseModel):
    text: str
    tables: List[dict]
    images: List[dict]
    metadata: dict

class DocumentProcessor(ABC):
    @abstractmethod
    async def parse(self, file_path: str) -> ParsedDocument:
        pass

class DoclingProcessor(DocumentProcessor):
    async def parse(self, file_path: str) -> ParsedDocument:
        from docling.document_converter import DocumentConverter
        converter = DocumentConverter()
        result = converter.convert(file_path)
        return ParsedDocument(
            text=result.document.export_to_markdown(),
            tables=self._extract_tables(result),
            images=self._extract_images(result),
            metadata={"source": file_path, "processor": "docling"}
        )

class MinerUProcessor(DocumentProcessor):
    async def parse(self, file_path: str) -> ParsedDocument:
        from mineru.pdf_parse import parse_pdf
        result = parse_pdf(file_path, output_format="json")
        return ParsedDocument(...)

# Factory
def get_processor(config: dict) -> DocumentProcessor:
    backend = config.get("processor", "docling")
    if backend == "docling":
        return DoclingProcessor()
    elif backend == "mineru":
        return MinerUProcessor()
    elif backend == "paddle":
        return PaddleOCRProcessor()
```

---

## Part 12: Implementation Priorities

### Phase 1: Foundation (Weeks 1-4)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Add OpenTelemetry tracing | 1 week |
| P0 | Add structured logging (structlog) | 3 days |
| P0 | Add Prometheus metrics | 3 days |
| P1 | Refactor configuration to hierarchical | 1 week |
| P1 | Add correlation ID middleware | 2 days |

### Phase 2: Performance (Weeks 5-8)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Integrate GPTCache for semantic caching | 2 weeks |
| P1 | Parallel vector lookups | 1 week |
| P1 | Query result caching | 1 week |

### Phase 3: Access Control (Weeks 9-12)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Deploy OpenFGA | 1 week |
| P0 | Design authorization model | 3 days |
| P1 | Tuple sync layer | 2 weeks |
| P1 | Query integration | 1 week |

### Phase 4: Prompt Optimization (Weeks 13-16)

| Priority | Task | Effort |
|----------|------|--------|
| P1 | Define DSPy signatures | 1 week |
| P1 | Wrap extraction in DSPy modules | 2 weeks |
| P2 | Add optimization pipeline | 2 weeks |

---

## Part 5: Technology Decision Matrix

| Technology | Category | Enterprise Value | Integration Effort | Priority |
|------------|----------|------------------|-------------------|----------|
| OpenTelemetry | Observability | Critical | Low | **P0** |
| Prometheus | Metrics | Critical | Low | **P0** |
| structlog | Logging | High | Low | **P0** |
| GPTCache | Performance | High | Medium | **P1** |
| OpenFGA | Access Control | High | High | **P1** |
| DSPy | Optimization | Medium | Medium | **P2** |
| LangExtract | Extraction | Low | Medium | **P3** |

---

## Part 6: Architecture Diagram - Target State

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                              API Gateway                                     │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │ Rate Limit  │  │ Auth (JWT)  │  │ Correlation │  │ Versioning  │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
┌─────────────────────────────────────────────────────────────────────────────┐
│                           LightRAG Core                                      │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐             │
│  │  DSPy Modules   │  │ Semantic Cache  │  │  Pipeline Mgr   │             │
│  │  (Optimized)    │  │  (GPTCache)     │  │  (Async)        │             │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘             │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
┌─────────────────────────────────────────────────────────────────────────────┐
│                          Storage Layer                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │ Graph DB    │  │ Vector DB   │  │ KV Store    │  │ Cache (Redis)│        │
│  │ (Neo4j)     │  │ (Qdrant)    │  │ (PostgreSQL)│  │             │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
                                    │
┌─────────────────────────────────────────────────────────────────────────────┐
│                        Cross-Cutting Concerns                                │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐        │
│  │ OpenFGA     │  │ OpenTelemetry│  │ Prometheus  │  │ Secrets     │        │
│  │ (AuthZ)     │  │ (Tracing)   │  │ (Metrics)   │  │ (Vault)     │        │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘        │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Appendix A: Required Dependencies

```toml
# pyproject.toml additions

[project.dependencies]
# Observability
opentelemetry-api = ">=1.20.0"
opentelemetry-sdk = ">=1.20.0"
opentelemetry-instrumentation-fastapi = ">=0.41b0"
opentelemetry-exporter-otlp = ">=1.20.0"
prometheus-client = ">=0.19.0"
structlog = ">=23.0.0"

# Caching
gptcache = ">=0.1.0"

# Prompt optimization
dspy-ai = ">=2.5.0"

# Access control
openfga-sdk = ">=0.3.0"

# Optional extraction
langextract = ">=0.1.0"

# Configuration
pydantic-settings = ">=2.0.0"

# Dependency injection
dependency-injector = ">=4.0.0"
```

---

## Appendix B: File Structure - Target

```
lightrag/
├── __init__.py
├── lightrag.py                 # Simplified orchestrator
├── base.py                     # Base interfaces
├── config/                     # NEW: Hierarchical config
│   ├── __init__.py
│   ├── llm.py
│   ├── storage.py
│   └── observability.py
├── observability/              # NEW: Observability
│   ├── __init__.py
│   ├── tracing.py              # OpenTelemetry setup
│   ├── metrics.py              # Prometheus metrics
│   └── logging.py              # structlog config
├── auth/                       # NEW: Authorization
│   ├── __init__.py
│   ├── openfga_client.py
│   └── middleware.py
├── cache/                      # NEW: Caching
│   ├── __init__.py
│   ├── semantic_cache.py       # GPTCache integration
│   └── query_cache.py
├── dspy/                       # NEW: DSPy integration
│   ├── __init__.py
│   ├── signatures.py
│   ├── modules.py
│   └── metrics.py
├── operations/
│   ├── extraction.py           # Refactored with DSPy
│   ├── query.py
│   └── merge.py
├── kg/
│   └── ...                     # Storage implementations
├── llm/
│   └── ...                     # LLM bindings
└── api/
    ├── lightrag_server.py
    ├── middleware/             # NEW: Middleware
    │   ├── correlation.py
    │   └── rate_limit.py
    └── routers/
        └── ...
```

---

## Appendix C: Quick Start - OpenTelemetry Integration

```python
# lightrag/observability/tracing.py

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

def setup_tracing(app, otlp_endpoint: str = "http://localhost:4317"):
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(otlp_endpoint)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app)
    return trace.get_tracer("lightrag")

# Usage in operations
tracer = trace.get_tracer(__name__)

async def rag_query(query: str):
    with tracer.start_as_current_span("rag_query") as span:
        span.set_attribute("query.length", len(query))
        span.set_attribute("query.mode", "hybrid")
        
        with tracer.start_as_current_span("vector_retrieval"):
            docs = await retrieve(query)
            span.set_attribute("docs.count", len(docs))
        
        with tracer.start_as_current_span("llm_generation"):
            response = await generate(query, docs)
        
        return response
```

---

## Part 7: Workflow Orchestration - Hatchet

**Verdict: STRONGLY RECOMMENDED**

Hatchet is a modern, code-first workflow orchestration platform designed for AI agents and real-time data processing. It addresses LightRAG's current in-process semaphore-based parallelism with durable, observable workflows.

### 7.1 Why Hatchet Over Alternatives

| Feature | Hatchet | Temporal | Airflow | Celery |
|---------|---------|----------|---------|--------|
| **Task Start Latency** | ~25ms | ~25ms | 5-30s | 5-100ms+ |
| **Concurrent Tasks** | 1000s | 10000+ | Variable | Variable |
| **Durable Execution** | ✅ | ✅ | ❌ | ❌ |
| **Durable Sleep/Checkpoints** | ✅ | ✅ | ❌ | ❌ |
| **Human-in-the-loop** | ✅ (durable events) | ✅ | Limited | ❌ |
| **Global Rate Limits** | ✅ | ❌ | ❌ | ❌ |
| **Event-Based Triggering** | ✅ | ❌ | ✅ | ❌ |
| **Real-time Streaming** | ✅ | ❌ | ❌ | ❌ |
| **Infrastructure** | PostgreSQL | PostgreSQL/MySQL | PostgreSQL + Redis | Redis/RabbitMQ |
| **License** | MIT | MIT | Apache 2.0 | BSD |
| **Complexity** | Low | High | Medium | Low |

**Hatchet Advantages for LightRAG:**
1. **LLM Rate Limits**: Native rate limiting prevents API quota exhaustion
2. **Durable Execution**: Long-running document processing survives failures
3. **Low Latency**: ~25ms task dispatch for real-time query response
4. **Child Spawning**: Parallel document chunk processing
5. **Simple Stack**: PostgreSQL aligns with existing storage

### 7.2 Document Ingestion Pipeline with Hatchet

```python
from hatchet_sdk import Hatchet, Context, RateLimit

hatchet = Hatchet()

@hatchet.workflow(name="DocumentIngestion")
class DocumentWorkflow:
    
    @hatchet.task(rate_limits=[RateLimit(static_key="openai-embeddings", units=1)])
    async def generate_embeddings(self, input: ChunkInput, ctx: Context):
        """Rate-limited embedding generation"""
        embeddings = await self.embedding_model.embed(input.text)
        return {"embeddings": embeddings}
    
    @hatchet.task(parents=[generate_embeddings])
    async def extract_entities(self, input, ctx: Context):
        """Knowledge graph entity extraction"""
        embeddings = ctx.task_output(self.generate_embeddings)["embeddings"]
        entities = await self.extractor.extract(input.text)
        return {"entities": entities}
    
    @hatchet.task(parents=[extract_entities])
    async def build_relations(self, input, ctx: Context):
        """Build knowledge graph relationships"""
        entities = ctx.task_output(self.extract_entities)["entities"]
        relations = await self.relation_extractor.extract(input.text, entities)
        return {"relations": relations}
    
    @hatchet.task(parents=[build_relations])
    async def store_to_kg(self, input, ctx: Context):
        """Persist to knowledge graph storage"""
        entities = ctx.task_output(self.extract_entities)["entities"]
        relations = ctx.task_output(self.build_relations)["relations"]
        await self.kg_store.upsert(entities, relations)
        return {"status": "complete"}
```

### 7.3 Human-in-the-Loop with Durable Events

```python
from hatchet_sdk import DurableContext, SleepCondition, UserEventCondition
from datetime import timedelta

@durable_workflow.durable_task()
async def document_review_pipeline(input: ReviewInput, ctx: DurableContext):
    """Wait for human approval (hours/days) with timeout"""
    
    # Wait for review OR timeout after 24 hours
    wait_result = await ctx.aio_wait_for(
        "approval",
        or_(
            SleepCondition(timedelta(hours=24)),
            UserEventCondition(event_key=f"doc:{input.doc_id}:approve"),
        ),
    )
    
    if wait_result.timed_out:
        return {"status": "timeout", "action": "escalate"}
    
    return {"status": "approved", "reviewer": wait_result.user}
```

### 7.4 Rate Limiting & Concurrency

```python
# Dynamic per-user rate limits
@workflow.task(
    rate_limits=[
        RateLimit(
            dynamic_key="input.user_id",  # CEL expression
            units=1,
            limit=10,
            duration=RateLimitDuration.MINUTE
        )
    ]
)
async def query_llm(input, ctx):
    ...

# Concurrency control (fair scheduling)
workflow = hatchet.workflow(
    name="RAGQuery",
    concurrency=ConcurrencyExpression(
        expression="input.tenant_id",
        max_runs=5,
        limit_strategy=ConcurrencyLimitStrategy.GROUP_ROUND_ROBIN
    )
)
```

### 7.5 Error Handling & Retries

```python
@workflow.task(
    retries=3,
    backoff_factor=2.0,        # Exponential: 2s, 4s, 8s...
    backoff_max_seconds=60,
    execution_timeout=timedelta(minutes=5)
)
async def extract_entities(input, ctx: Context):
    if ctx.retry_count < 2:
        raise Exception("Transient failure")
    return {"entities": [...]}

# Non-retryable errors
@workflow.task(retries=3)
async def bill_user(input, ctx: Context):
    if input.invalid_card:
        raise NonRetryableException("Invalid payment method")
```

### 7.6 Architecture with Hatchet

```
┌─────────────────┐     ┌──────────────────┐
│  LightRAG API   │────▶│   Hatchet Engine │
└─────────────────┘     │   (PostgreSQL)   │
                        └────────┬─────────┘
                                 │
         ┌───────────────────────┼───────────────────────┐
         ▼                       ▼                       ▼
┌─────────────────┐     ┌──────────────────┐    ┌─────────────────┐
│ Ingestion Worker│     │  Query Worker    │    │  KG Worker      │
│ - Chunk docs    │     │ - Retrieve chunks│    │ - Extract entities
│ - Gen embeddings│     │ - Generate resp  │    │ - Build relations│
└─────────────────┘     └──────────────────┘    └─────────────────┘
```

---

## Part 8: Agents & Human-in-the-Loop (HITL)

### 8.1 Agent Framework Comparison

| Feature | LangGraph | AutoGen | CrewAI | LlamaIndex |
|---------|-----------|---------|--------|------------|
| **HITL Support** | Native (interrupt_before/after) | 3 modes | Task-level `human_input` | Workflow events |
| **State Management** | Checkpointer-based | Per-agent config | Task context | Resource objects |
| **Multi-Agent** | Supervisor, hierarchical | GroupChat | Sequential/hierarchical | AgentWorkflow |
| **Orchestration** | Graph-based DAG with cycles | Conversation patterns | Process-based | Event-driven |
| **Enterprise** | LangSmith tracing | Code execution sandboxes | RBAC, Enterprise console | Cloud deployment |

**Recommendation:** **LangGraph** for complex workflows requiring deterministic + agentic patterns

### 8.2 HITL Patterns

| Pattern | Description | Use Case |
|---------|-------------|----------|
| **Approval Gates** | Require human sign-off before critical actions | Financial transactions, data deletions |
| **Feedback Loops** | Human reviews and corrects outputs | Content generation, code review |
| **Oversight Mode** | Human monitors and can intervene anytime | High-risk autonomous operations |
| **Escalation Triggers** | Auto-escalate when confidence < threshold | Uncertain classifications |

### 8.3 LangGraph Integration Pattern

```python
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import StateGraph

checkpointer = MemorySaver()
graph = StateGraph(State)

# Define nodes
graph.add_node("retrieve", retrieve_node)
graph.add_node("reason", reason_node)
graph.add_node("human_review", human_review_node)
graph.add_node("execute", execute_node)

# Define edges
graph.add_edge("retrieve", "reason")
graph.add_edge("reason", "human_review")
graph.add_edge("human_review", "execute")

# Interrupt before execution for approval
app = graph.compile(
    checkpointer=checkpointer,
    interrupt_before=["execute"]  # Pauses here for human review
)

# Resume after human approval
result = app.invoke(input, config={"thread_id": "session-123"})
# Human reviews...
result = app.invoke(None, config={"thread_id": "session-123"})  # Continues
```

### 8.4 CrewAI Guardrails Pattern

```python
from crewai import Task, Agent

approval_task = Task(
    description="Review the proposed action",
    agent=reviewer_agent,
    human_input=True,  # Requires human review
    guardrail=lambda output: (
        "approved" in output.lower(), 
        output
    ),
    guardrail_max_retries=3
)

research_crew = Crew(
    agents=[researcher, analyst, writer],
    tasks=[research_task, analysis_task, approval_task, report_task],
    process=Process.sequential
)
```

### 8.5 Multi-Agent Orchestration Patterns

**Hierarchical Supervisor (LangGraph):**
```
         [Supervisor]
        /     |      \
   [Agent1] [Agent2] [Agent3]
        \     |      /
         [Aggregator]
```

**Group Chat (AutoGen):**
```python
from autogen import GroupChat

groupchat = GroupChat(
    agents=[researcher, analyst, human_proxy],
    speaker_selection_method="round_robin",  # or "auto", "random"
    max_round=10
)
```

### 8.6 Enterprise Audit Trail Requirements

1. **Immutable logs**: All decisions, timestamps, actor IDs
2. **State snapshots**: Before/after each human intervention
3. **Replay capability**: Restore any checkpoint for debugging
4. **Compliance metadata**: GDPR flags, retention policies

---

## Part 9: Connector Ecosystem

### 9.1 Universal Connector Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    CONNECTOR MARKETPLACE                         │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────────┐  │
│  │   Registry  │  │  Metadata   │  │   Version Management    │  │
│  │   Service   │  │   Store     │  │   & Dependency Graph    │  │
│  └─────────────┘  └─────────────┘  └─────────────────────────┘  │
├─────────────────────────────────────────────────────────────────┤
│                      CONNECTOR RUNTIME                           │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │                    Connector Interface                      │ │
│  │  - discover(schema)  - check_connection()                   │ │
│  │  - read(config, state, stream)  - write(records)           │ │
│  └────────────────────────────────────────────────────────────┘ │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────────────────┐ │
│  │   Source     │ │  Transform   │ │      Destination         │ │
│  │  Connectors  │ │   Pipeline   │ │      Connectors          │ │
│  └──────────────┘ └──────────────┘ └──────────────────────────┘ │
├─────────────────────────────────────────────────────────────────┤
│                    RAG PROCESSING LAYER                          │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────────────────┐ │
│  │   Chunking   │ │   Embedding  │ │    Graph Extraction      │ │
│  │   Service    │ │   Service    │ │    (LightRAG-style)      │ │
│  └──────────────┘ └──────────────┘ └──────────────────────────┘ │
└─────────────────────────────────────────────────────────────────┘
```

### 9.2 Enterprise Data Sources

| Category | Sources | Document Types |
|----------|---------|----------------|
| **Collaboration** | SharePoint, Confluence, Notion, Google Drive | Documents, wikis, pages |
| **CRM** | Salesforce, HubSpot, Zendesk | Records, tickets, knowledge articles |
| **Communication** | Slack, Microsoft Teams, Discord | Messages, threads, files |
| **Databases** | PostgreSQL, MongoDB, Snowflake, BigQuery | Structured data |
| **Storage** | S3, Azure Blob, GCS, Box | Files, PDFs, images |
| **Code** | GitHub, GitLab, Jira | Repositories, issues, PRs |
| **Knowledge** | ServiceNow, Freshdesk, Intercom | Articles, FAQs |

### 9.3 Connector SDK Design

```python
from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional
from pydantic import BaseModel

class Document(BaseModel):
    id: str
    content: str
    metadata: dict
    source_type: str
    source_url: Optional[str]

class BaseConnector(ABC):
    """Base interface for all connectors"""
    
    @abstractmethod
    async def discover(self, config: dict) -> list[str]:
        """Discover available streams/entities"""
        pass
    
    @abstractmethod
    async def check_connection(self, config: dict) -> bool:
        """Validate credentials and permissions"""
        pass
    
    @abstractmethod
    async def read(
        self, 
        config: dict, 
        state: Optional[dict],
        streams: list[str]
    ) -> AsyncIterator[Document]:
        """Extract documents with incremental state support"""
        pass

class RAGConnector(BaseConnector):
    """Extended interface for RAG-specific processing"""
    
    def get_chunking_config(self) -> ChunkingConfig:
        """Return source-specific chunking recommendations"""
        return ChunkingConfig(
            chunk_size=1000,
            chunk_overlap=200,
            respect_boundaries=True  # e.g., don't split paragraphs
        )
    
    def get_metadata_schema(self) -> dict:
        """Return schema for source-specific metadata"""
        pass
```

### 9.4 SharePoint Connector Example

```python
class SharePointConnector(RAGConnector):
    source_type = "sharepoint"
    
    def __init__(self, config: SharePointConfig):
        self.client = SharePointClient(
            site_url=config.site_url,
            client_id=config.client_id,
            client_secret=config.client_secret
        )
    
    async def read(
        self, 
        config: dict, 
        state: Optional[dict],
        streams: list[str]
    ) -> AsyncIterator[Document]:
        last_modified = state.get("last_modified") if state else None
        
        for library in streams:
            async for item in self.client.list_items(
                library, 
                modified_after=last_modified
            ):
                content = await self.client.download_file(item.url)
                yield Document(
                    id=item.id,
                    content=content,
                    metadata={
                        "title": item.name,
                        "modified": item.modified,
                        "author": item.author,
                        "library": library
                    },
                    source_type=self.source_type,
                    source_url=item.url
                )
```

### 9.5 Connector Directory Structure

```
lightrag/
├── connectors/
│   ├── base/
│   │   ├── __init__.py
│   │   ├── source.py          # BaseSourceConnector
│   │   ├── destination.py     # BaseDestinationConnector
│   │   └── protocol.py        # Connector protocol definitions
│   ├── sources/
│   │   ├── sharepoint/
│   │   │   ├── __init__.py
│   │   │   ├── connector.py
│   │   │   └── config.py
│   │   ├── confluence/
│   │   ├── salesforce/
│   │   ├── slack/
│   │   ├── github/
│   │   ├── s3/
│   │   └── filesystem/
│   ├── transforms/
│   │   ├── chunker.py         # Document chunking strategies
│   │   ├── metadata.py        # Metadata extraction
│   │   └── graph_extractor.py # Entity/relation extraction
│   └── registry/
│       ├── connector_registry.py
│       └── metadata_store.py
├── sdk/
│   ├── cdk/                   # Connector Development Kit
│   ├── testing/               # Test utilities
│   └── cli/                   # Connector CLI tools
```

### 9.6 Airbyte Integration Option

**Hybrid Approach:**
- Use Airbyte's 300+ connectors for bulk data movement
- LightRAG connectors for real-time/incremental ingestion
- Airbyte destination: Vector DB (Qdrant/Pinecone)

```yaml
# Airbyte configuration for LightRAG
source:
  type: sharepoint
  config:
    site_url: ${SHAREPOINT_URL}
    credentials:
      client_id: ${SHAREPOINT_CLIENT_ID}
      client_secret: ${SHAREPOINT_SECRET}

destination:
  type: qdrant
  config:
    url: ${QDRANT_URL}
    collection: lightrag_documents
```

---

## Part 10: DeepResearch Capabilities

### 10.1 DeepResearch vs Standard RAG

| Aspect | Standard RAG | DeepResearch |
|--------|--------------|--------------|
| Query handling | Single retrieval pass | Iterative multi-step queries |
| Reasoning | Direct answer extraction | Multi-hop reasoning chains |
| Sources | Static document corpus | Dynamic (local + web) |
| Output | Brief answer | Comprehensive report with citations |
| Autonomy | Single LLM call | Agentic loops with tool use |

### 10.2 Multi-Hop Reasoning Example

```
Query: "What companies did the CEO of the firm that acquired GitHub work at previously?"

Hop 1: Identify GitHub acquirer → Microsoft
Hop 2: Find Microsoft CEO at acquisition time → Satya Nadella  
Hop 3: Research Nadella's previous employers → Sun Microsystems, etc.
```

### 10.3 Agentic Research Patterns

- **Query Decomposition**: Break complex questions into sub-questions
- **Iterative Refinement**: Generate follow-up queries based on findings
- **Source Verification**: Cross-reference claims across multiple sources
- **Confidence Scoring**: Assess answer reliability, trigger deeper search if low
- **Self-Reflection**: Evaluate if evidence is sufficient or more research needed

### 10.4 Research Agent Implementation

```python
from dataclasses import dataclass
from enum import Enum

class ResearchMode(Enum):
    QUICK = "quick"        # Standard RAG
    BALANCED = "balanced"  # Local + limited web
    DEEP = "deep"          # Full agentic research

@dataclass
class ResearchReport:
    executive_summary: str
    sections: list[dict]
    citations: list[dict]
    confidence_level: str  # high, medium, low
    knowledge_gaps: list[str]  # what couldn't be found

class ResearchAgent:
    def __init__(self, kg_store, vector_store, web_provider):
        self.local_retriever = HybridRetriever(kg_store, vector_store)
        self.web_search = web_provider
        self.max_iterations = 5
    
    async def research(self, query: str, mode: ResearchMode) -> ResearchReport:
        # Step 1: Plan research
        plan = await self.plan(query)
        findings = []
        
        for sub_question in plan.sub_questions:
            for attempt in range(self.max_iterations):
                # Try local first
                local = await self.local_retriever.search(sub_question)
                
                # Augment with web if needed
                if mode != ResearchMode.QUICK and self.needs_web(local):
                    web = await self.web_search.search(sub_question)
                    evidence = self.merge_and_dedupe(local, web)
                else:
                    evidence = local
                
                # Check confidence
                if self.confidence(evidence) > 0.7:
                    findings.append(evidence)
                    break
                
                # Refine query based on gaps
                sub_question = await self.reflect(sub_question, evidence)
        
        return await self.synthesize(findings, plan)
    
    async def plan(self, query: str) -> ResearchPlan:
        """Decompose query into sub-questions"""
        return await self.llm.generate(
            system_prompt=PLANNING_PROMPT,
            messages=[{"role": "user", "content": query}]
        )
    
    async def reflect(self, query: str, evidence: list) -> str:
        """Generate refined query based on evidence gaps"""
        return await self.llm.generate(
            system_prompt=REFLECTION_PROMPT,
            messages=[{
                "role": "user", 
                "content": f"Query: {query}\nEvidence: {evidence}\nWhat's missing?"
            }]
        )
```

### 10.5 Web Search Providers

| Service | Strengths | Pricing |
|---------|-----------|---------|
| **Tavily** | AI-optimized, structured results, answer extraction | Free tier + $0.004/search |
| **Serper** | Fast Google SERP, rich snippets | 2,500 free/mo |
| **Bing Search API** | Official Microsoft, web + news | Free tier + pay-per-use |
| **Brave Search API** | Privacy-focused, independent index | 2,000 free/mo |
| **Exa** | Neural search, semantic ranking | Free tier available |

**Recommended: Tavily** for AI research workflows

```python
from tavily import TavilyClient

async def web_search(query: str, max_results: int = 5) -> list[Source]:
    client = TavilyClient(api_key=settings.TAVILY_API_KEY)
    results = client.search(
        query=query,
        search_depth="advanced",
        include_raw_content=True,
        include_domains=["arxiv.org", "docs.python.org"],  # optional whitelist
        max_results=max_results
    )
    return [Source(
        url=r["url"], 
        content=r["content"], 
        title=r["title"]
    ) for r in results["results"]]
```

### 10.6 Hybrid Retrieval (Local + Web)

```python
class HybridRetriever:
    def __init__(self, kg_store, vector_store, web_api):
        self.kg = kg_store
        self.vector = vector_store
        self.web = web_api
    
    async def retrieve(self, query: str, mode: str = "auto") -> list[Document]:
        if mode == "auto":
            mode = self._classify_query(query)  # local, web, or hybrid
        
        results = []
        
        if mode in ("local", "hybrid"):
            # Knowledge graph search
            kg_results = await self.kg.query(query)
            # Vector similarity search
            vec_results = await self.vector.similarity_search(query, k=10)
            results.extend(self._merge_local(kg_results, vec_results))
        
        if mode in ("web", "hybrid"):
            web_results = await self.web.search(query)
            # Dedupe against local results
            results.extend(self._dedupe(web_results, results))
        
        return self._rerank(results, query)
    
    def _classify_query(self, query: str) -> str:
        """Determine if query needs web search"""
        real_time_indicators = ["latest", "recent", "current", "today", "news"]
        if any(indicator in query.lower() for indicator in real_time_indicators):
            return "hybrid"
        return "local"
```

### 10.7 Research Report Generation with Citations

```python
@dataclass
class Citation:
    source_id: str
    url: str
    title: str
    snippet: str
    relevance_score: float

class ReportGenerator:
    def __init__(self, template: str = "academic"):
        self.template = template  # academic, business, summary
    
    async def generate(self, findings: list, sources: list[Source]) -> ResearchReport:
        # Build citation index
        citation_map = {s.id: Citation(
            source_id=s.id,
            url=s.url,
            title=s.title,
            snippet=s.content[:200],
            relevance_score=s.score
        ) for s in sources}
        
        # Generate with inline citations
        report = await self.llm.generate(
            system_prompt=REPORT_SYSTEM_PROMPT,
            messages=[{
                "role": "user", 
                "content": f"Findings: {findings}\nSources: {list(citation_map.values())}"
            }],
            response_format=ResearchReport  # Structured output
        )
        
        return report

# API Endpoint
@router.post("/research")
async def deep_research(
    query: str,
    mode: ResearchMode = ResearchMode.BALANCED,
    max_sources: int = 20,
    include_web: bool = True,
    report_format: str = "markdown"
) -> ResearchResponse:
    agent = ResearchAgent(kg_store, vector_store, web_provider)
    report = await agent.research(query, mode)
    return ResearchResponse(
        report=report,
        format=report_format
    )
```

---

## Part 11: Additional Enterprise Features

### 11.1 Workflow Builder (No-Code/Low-Code)

**Feature:** Visual workflow designer for creating RAG pipelines

```
┌─────────────────────────────────────────────────────────────────┐
│                    WORKFLOW BUILDER UI                           │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────┐    ┌─────────┐    ┌─────────┐    ┌─────────┐      │
│  │  Start  │───▶│Document │───▶│ Extract │───▶│  Store  │      │
│  │ Trigger │    │  Input  │    │Entities │    │   KG    │      │
│  └─────────┘    └─────────┘    └─────────┘    └─────────┘      │
│       │              │              │              │            │
│       │         ┌────┴────┐    ┌────┴────┐    ┌────┴────┐      │
│       │         │  Chunk  │    │   HITL  │    │  Query  │      │
│       │         │   PDF   │    │ Review  │    │         │      │
│       │         └─────────┘    └─────────┘    └─────────┘      │
│       │                                                        │
│       ▼                                                        │
│  ┌─────────┐                                                   │
│  │  End    │                                                   │
│  └─────────┘                                                   │
└─────────────────────────────────────────────────────────────────┘
```

**Implementation Options:**
- **React Flow**: Open-source workflow builder component
- **n8n integration**: Embed n8n workflows
- **Custom DSL**: JSON-based workflow definition

```typescript
// Workflow definition schema
interface WorkflowNode {
  id: string;
  type: 'trigger' | 'connector' | 'processor' | 'llm' | 'condition' | 'hitl' | 'output';
  config: Record<string, any>;
  position: { x: number; y: number };
}

interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  condition?: string;
}

interface Workflow {
  id: string;
  name: string;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  version: string;
}
```

### 11.2 Real-Time Streaming Responses

```python
from fastapi.responses import StreamingResponse

@router.post("/query/stream")
async def query_stream(request: QueryRequest):
    async def generate():
        async for chunk in rag.aquery_stream(request.query, mode=request.mode):
            yield f"data: {json.dumps(chunk)}\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )
```

### 11.3 Multi-Modal Support

```python
class MultiModalDocument(BaseModel):
    id: str
    text: Optional[str]
    images: list[ImageChunk]
    tables: list[TableChunk]
    audio: Optional[AudioChunk]

class MultiModalRAG:
    async def ingest(self, doc: MultiModalDocument):
        # Extract text from images (OCR)
        if doc.images:
            text_from_images = await self.ocr.extract(doc.images)
        
        # Extract text from tables
        if doc.tables:
            table_descriptions = await self.table_extractor.describe(doc.tables)
        
        # Transcribe audio
        if doc.audio:
            transcript = await self.whisper.transcribe(doc.audio)
        
        # Combine and index
        combined_text = self.combine_modalities(
            doc.text, text_from_images, table_descriptions, transcript
        )
        await self.index(combined_text)
```

### 11.4 Feedback & Learning Loop

```python
class FeedbackSystem:
    async def record_feedback(
        self,
        query_id: str,
        response_id: str,
        feedback_type: FeedbackType,  # positive, negative, correction
        details: Optional[dict]
    ):
        """Record user feedback for continuous improvement"""
        await self.feedback_store.insert({
            "query_id": query_id,
            "response_id": response_id,
            "type": feedback_type,
            "details": details,
            "timestamp": datetime.utcnow()
        })
        
        # Trigger re-evaluation if enough negative feedback
        if await self._should_retrain(response_id):
            await self._queue_for_optimization(response_id)
    
    async def get_training_data(self) -> list[TrainingExample]:
        """Export feedback as training data for DSPy optimization"""
        return await self.feedback_store.get_positive_examples()
```

### 11.5 A/B Testing Framework

```python
class ABTestingFramework:
    def __init__(self):
        self.experiments = {}
    
    async def get_variant(
        self, 
        experiment_id: str, 
        user_id: str
    ) -> str:
        """Get variant assignment for user"""
        experiment = self.experiments[experiment_id]
        
        # Consistent hashing for stable assignment
        variant_hash = hashlib.md5(
            f"{experiment_id}:{user_id}".encode()
        ).hexdigest()
        
        return experiment.get_variant(variant_hash)
    
    async def record_metric(
        self,
        experiment_id: str,
        variant: str,
        metric_name: str,
        value: float
    ):
        """Record metric for analysis"""
        await self.metrics_store.insert({
            "experiment_id": experiment_id,
            "variant": variant,
            "metric": metric_name,
            "value": value,
            "timestamp": datetime.utcnow()
        })

# Usage
@router.post("/query")
async def query(request: QueryRequest, user: User = Depends(get_user)):
    variant = await ab.get_variant("prompt_v2", user.id)
    
    if variant == "control":
        response = await rag.query(request.query, prompt_version="v1")
    else:
        response = await rag.query(request.query, prompt_version="v2")
    
    await ab.record_metric("prompt_v2", variant, "latency", response.latency)
    return response
```

### 11.6 Cost Tracking & Optimization

```python
class CostTracker:
    def __init__(self):
        self.pricing = {
            "gpt-4": {"input": 0.03 / 1000, "output": 0.06 / 1000},
            "gpt-3.5-turbo": {"input": 0.001 / 1000, "output": 0.002 / 1000},
            "claude-3-opus": {"input": 0.015 / 1000, "output": 0.075 / 1000},
        }
    
    async def track_usage(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        operation: str,
        workspace_id: str
    ):
        cost = (
            input_tokens * self.pricing[model]["input"] +
            output_tokens * self.pricing[model]["output"]
        )
        
        await self.usage_store.insert({
            "workspace_id": workspace_id,
            "model": model,
            "operation": operation,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost,
            "timestamp": datetime.utcnow()
        })
        
        # Alert if over budget
        monthly_spend = await self.get_monthly_spend(workspace_id)
        budget = await self.get_budget(workspace_id)
        
        if monthly_spend > budget * 0.8:
            await self.alerts.send_budget_warning(workspace_id, monthly_spend, budget)
```

---

## Part 12: Updated Implementation Priorities

### Phase 1: Foundation (Weeks 1-4)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Add OpenTelemetry tracing | 1 week |
| P0 | Add structured logging (structlog) | 3 days |
| P0 | Add Prometheus metrics | 3 days |
| P1 | Integrate Hatchet workflow engine | 1 week |
| P1 | Add correlation ID middleware | 2 days |

### Phase 2: Performance & Caching (Weeks 5-8)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Integrate GPTCache for semantic caching | 2 weeks |
| P1 | Parallel vector lookups | 1 week |
| P1 | Query result caching | 1 week |

### Phase 3: Access Control & Auth (Weeks 9-12)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Deploy OpenFGA | 1 week |
| P0 | Design authorization model | 3 days |
| P1 | Tuple sync layer | 2 weeks |
| P1 | Query integration | 1 week |

### Phase 4: Agent & HITL (Weeks 13-18)

| Priority | Task | Effort |
|----------|------|--------|
| P0 | Integrate LangGraph for agent orchestration | 2 weeks |
| P1 | Implement HITL approval workflows | 2 weeks |
| P1 | Add checkpoint-based audit trails | 1 week |

### Phase 5: Connectors (Weeks 19-24)

| Priority | Task | Effort |
|----------|------|--------|
| P1 | Build connector SDK | 2 weeks |
| P1 | Implement SharePoint connector | 1 week |
| P1 | Implement Confluence connector | 1 week |
| P2 | Implement Slack connector | 1 week |
| P2 | Implement GitHub connector | 1 week |

### Phase 6: DeepResearch (Weeks 25-30)

| Priority | Task | Effort |
|----------|------|--------|
| P1 | Integrate Tavily web search | 1 week |
| P1 | Build hybrid retriever | 2 weeks |
| P1 | Implement research agent with multi-hop | 2 weeks |
| P2 | Report generation with citations | 1 week |

### Phase 7: Advanced Features (Weeks 31-36)

| Priority | Task | Effort |
|----------|------|--------|
| P2 | Workflow builder UI | 3 weeks |
| P2 | DSPy prompt optimization | 2 weeks |
| P3 | Multi-modal support | 2 weeks |
| P3 | Feedback & learning loop | 1 week |

---

## Part 13: Updated Technology Decision Matrix

### Core Infrastructure

| Technology | Category | Enterprise Value | Integration Effort | Priority | Aura Status |
|------------|----------|------------------|-------------------|----------|-------------|
| OpenTelemetry | Observability | Critical | Low | **P0** | ❌ Needed |
| Prometheus | Metrics | Critical | Low | **P0** | ❌ Needed |
| structlog | Logging | High | Low | **P0** | ❌ Needed |
| **Hatchet** | **Workflow Orchestration** | **Critical** | **Medium** | **P0** | ✅ Implemented |
| **Zitadel/Keycloak** | **OIDC/SSO** | **Critical** | **Medium** | **P0** | ✅ Zitadel |
| **PostgreSQL** | **Chat Persistence** | **High** | **Low** | **P0** | ✅ Implemented |

### Multi-Tenancy & Access Control

| Technology | Category | Enterprise Value | Integration Effort | Priority | Aura Status |
|------------|----------|------------------|-------------------|----------|-------------|
| **Multi-tenancy** | **Physical Isolation** | **Critical** | **Medium** | **P0** | ✅ Implemented |
| **OpenFGA** | **Fine-grained AuthZ** | **Critical** | **Medium** | **P0** | ✅ Implemented |
| GPTCache | Semantic Caching | High | Medium | **P1** | ❌ Needed |

### LLM & Embeddings

| Technology | Category | Enterprise Value | Integration Effort | Priority | Aura Status |
|------------|----------|------------------|-------------------|----------|-------------|
| **LiteLLM** | **LLM Abstraction** | **High** | **Low** | **P0** | ✅ Implemented |
| **Reranking (BGE/Cohere)** | **Retrieval Quality** | **High** | **Low** | **P0** | ✅ Implemented |
| **Hybrid Embedding** | **Cost-Performance** | **High** | **Low** | **P1** | ✅ Implemented |
| DSPy | Prompt Optimization | Medium | Medium | **P2** | ❌ Needed |

### Document Processing

| Technology | Category | Enterprise Value | Integration Effort | Priority | License |
|------------|----------|------------------|-------------------|----------|---------|
| **Docling** | **Document Parsing** | **High** | **Low** | **P1** | MIT ✅ |
| MinerU | PDF Processing | High | Medium | **P2** | AGPL-3.0 ⚠️ |
| PaddleOCR | Heavy OCR | High | Medium | **P2** | Apache-2.0 ✅ |

### Agents & Research

| Technology | Category | Enterprise Value | Integration Effort | Priority | Aura Status |
|------------|----------|------------------|-------------------|----------|-------------|
| **LangGraph** | **Agent Framework** | **High** | **Medium** | **P1** | ❌ Needed |
| **Tavily** | **Web Search** | **High** | **Low** | **P1** | ❌ Needed |

### Connectors & Ingestion

| Technology | Category | Enterprise Value | Integration Effort | Priority | Aura Status |
|------------|----------|------------------|-------------------|----------|-------------|
| **Connector SDK** | **Integrations** | **High** | **Medium** | **P1** | ✅ SharePoint, GDrive |
| **Differential Sync** | **Change Detection** | **Critical** | **Medium** | **P0** | ✅ Implemented |
| LangExtract | Extraction | Low | Medium | **P3** | ❌ Optional |

---

## Part 14: Final Target Architecture

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              API GATEWAY                                         │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│  │ Rate Limit  │  │ Auth (JWT)  │  │ Correlation │  │ Versioning  │            │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                         WORKFLOW ORCHESTRATION (Hatchet)                         │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐                  │
│  │  Ingestion      │  │  Query          │  │  Research       │                  │
│  │  Workflows      │  │  Workflows      │  │  Workflows      │                  │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘                  │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           AGENT LAYER (LangGraph)                                │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐                  │
│  │  Query Agent    │  │  Research Agent │  │  HITL Approval  │                  │
│  │  (DSPy-optimized)│  │ (Multi-hop)    │  │  Gates          │                  │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘                  │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           CONNECTOR LAYER                                        │
│  ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐ ┌─────────┐       │
│  │SharePoint│ │Confluence│ │Slack   │ │GitHub  │ │S3      │ │Salesforce│       │
│  └─────────┘ └─────────┘ └─────────┘ └─────────┘ └─────────┘ └─────────┘       │
│  ┌──────────────────────────────────────────────────────────────────────────┐   │
│  │                         Web Search (Tavily)                              │   │
│  └──────────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                           LightRAG CORE                                          │
│  ┌─────────────────┐  ┌─────────────────┐  ┌─────────────────┐                  │
│  │  DSPy Modules   │  │ Semantic Cache  │  │  Hybrid         │                  │
│  │  (Optimized)    │  │  (GPTCache)     │  │  Retriever      │                  │
│  └─────────────────┘  └─────────────────┘  └─────────────────┘                  │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                          STORAGE LAYER                                           │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│  │ Graph DB    │  │ Vector DB   │  │ KV Store    │  │ Cache (Redis)│            │
│  │ (Neo4j)     │  │ (Qdrant)    │  │ (PostgreSQL)│  │             │            │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────────────────────┘
                                        │
┌─────────────────────────────────────────────────────────────────────────────────┐
│                        CROSS-CUTTING CONCERNS                                    │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│  │ OpenFGA     │  │ OpenTelemetry│  │ Prometheus  │  │ Secrets     │            │
│  │ (AuthZ)     │  │ (Tracing)   │  │ (Metrics)   │  │ (Vault)     │            │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘            │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐            │
│  │ Cost        │  │ Feedback    │  │ A/B Testing │  │ Audit       │            │
│  │ Tracking    │  │ Loop        │  │ Framework   │  │ Logs        │            │
│  └─────────────┘  └─────────────┘  └─────────────┘  └─────────────┘            │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## Appendix D: Updated Dependencies

```toml
# pyproject.toml additions

[project.dependencies]
# Observability
opentelemetry-api = ">=1.20.0"
opentelemetry-sdk = ">=1.20.0"
opentelemetry-instrumentation-fastapi = ">=0.41b0"
opentelemetry-exporter-otlp = ">=1.20.0"
prometheus-client = ">=0.19.0"
structlog = ">=23.0.0"

# Workflow Orchestration
hatchet-sdk = ">=0.1.0"

# Agent Framework
langgraph = ">=0.2.0"
langchain-core = ">=0.3.0"

# Caching
gptcache = ">=0.1.0"

# Prompt optimization
dspy-ai = ">=2.5.0"

# Access control
openfga-sdk = ">=0.3.0"

# Web search
tavily-python = ">=0.3.0"

# Optional extraction
langextract = ">=0.1.0"

# Configuration
pydantic-settings = ">=2.0.0"

# Dependency injection
dependency-injector = ">=4.0.0"

# Web scraping
trafilatura = ">=1.6.0"
newspaper3k = ">=0.2.8"

[project.optional-dependencies]
connectors = [
    "sharepoint-sdk>=1.0.0",
    "atlassian-python-api>=3.0.0",
    "slack-sdk>=3.0.0",
    "PyGithub>=2.0.0",
    "boto3>=1.0.0",
]
```

---

## Appendix E: Updated File Structure - Target

```
lightrag/
├── __init__.py
├── lightrag.py                 # Simplified orchestrator
├── base.py                     # Base interfaces
├── config/                     # Hierarchical config
│   ├── __init__.py
│   ├── llm.py
│   ├── storage.py
│   └── observability.py
├── observability/              # Observability
│   ├── __init__.py
│   ├── tracing.py              # OpenTelemetry setup
│   ├── metrics.py              # Prometheus metrics
│   └── logging.py              # structlog config
├── auth/                       # Authorization
│   ├── __init__.py
│   ├── openfga_client.py
│   └── middleware.py
├── cache/                      # Caching
│   ├── __init__.py
│   ├── semantic_cache.py       # GPTCache integration
│   └── query_cache.py
├── dspy/                       # DSPy integration
│   ├── __init__.py
│   ├── signatures.py
│   ├── modules.py
│   └── metrics.py
├── workflows/                  # NEW: Hatchet workflows
│   ├── __init__.py
│   ├── ingestion.py            # Document ingestion pipeline
│   ├── query.py                # Query processing pipeline
│   └── research.py             # Deep research pipeline
├── agents/                     # NEW: LangGraph agents
│   ├── __init__.py
│   ├── query_agent.py          # Query agent
│   ├── research_agent.py       # Research agent
│   ├── hitl.py                 # Human-in-the-loop nodes
│   └── tools/                  # Agent tools
│       ├── __init__.py
│       ├── kg_search.py
│       ├── web_search.py
│       └── document_tools.py
├── connectors/                 # NEW: Connector ecosystem
│   ├── base/
│   │   ├── __init__.py
│   │   ├── source.py
│   │   └── protocol.py
│   ├── sources/
│   │   ├── sharepoint/
│   │   ├── confluence/
│   │   ├── slack/
│   │   ├── github/
│   │   ├── s3/
│   │   └── filesystem/
│   ├── transforms/
│   │   ├── chunker.py
│   │   └── metadata.py
│   └── registry/
│       └── connector_registry.py
├── research/                   # NEW: DeepResearch
│   ├── __init__.py
│   ├── hybrid_retriever.py
│   ├── web_providers/
│   │   ├── __init__.py
│   │   ├── tavily.py
│   │   └── serper.py
│   ├── report_generator.py
│   └── multi_hop.py
├── operations/
│   ├── extraction.py           # Refactored with DSPy
│   ├── query.py
│   └── merge.py
├── kg/
│   └── ...                     # Storage implementations
├── llm/
│   └── ...                     # LLM bindings
└── api/
    ├── lightrag_server.py
    ├── middleware/
    │   ├── correlation.py
    │   ├── rate_limit.py
    │   └── cost_tracking.py
    └── routers/
        ├── document_routes.py
        ├── query_routes.py
        ├── research_routes.py    # NEW
        └── workflow_routes.py    # NEW
```

---

*Report generated for LightRAG enterprise re-architecture evaluation*
*Last updated: February 2026*
