"""
Parsing Operations for LightRAG

This module contains functions for parsing LLM responses and extracting
entities and relationships from the extraction results.
"""

from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from typing import Any

import json_repair

from lightrag.base import BaseKVStorage
from lightrag.constants import DEFAULT_ENTITY_NAME_MAX_LENGTH
from lightrag.operations.chunking import _truncate_entity_identifier
from lightrag.types import EntityExtractionResult
from lightrag.utils import (
    fix_tuple_delimiter_corruption,
    logger,
    sanitize_and_normalize_extracted_text,
    split_string_by_multi_markers,
)


async def log_parsing_error(
    parsing_log_storage: BaseKVStorage | None,
    chunk_key: str,
    raw_response: str,
    error_message: str,
    error_type: str = "json_parse_error",
) -> None:
    """
    Log parsing errors to Redis for permanent auditing.

    Args:
        parsing_log_storage: Redis storage for parsing logs
        chunk_key: The chunk ID that failed parsing
        raw_response: The raw LLM response that couldn't be parsed
        error_message: The error message/traceback
        error_type: Type of error (json_parse_error, validation_error, etc.)
    """
    if parsing_log_storage is None:
        return

    log_entry = {
        "chunk_key": chunk_key,
        "error_type": error_type,
        "error_message": error_message,
        "raw_response": raw_response[:5000],  # Truncate to 5KB to avoid huge logs
        "raw_response_length": len(raw_response),
        "timestamp": int(time.time()),
    }

    # Store with key pattern: parsing_error:{chunk_key}:{timestamp}
    log_key = f"parsing_error:{chunk_key}:{log_entry['timestamp']}"

    try:
        await parsing_log_storage.upsert({log_key: json.dumps(log_entry)})
        logger.warning(
            f"Logged parsing error for {chunk_key} (type: {error_type}): {error_message[:200]}"
        )
    except Exception as e:
        logger.error(f"Failed to log parsing error to storage: {e}")


def robust_parse_json_from_llm(
    response_text: str,
    chunk_key: str = "unknown",
) -> dict | None:
    """
    Robustly parse JSON from LLM response with multiple fallback strategies.

    This function handles common LLM output issues:
    - Markdown code fences (```json ... ```)
    - Extra text before/after JSON
    - Malformed JSON (uses json_repair)
    - Returns literal strings like "entities"

    Args:
        response_text: Raw LLM response text
        chunk_key: Chunk identifier for logging

    Returns:
        Parsed dict or None if parsing failed

    Raises:
        ValueError with detailed message if parsing fails
    """
    logger.debug(f"C[{chunk_key}]: Parsing LLM response (length={len(response_text)})")

    # Quick validation: if response is just a single quoted string like '"entities"',
    # it's invalid
    stripped = response_text.strip()
    if stripped.startswith('"') and stripped.endswith('"') and stripped.count('"') == 2:
        error_msg = f"LLM returned a single quoted string: {stripped[:100]}"
        logger.error(f"C[{chunk_key}]: {error_msg}")
        raise ValueError(error_msg)

    # Strategy 1: Try direct JSON parse
    try:
        data = json.loads(response_text)
        logger.debug(f"C[{chunk_key}]: Direct JSON parse succeeded")
        return data
    except json.JSONDecodeError as e1:
        logger.debug(f"C[{chunk_key}]: Direct parse failed: {e1}")

    # Strategy 2: Try to extract JSON from markdown code fence
    code_fence_patterns = [
        r"```(?:json)?\s*(\{[\s\S]*?\})\s*```",  # ```json {...} ```
        r"```(?:json)?\s*(\[[\s\S]*?\])\s*```",  # ```json [...] ```
    ]

    for pattern in code_fence_patterns:
        match = re.search(pattern, response_text, re.IGNORECASE)
        if match:
            candidate = match.group(1)
            try:
                data = json.loads(candidate)
                logger.debug(f"C[{chunk_key}]: Code fence extraction succeeded")
                return data
            except json.JSONDecodeError:
                logger.debug(f"C[{chunk_key}]: Code fence candidate invalid")

    # Strategy 3: Find first { ... } block
    brace_match = re.search(r"(\{[\s\S]*\})", response_text)
    if brace_match:
        candidate = brace_match.group(1)
        try:
            data = json.loads(candidate)
            logger.debug(f"C[{chunk_key}]: Brace extraction succeeded")
            return data
        except json.JSONDecodeError:
            logger.debug(f"C[{chunk_key}]: Brace candidate invalid")

    # Strategy 4: Use json_repair as final fallback
    try:
        data = json_repair.loads(response_text)
        logger.debug(f"C[{chunk_key}]: json_repair succeeded")
        return data
    except Exception as e4:
        error_msg = (
            f"All JSON parsing strategies failed. "
            f"Response preview: {response_text[:500]}... "
            f"Last error: {str(e4)}"
        )
        logger.error(f"C[{chunk_key}]: {error_msg}")
        raise ValueError(error_msg)


