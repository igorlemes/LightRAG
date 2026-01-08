"""
Typed Configuration for LightRAG

This module provides typed configuration classes to replace the error-prone
dict[str, Any] pattern used throughout the codebase.
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Optional, List, Set

# Forward imports to avoid circular dependencies
from lightrag.utils import Tokenizer, EmbeddingFunc


@dataclass
class SummaryConfig:
    """Configuration for entity/relation summary operations."""
    
    context_size: int = 4096
    """Maximum tokens allowed in summary context."""
    
    max_tokens: int = 500
    """Maximum tokens for generated summary."""
    
    length_recommended: int = 200
    """Recommended length for summaries."""
    
    force_llm_on_merge: int = 5
    """Number of descriptions before forcing LLM summary."""


@dataclass
class ChunkingConfig:
    """Configuration for text chunking operations."""
    
    chunk_token_size: int = 1200
    """Maximum tokens per chunk."""
    
    chunk_overlap_token_size: int = 100
    """Overlapping tokens between chunks."""
    
    split_by_character: Optional[str] = None
    """Optional character to split on."""
    
    split_by_character_only: bool = False
    """If True, only split on character, don't further chunk."""


@dataclass
class StorageLimitsConfig:
    """Configuration for storage limits."""
    
    max_source_ids_per_entity: int = 100
    """Maximum chunk IDs per entity."""
    
    max_source_ids_per_relation: int = 100
    """Maximum chunk IDs per relation."""
    
    max_file_paths: int = 10
    """Maximum file paths to store."""
    
    source_ids_limit_method: str = "KEEP"
    """Strategy for enforcing limits: KEEP or FIFO."""
    
    file_path_more_placeholder: str = "..."
    """Placeholder when paths are truncated."""


@dataclass
class EntityExtractionConfig:
    """Configuration for entity extraction operations."""
    
    max_gleaning: int = 1
    """Maximum extraction attempts for ambiguous content."""
    
    entity_types: List[str] = field(default_factory=lambda: [
        "organization", "person", "geo", "event", "concept"
    ])
    """Types of entities to extract."""
    
    entity_name_max_length: int = 256
    """Maximum length for entity names."""


@dataclass
class ConcurrencyConfig:
    """Configuration for concurrency controls."""
    
    llm_max_async: int = 4
    """Maximum concurrent LLM calls."""
    
    embedding_max_async: int = 8
    """Maximum concurrent embedding calls."""
    
    max_parallel_insert: int = 2
    """Maximum parallel document insertions."""


