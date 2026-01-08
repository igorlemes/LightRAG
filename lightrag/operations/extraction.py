"""
Entity Extraction Operations for LightRAG

This module contains functions for extracting entities and relationships
from text chunks using LLM-based extraction.
"""

from __future__ import annotations

import asyncio
from typing import Any

from lightrag.base import BaseKVStorage, TextChunkSchema
from lightrag.constants import DEFAULT_ENTITY_TYPES, DEFAULT_SUMMARY_LANGUAGE
from lightrag.exceptions import PipelineCancelledException
from lightrag.operations.parsing import (
    process_extraction_result_structured,
)
from lightrag.prompt import PROMPTS
from lightrag.types import EntityExtractionResult
from lightrag.utils import (
    create_prefixed_exception,
    logger,
    pack_user_ass_to_openai_messages,
    update_chunk_cache_list,
    use_llm_func_with_cache,
)


async def extract_entities(
    chunks: dict[str, TextChunkSchema],
    global_config: dict[str, str],
    pipeline_status: dict = None,
    pipeline_status_lock=None,
    llm_response_cache: BaseKVStorage | None = None,
    text_chunks_storage: BaseKVStorage | None = None,
    parsing_log_storage: BaseKVStorage | None = None,
) -> list:
    """
    Extract entities and relationships from text chunks using LLM.
    
    This function orchestrates the extraction process:
    1. Prepares prompts for entity extraction
    2. Processes chunks with LLM (with optional gleaning)
    3. Parses structured JSON responses
    4. Returns extracted entities and relationships
    
    Args:
        chunks: Dictionary of chunk_id -> TextChunkSchema
        global_config: Global configuration dictionary
        pipeline_status: Optional status tracking dict
        pipeline_status_lock: Optional async lock for status
        llm_response_cache: Optional cache for LLM responses
        text_chunks_storage: Optional storage for chunk data
        parsing_log_storage: Optional storage for parsing error logs
        
    Returns:
        List of (maybe_nodes, maybe_edges) tuples from each chunk
    """
    # Check for cancellation at the start of entity extraction
    if pipeline_status is not None and pipeline_status_lock is not None:
        async with pipeline_status_lock:
            if pipeline_status.get("cancellation_requested", False):
                raise PipelineCancelledException(
                    "User cancelled during entity extraction"
                )

    use_llm_func: callable = global_config["llm_model_func"]
    entity_extract_max_gleaning = global_config["entity_extract_max_gleaning"]

    ordered_chunks = list(chunks.items())
    # add language and example number params to prompt
    language = global_config["addon_params"].get("language", DEFAULT_SUMMARY_LANGUAGE)
    entity_types = global_config["addon_params"].get(
        "entity_types", DEFAULT_ENTITY_TYPES
    )

    examples = "\n".join(PROMPTS["entity_extraction_json_examples"])

    context_base = dict(
        tuple_delimiter=PROMPTS["DEFAULT_TUPLE_DELIMITER"],
        completion_delimiter=PROMPTS["DEFAULT_COMPLETION_DELIMITER"],
        entity_types=",".join(entity_types),
        examples=examples,
        language=language,
    )

    processed_chunks = 0
    total_chunks = len(ordered_chunks)

    async def _process_single_content(chunk_key_dp: tuple[str, TextChunkSchema]):
        """Process a single chunk"""
        nonlocal processed_chunks
        chunk_key = chunk_key_dp[0]
        chunk_dp = chunk_key_dp[1]
        content = chunk_dp["content"]
        file_path = chunk_dp.get("file_path", "unknown_source")
        access_control_tags = chunk_dp.get("access_control_tags", [])

        cache_keys_collector = []
        
        # Format prompts
        entity_extraction_system_prompt = PROMPTS[
            "entity_extraction_json_system_prompt"
        ].format(**context_base)
        entity_extraction_user_prompt = PROMPTS[
            "entity_extraction_json_user_prompt"
        ].format(**{**context_base, "input_text": content})
        entity_continue_extraction_user_prompt = PROMPTS[
            "entity_continue_extraction_json_user_prompt"
        ].format(**{**context_base, "input_text": content})

        # Initial extraction
        final_result, timestamp = await use_llm_func_with_cache(
            entity_extraction_user_prompt,
            use_llm_func,
            system_prompt=entity_extraction_system_prompt,
            llm_response_cache=llm_response_cache,
            cache_type="extract",
            chunk_id=chunk_key,
            cache_keys_collector=cache_keys_collector,
            response_schema=EntityExtractionResult,
        )
        logger.info(f"Final Result:\n{final_result}")

        history = pack_user_ass_to_openai_messages(
            entity_extraction_user_prompt, final_result
        )

        # Process initial extraction
        maybe_nodes, maybe_edges = await process_extraction_result_structured(
            final_result,
            chunk_key,
            timestamp,
            file_path,
            access_control_tags=access_control_tags,
            parsing_log_storage=parsing_log_storage,
        )

        # Gleaning phase
        if entity_extract_max_gleaning > 0:
            glean_result, timestamp = await use_llm_func_with_cache(
                entity_continue_extraction_user_prompt,
                use_llm_func,
                system_prompt=entity_extraction_system_prompt,
                llm_response_cache=llm_response_cache,
                history_messages=history,
                cache_type="extract",
                chunk_id=chunk_key,
                cache_keys_collector=cache_keys_collector,
                response_schema=EntityExtractionResult,
            )

            glean_nodes, glean_edges = await process_extraction_result_structured(
                glean_result,
                chunk_key,
                timestamp,
                file_path,
                access_control_tags=access_control_tags,
                parsing_log_storage=parsing_log_storage,
            )

            # Merge gleaning results - keep better descriptions
            for entity_name, glean_entities in glean_nodes.items():
                if entity_name in maybe_nodes:
                    original_desc_len = len(
                        maybe_nodes[entity_name][0].get("description", "") or ""
                    )
                    glean_desc_len = len(glean_entities[0].get("description", "") or "")
                    if glean_desc_len > original_desc_len:
                        maybe_nodes[entity_name] = list(glean_entities)
                else:
                    maybe_nodes[entity_name] = list(glean_entities)

            for edge_key, glean_edge_list in glean_edges.items():
                if edge_key in maybe_edges:
                    original_desc_len = len(
                        maybe_edges[edge_key][0].get("description", "") or ""
                    )
                    glean_desc_len = len(glean_edge_list[0].get("description", "") or "")
                    if glean_desc_len > original_desc_len:
                        maybe_edges[edge_key] = list(glean_edge_list)
                else:
                    maybe_edges[edge_key] = list(glean_edge_list)

        # Update chunk's llm_cache_list
        if cache_keys_collector and text_chunks_storage:
            await update_chunk_cache_list(
                chunk_key,
                text_chunks_storage,
                cache_keys_collector,
                "entity_extraction",
            )

        processed_chunks += 1
        entities_count = len(maybe_nodes)
        relations_count = len(maybe_edges)
        log_message = f"Chunk {processed_chunks} of {total_chunks} extracted {entities_count} Ent + {relations_count} Rel {chunk_key}"
        logger.info(log_message)
        
        if pipeline_status is not None:
            async with pipeline_status_lock:
                pipeline_status["latest_message"] = log_message
                pipeline_status["history_messages"].append(log_message)

        return maybe_nodes, maybe_edges

    # Process chunks with semaphore
    chunk_max_async = global_config.get("llm_model_max_async", 4)
    semaphore = asyncio.Semaphore(chunk_max_async)
    logger.info(
        f"[LightRAG extraction] Chunk processing with llm_model_max_async={chunk_max_async}"
    )

    async def _process_with_semaphore(chunk):
        async with semaphore:
            if pipeline_status is not None and pipeline_status_lock is not None:
                async with pipeline_status_lock:
                    if pipeline_status.get("cancellation_requested", False):
                        raise PipelineCancelledException(
                            "User cancelled during chunk processing"
                        )

            try:
                return await _process_single_content(chunk)
            except Exception as e:
                chunk_id = chunk[0]
                logger.error(f"Error processing chunk {chunk_id}: {e}")
                if pipeline_status is not None and pipeline_status_lock is not None:
                    async with pipeline_status_lock:
                        msg = f"Error chunk {chunk_id}: {e}"
                        pipeline_status["latest_message"] = msg
                        pipeline_status["history_messages"].append(msg)
                return ({}, {})

    tasks = [asyncio.create_task(_process_with_semaphore(c)) for c in ordered_chunks]
    done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)

    # Handle results and exceptions
    first_exception = None
    chunk_results = []

    for task in done:
        try:
            exception = task.exception()
            if exception is not None:
                if first_exception is None:
                    first_exception = exception
            else:
                chunk_results.append(task.result())
        except Exception as e:
            if first_exception is None:
                first_exception = e

    if first_exception is not None:
        for pending_task in pending:
            pending_task.cancel()
        if pending:
            await asyncio.wait(pending)
        progress_prefix = f"C[{processed_chunks + 1}/{total_chunks}]"
        prefixed_exception = create_prefixed_exception(first_exception, progress_prefix)
        raise prefixed_exception from first_exception

    return chunk_results