async def process_extraction_result_structured(
    result: str,
    chunk_key: str,
    timestamp: int,
    file_path: str = "unknown_source",
    access_control_tags: list[str] | None = None,
    parsing_log_storage: BaseKVStorage | None = None,
) -> tuple[dict, dict]:
    """
    Process structured JSON extraction result with robust parsing and logging.

    This replaces the delimiter-based process_extraction_result function
    with proper JSON schema validation and defensive error handling.

    Args:
        result: Raw LLM response text (JSON string)
        chunk_key: Chunk identifier for logging
        timestamp: Unix timestamp for created_at field
        file_path: Source file path
        access_control_tags: ACL tags for the chunk
        parsing_log_storage: Redis storage for logging parsing errors
        
    Returns:
        Tuple of (entities_dict, relationships_dict)
    """
    if access_control_tags is None:
        access_control_tags = []

    maybe_nodes = defaultdict(list)
    maybe_edges = defaultdict(list)

    try:
        # Use robust parser with multiple fallback strategies
        data = robust_parse_json_from_llm(result, chunk_key)
        if data is None:
            raise ValueError("Robust parser returned None")

        # Validate against schema
        extraction = EntityExtractionResult.model_validate(data)

        # Process entities
        for entity in extraction.entities:
            entity_name = _truncate_entity_identifier(
                entity.entity_name,
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Entity name",
            )

            entity_data = {
                "entity_name": entity_name,
                "entity_type": entity.entity_type,
                "description": entity.entity_description,
                "source_id": chunk_key,
                "file_path": file_path,
                "access_control_tags": access_control_tags,
                "created_at": timestamp,
            }
            maybe_nodes[entity_name].append(entity_data)

        # Process relationships
        for rel in extraction.relationships:
            src_id = _truncate_entity_identifier(
                rel.source_entity,
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Relation entity",
            )
            tgt_id = _truncate_entity_identifier(
                rel.target_entity,
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Relation entity",
            )

            relationship_data = {
                "src_id": src_id,
                "tgt_id": tgt_id,
                "keywords": rel.relationship_keywords,
                "description": rel.relationship_description,
                "source_id": chunk_key,
                "file_path": file_path,
                "access_control_tags": access_control_tags,
                "created_at": timestamp,
                "weight": 1.0,
            }
            maybe_edges[(src_id, tgt_id)].append(relationship_data)

    except ValueError as ve:
        # JSON parsing failed - log to Redis for auditing
        error_msg = f"JSON parsing failed: {str(ve)}"
        logger.error(f"{chunk_key}: {error_msg}")

        await log_parsing_error(
            parsing_log_storage=parsing_log_storage,
            chunk_key=chunk_key,
            raw_response=result,
            error_message=error_msg,
            error_type="json_parse_error",
        )
        return dict(), dict()

    except Exception as e:
        # Schema validation or other errors - log to Redis
        error_msg = f"Extraction processing failed: {type(e).__name__}: {str(e)}"
        logger.error(f"{chunk_key}: {error_msg}")

        await log_parsing_error(
            parsing_log_storage=parsing_log_storage,
            chunk_key=chunk_key,
            raw_response=result,
            error_message=error_msg,
            error_type="validation_error"
            if "validation" in str(e).lower()
            else "processing_error",
        )
        return dict(), dict()

    return dict(maybe_nodes), dict(maybe_edges)