@dataclass
class LightRAGConfig:
    """
    Typed configuration for LightRAG operations.
    
    This replaces the error-prone `global_config: dict[str, Any]` pattern
    with proper type checking and IDE support.
    """
    
    # Core config
    workspace: str = "default"
    """Workspace/tenant identifier."""
    
    working_dir: str = "./rag_storage"
    """Directory for file storage."""
    
    # Tokenizer and functions
    tokenizer: Optional[Tokenizer] = None
    """Tokenizer instance for text processing."""
    
    llm_model_func: Optional[Callable] = None
    """LLM function for generation."""
    
    embedding_func: Optional[EmbeddingFunc] = None
    """Embedding function for vectorization."""
    
    embedding_token_limit: Optional[int] = None
    """Token limit for embedding model."""
    
    # Sub-configurations
    summary: SummaryConfig = field(default_factory=SummaryConfig)
    """Summary generation configuration."""
    
    chunking: ChunkingConfig = field(default_factory=ChunkingConfig)
    """Text chunking configuration."""
    
    storage_limits: StorageLimitsConfig = field(default_factory=StorageLimitsConfig)
    """Storage limits configuration."""
    
    extraction: EntityExtractionConfig = field(default_factory=EntityExtractionConfig)
    """Entity extraction configuration."""
    
    concurrency: ConcurrencyConfig = field(default_factory=ConcurrencyConfig)
    """Concurrency controls."""
    
    # Language settings
    language: str = "English"
    """Language for prompts and summaries."""
    
    # Add-on params for extensibility
    addon_params: dict = field(default_factory=dict)
    """Additional parameters for custom extensions."""
    
    @classmethod
    def from_dict(cls, d: dict) -> "LightRAGConfig":
        """
        Convert legacy dict config to typed config.
        
        This provides backward compatibility with existing code that uses
        dict-based configuration.
        
        Args:
            d: Dictionary configuration (global_config format)
            
        Returns:
            Typed LightRAGConfig instance
        """
        # Extract sub-configs
        summary = SummaryConfig(
            context_size=d.get("summary_context_size", 4096),
            max_tokens=d.get("summary_max_tokens", 500),
            length_recommended=d.get("summary_length_recommended", 200),
            force_llm_on_merge=d.get("force_llm_summary_on_merge", 5),
        )
        
        chunking = ChunkingConfig(
            chunk_token_size=d.get("chunk_token_size", 1200),
            chunk_overlap_token_size=d.get("chunk_overlap_token_size", 100),
        )
        
        storage_limits = StorageLimitsConfig(
            max_source_ids_per_entity=d.get("max_source_ids_per_entity", 100),
            max_source_ids_per_relation=d.get("max_source_ids_per_relation", 100),
            max_file_paths=d.get("max_file_paths", 10),
            source_ids_limit_method=d.get("source_ids_limit_method", "KEEP"),
            file_path_more_placeholder=d.get("file_path_more_placeholder", "..."),
        )
        
        extraction = EntityExtractionConfig(
            max_gleaning=d.get("entity_extract_max_gleaning", 1),
            entity_types=d.get("entity_types", ["organization", "person", "geo", "event", "concept"]),
        )
        
        concurrency = ConcurrencyConfig(
            llm_max_async=d.get("llm_model_max_async", 4),
            embedding_max_async=d.get("embedding_func_max_async", 8),
            max_parallel_insert=d.get("max_parallel_insert", 2),
        )
        
        # Extract addon_params
        addon = d.get("addon_params", {})
        if not isinstance(addon, dict):
            addon = {}
        
        return cls(
            workspace=d.get("workspace", "default"),
            working_dir=d.get("working_dir", "./rag_storage"),
            tokenizer=d.get("tokenizer"),
            llm_model_func=d.get("llm_model_func"),
            embedding_func=d.get("embedding_func"),
            embedding_token_limit=d.get("embedding_token_limit"),
            summary=summary,
            chunking=chunking,
            storage_limits=storage_limits,
            extraction=extraction,
            concurrency=concurrency,
            language=addon.get("language", d.get("language", "English")),
            addon_params=addon,
        )
    
    def to_dict(self) -> dict:
        """
        Convert typed config back to dict format.
        
        This provides backward compatibility with code that expects
        dict-based configuration.
        
        Returns:
            Dictionary in legacy global_config format
        """
        return {
            "workspace": self.workspace,
            "working_dir": self.working_dir,
            "tokenizer": self.tokenizer,
            "llm_model_func": self.llm_model_func,
            "embedding_func": self.embedding_func,
            "embedding_token_limit": self.embedding_token_limit,
            # Summary config
            "summary_context_size": self.summary.context_size,
            "summary_max_tokens": self.summary.max_tokens,
            "summary_length_recommended": self.summary.length_recommended,
            "force_llm_summary_on_merge": self.summary.force_llm_on_merge,
            # Chunking config
            "chunk_token_size": self.chunking.chunk_token_size,
            "chunk_overlap_token_size": self.chunking.chunk_overlap_token_size,
            # Storage limits
            "max_source_ids_per_entity": self.storage_limits.max_source_ids_per_entity,
            "max_source_ids_per_relation": self.storage_limits.max_source_ids_per_relation,
            "max_file_paths": self.storage_limits.max_file_paths,
            "source_ids_limit_method": self.storage_limits.source_ids_limit_method,
            "file_path_more_placeholder": self.storage_limits.file_path_more_placeholder,
            # Extraction config
            "entity_extract_max_gleaning": self.extraction.max_gleaning,
            "entity_types": self.extraction.entity_types,
            # Concurrency config
            "llm_model_max_async": self.concurrency.llm_max_async,
            "embedding_func_max_async": self.concurrency.embedding_max_async,
            "max_parallel_insert": self.concurrency.max_parallel_insert,
            # Language
            "language": self.language,
            # Addon params
            "addon_params": {
                "language": self.language,
                **self.addon_params,
            },
        }
