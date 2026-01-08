"""
LightRAG Operations Module

This module contains the core operations for LightRAG, split from the monolithic
operate.py for better maintainability and testability.

Submodules:
- chunking: Text chunking utilities
- summary: Entity/relation description summarization
- parsing: JSON parsing and extraction result processing
- extraction: Entity and relationship extraction from chunks
- merge: Knowledge graph merge operations
- query: Query execution and context building
- rebuild: Knowledge graph rebuilding from cache
"""

# Use lazy imports to avoid circular dependencies

def __getattr__(name):
    """Lazy import mechanism to avoid circular imports."""
    
    # Chunking functions
    if name in ("chunking_by_token_size", "_truncate_entity_identifier"):
        from lightrag.operations import chunking
        return getattr(chunking, name)
    
    # Summary functions
    if name in ("handle_entity_relation_summary", "summarize_descriptions",
                "_handle_entity_relation_summary", "_summarize_descriptions"):
        from lightrag.operations import summary
        return getattr(summary, name)
    
    # Parsing functions
    if name in ("log_parsing_error", "robust_parse_json_from_llm",
                "process_extraction_result_structured", "process_extraction_result",
                "handle_single_entity_extraction", "handle_single_relationship_extraction",
                "_log_parsing_error", "_robust_parse_json_from_llm",
                "_process_extraction_result_structured", "_process_extraction_result",
                "_handle_single_entity_extraction", "_handle_single_relationship_extraction"):
        from lightrag.operations import parsing
        return getattr(parsing, name)
    
    # Extraction functions  
    if name == "extract_entities":
        from lightrag.operations import extraction
        return extraction.extract_entities
    
    # Merge functions
    if name in ("merge_nodes_and_edges", "_merge_nodes_then_upsert", "_merge_edges_then_upsert"):
        from lightrag.operations import merge
        return getattr(merge, name)
    
    # Rebuild functions
    if name in ("rebuild_knowledge_from_chunks", "_get_cached_extraction_results",
                "_rebuild_from_extraction_result", "_rebuild_single_entity",
                "_rebuild_single_relationship"):
        from lightrag.operations import rebuild
        return getattr(rebuild, name)
    
    # Query functions
    if name in ("kg_query", "naive_query", "get_keywords_from_query", "extract_keywords_only",
                "_get_vector_context", "_perform_kg_search", "_apply_token_truncation",
                "_merge_all_chunks", "_build_context_str", "_build_query_context",
                "_get_node_data", "_find_most_related_edges_from_entities",
                "_find_related_text_unit_from_entities", "_get_edge_data",
                "_find_most_related_entities_from_relationships",
                "_find_related_text_unit_from_relations"):
        from lightrag.operations import query
        return getattr(query, name)
    
    raise AttributeError(f"module 'lightrag.operations' has no attribute '{name}'")


__all__ = [
    # Chunking
    "chunking_by_token_size",
    "_truncate_entity_identifier",
    # Summary
    "handle_entity_relation_summary",
    "summarize_descriptions",
    "_handle_entity_relation_summary",
    "_summarize_descriptions",
    # Parsing
    "log_parsing_error",
    "robust_parse_json_from_llm",
    "process_extraction_result_structured",
    "process_extraction_result",
    "handle_single_entity_extraction",
    "handle_single_relationship_extraction",
    "_log_parsing_error",
    "_robust_parse_json_from_llm",
    "_process_extraction_result_structured",
    "_process_extraction_result",
    "_handle_single_entity_extraction",
    "_handle_single_relationship_extraction",
    # Extraction
    "extract_entities",
    # Merge
    "merge_nodes_and_edges",
    "_merge_nodes_then_upsert",
    "_merge_edges_then_upsert",
    # Query
    "kg_query",
    "naive_query",
    "get_keywords_from_query",
    "extract_keywords_only",
    "_get_vector_context",
    "_perform_kg_search",
    "_apply_token_truncation",
    "_merge_all_chunks",
    "_build_context_str",
    "_build_query_context",
    "_get_node_data",
    "_find_most_related_edges_from_entities",
    "_find_related_text_unit_from_entities",
    "_get_edge_data",
    "_find_most_related_entities_from_relationships",
    "_find_related_text_unit_from_relations",
    # Rebuild
    "rebuild_knowledge_from_chunks",
    "_get_cached_extraction_results",
    "_rebuild_from_extraction_result",
    "_rebuild_single_entity",
    "_rebuild_single_relationship",
]