async def handle_single_entity_extraction(
    record_attributes: list[str],
    chunk_key: str,
    timestamp: int,
    file_path: str = "unknown_source",
    access_control_tags: list[str] = None,
) -> dict | None:
    """
    Parse a single entity from delimiter-based record attributes.
    
    Args:
        record_attributes: List of fields from delimiter split
        chunk_key: Chunk identifier for logging
        timestamp: Unix timestamp
        file_path: Source file path
        access_control_tags: ACL tags
        
    Returns:
        Entity dict or None if parsing failed
    """
    if access_control_tags is None:
        access_control_tags = []

    if len(record_attributes) != 4 or "entity" not in record_attributes[0]:
        if len(record_attributes) > 1 and "entity" in record_attributes[0]:
            logger.warning(
                f"{chunk_key}: LLM output format error; found {len(record_attributes)}/4 fields on ENTITY `{record_attributes[1]}` @ `{record_attributes[2] if len(record_attributes) > 2 else 'N/A'}`"
            )
            logger.debug(record_attributes)
        return None

    try:
        entity_name = sanitize_and_normalize_extracted_text(
            record_attributes[1], remove_inner_quotes=True
        )

        # Validate entity name after all cleaning steps
        if not entity_name or not entity_name.strip():
            logger.info(
                f"Empty entity name found after sanitization. Original: '{record_attributes[1]}'"
            )
            return None

        # Process entity type with same cleaning pipeline
        entity_type = sanitize_and_normalize_extracted_text(
            record_attributes[2], remove_inner_quotes=True
        )

        if not entity_type.strip() or any(
            char in entity_type for char in ["'", "(", ")", "<", ">", "|", "/", "\\"]
        ):
            logger.warning(
                f"Entity extraction error: invalid entity type in: {record_attributes}"
            )
            return None

        # Remove spaces and convert to lowercase
        entity_type = entity_type.replace(" ", "").lower()

        # Process entity description with same cleaning pipeline
        entity_description = sanitize_and_normalize_extracted_text(record_attributes[3])

        if not entity_description.strip():
            logger.warning(
                f"Entity extraction error: empty description for entity '{entity_name}' of type '{entity_type}'"
            )
            return None

        return dict(
            entity_name=entity_name,
            entity_type=entity_type,
            description=entity_description,
            source_id=chunk_key,
            file_path=file_path,
            access_control_tags=access_control_tags,
            timestamp=timestamp,
        )

    except ValueError as e:
        logger.error(
            f"Entity extraction failed due to encoding issues in chunk {chunk_key}: {e}"
        )
        return None
    except Exception as e:
        logger.error(
            f"Entity extraction failed with unexpected error in chunk {chunk_key}: {e}"
        )
        return None


async def handle_single_relationship_extraction(
    record_attributes: list[str],
    chunk_key: str,
    timestamp: int,
    file_path: str = "unknown_source",
    access_control_tags: list[str] = None,
) -> dict | None:
    """
    Parse a single relationship from delimiter-based record attributes.
    
    Args:
        record_attributes: List of fields from delimiter split
        chunk_key: Chunk identifier for logging
        timestamp: Unix timestamp
        file_path: Source file path
        access_control_tags: ACL tags
        
    Returns:
        Relationship dict or None if parsing failed
    """
    if access_control_tags is None:
        access_control_tags = []

    if (
        len(record_attributes) != 5 or "relation" not in record_attributes[0]
    ):  # treat "relationship" and "relation" interchangeable
        if len(record_attributes) > 1 and "relation" in record_attributes[0]:
            logger.warning(
                f"{chunk_key}: LLM output format error; found {len(record_attributes)}/5 fields on RELATION `{record_attributes[1]}`~`{record_attributes[2] if len(record_attributes) > 2 else 'N/A'}`"
            )
            logger.debug(record_attributes)
        return None

    try:
        source = sanitize_and_normalize_extracted_text(
            record_attributes[1], remove_inner_quotes=True
        )
        target = sanitize_and_normalize_extracted_text(
            record_attributes[2], remove_inner_quotes=True
        )
        edge_description = sanitize_and_normalize_extracted_text(record_attributes[3])
        edge_keywords = sanitize_and_normalize_extracted_text(record_attributes[4])

        if not source or not target or not edge_description:
            logger.info(
                f"Empty source, target or description found in relationship extraction. Record: {record_attributes}"
            )
            return None

        return dict(
            src_id=source,
            tgt_id=target,
            description=edge_description,
            keywords=edge_keywords,
            source_id=chunk_key,
            file_path=file_path,
            access_control_tags=access_control_tags,
            timestamp=timestamp,
        )

    except ValueError as e:
        logger.error(
            f"Relationship extraction failed due to encoding issues in chunk {chunk_key}: {e}"
        )
        return None
    except Exception as e:
        logger.error(
            f"Relationship extraction failed with unexpected error in chunk {chunk_key}: {e}"
        )
        return None


