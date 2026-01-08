"""
LightRAG Operations - Backward Compatibility Layer

This file re-exports all functions from the operations submodules
for backward compatibility. New code should import directly from
lightrag.operations instead.
"""

from lightrag.operations.chunking import (
    chunking_by_token_size,
    _truncate_entity_identifier,
)

from lightrag.operations.summary import (
    _handle_entity_relation_summary,
    _summarize_descriptions,
)

from lightrag.operations.parsing import (
    _log_parsing_error,
    _robust_parse_json_from_llm,
    _process_extraction_result_structured,
    _process_extraction_result,
    _handle_single_entity_extraction,
    _handle_single_relationship_extraction,
)

from lightrag.operations.extraction import extract_entities

from lightrag.operations.merge import (
    merge_nodes_and_edges,
    _merge_nodes_then_upsert,
    _merge_edges_then_upsert,
)

from lightrag.operations.rebuild import (
    rebuild_knowledge_from_chunks,
    _get_cached_extraction_results,
    _rebuild_from_extraction_result,
    _rebuild_single_entity,
    _rebuild_single_relationship,
)

from lightrag.operations.query import (
    kg_query,
    get_keywords_from_query,
    extract_keywords_only,
    naive_query,
    _get_vector_context,
    _perform_kg_search,
    _apply_token_truncation,
    _merge_all_chunks,
    _build_context_str,
    _build_query_context,
    _get_node_data,
    _find_most_related_edges_from_entities,
    _find_related_text_unit_from_entities,
    _get_edge_data,
    _find_most_related_entities_from_relationships,
    _find_related_text_unit_from_relations,
)

from lightrag.utils import logger
logger.info("DEBUG: LightRAG operate.py loaded successfully again")

__all__ = [
    "chunking_by_token_size",
    "_truncate_entity_identifier",
    "_handle_entity_relation_summary",
    "_summarize_descriptions",
    "_log_parsing_error",
    "_robust_parse_json_from_llm",
    "_process_extraction_result_structured",
    "_process_extraction_result",
    "_handle_single_entity_extraction",
    "_handle_single_relationship_extraction",
    "extract_entities",
    "merge_nodes_and_edges",
    "_merge_nodes_then_upsert",
    "_merge_edges_then_upsert",
    "rebuild_knowledge_from_chunks",
    "_get_cached_extraction_results",
    "_rebuild_from_extraction_result",
    "_rebuild_single_entity",
    "_rebuild_single_relationship",
    "kg_query",
    "get_keywords_from_query",
    "extract_keywords_only",
    "naive_query",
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
]