async def process_extraction_result(
    result: str,
    chunk_key: str,
    timestamp: int,
    file_path: str = "unknown_source",
    access_control_tags: list[str] = None,
    tuple_delimiter: str = "<|#|>",
    completion_delimiter: str = "<|COMPLETE|>",
) -> tuple[dict, dict]:
    """
    Process a single extraction result using delimiter-based parsing.
    
    Args:
        result: The extraction result to process
        chunk_key: The chunk key for source tracking
        timestamp: Unix timestamp
        file_path: The file path for citation
        access_control_tags: The access control tags for permissions
        tuple_delimiter: Delimiter for tuple fields
        completion_delimiter: Delimiter for completion
        
    Returns:
        tuple: (nodes_dict, edges_dict) containing the extracted entities and relationships
    """
    maybe_nodes = defaultdict(list)
    maybe_edges = defaultdict(list)

    if access_control_tags is None:
        access_control_tags = []

    if completion_delimiter not in result:
        logger.warning(
            f"{chunk_key}: Complete delimiter can not be found in extraction result"
        )

    # Split LLL output result to records by "\n"
    records = split_string_by_multi_markers(
        result,
        ["\n", completion_delimiter, completion_delimiter.lower()],
    )

    # Fix LLM output format error which use tuple_delimiter to separate record instead of "\n"
    fixed_records = []
    for record in records:
        record = record.strip()
        if record is None:
            continue
        entity_records = split_string_by_multi_markers(
            record, [f"{tuple_delimiter}entity{tuple_delimiter}"]
        )
        for entity_record in entity_records:
            if not entity_record.startswith("entity") and not entity_record.startswith(
                "relation"
            ):
                entity_record = f"entity<|{entity_record}"
            entity_relation_records = split_string_by_multi_markers(
                # treat "relationship" and "relation" interchangeable
                entity_record,
                [
                    f"{tuple_delimiter}relationship{tuple_delimiter}",
                    f"{tuple_delimiter}relation{tuple_delimiter}",
                ],
            )
            for entity_relation_record in entity_relation_records:
                if not entity_relation_record.startswith(
                    "entity"
                ) and not entity_relation_record.startswith("relation"):
                    entity_relation_record = (
                        f"relation{tuple_delimiter}{entity_relation_record}"
                    )
                fixed_records = fixed_records + [entity_relation_record]

    if len(fixed_records) != len(records):
        logger.warning(
            f"{chunk_key}: LLM output format error; find LLM use {tuple_delimiter} as record separators instead new-line"
        )

    for record in fixed_records:
        record = record.strip()
        if record is None:
            continue

        # Fix various forms of tuple_delimiter corruption from the LLM output
        delimiter_core = tuple_delimiter[2:-2]  # Extract "#" from "<|#|>"
        record = fix_tuple_delimiter_corruption(record, delimiter_core, tuple_delimiter)
        if delimiter_core != delimiter_core.lower():
            # change delimiter_core to lower case, and fix again
            delimiter_core = delimiter_core.lower()
            record = fix_tuple_delimiter_corruption(
                record, delimiter_core, tuple_delimiter
            )

        record_attributes = split_string_by_multi_markers(record, [tuple_delimiter])

        # Try to parse as entity
        entity_data = await handle_single_entity_extraction(
            record_attributes, chunk_key, timestamp, file_path, access_control_tags
        )
        if entity_data is not None:
            truncated_name = _truncate_entity_identifier(
                entity_data["entity_name"],
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Entity name",
            )
            entity_data["entity_name"] = truncated_name
            maybe_nodes[truncated_name].append(entity_data)
            continue

        # Try to parse as relationship
        relationship_data = await handle_single_relationship_extraction(
            record_attributes, chunk_key, timestamp, file_path, access_control_tags
        )
        if relationship_data is not None:
            truncated_source = _truncate_entity_identifier(
                relationship_data["src_id"],
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Relation entity",
            )
            truncated_target = _truncate_entity_identifier(
                relationship_data["tgt_id"],
                DEFAULT_ENTITY_NAME_MAX_LENGTH,
                chunk_key,
                "Relation entity",
            )
            relationship_data["src_id"] = truncated_source
            relationship_data["tgt_id"] = truncated_target
            maybe_edges[(truncated_source, truncated_target)].append(relationship_data)

    return dict(maybe_nodes), dict(maybe_edges)


# Backward compatibility aliases (used by rebuild.py and other modules)
_log_parsing_error = log_parsing_error
_robust_parse_json_from_llm = robust_parse_json_from_llm
_process_extraction_result_structured = process_extraction_result_structured
_process_extraction_result = process_extraction_result
_handle_single_entity_extraction = handle_single_entity_extraction
_handle_single_relationship_extraction = handle_single_relationship_extraction