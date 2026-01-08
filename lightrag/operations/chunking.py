"""
Chunking Operations for LightRAG

This module contains text chunking utilities for splitting documents into
appropriately sized chunks for processing and embedding.
"""

from __future__ import annotations

from typing import Any

from lightrag.exceptions import ChunkTokenLimitExceededError
from lightrag.utils import Tokenizer, logger


def chunking_by_token_size(
    tokenizer: Tokenizer,
    content: str,
    split_by_character: str | None = None,
    split_by_character_only: bool = False,
    chunk_overlap_token_size: int = 100,
    chunk_token_size: int = 1200,
) -> list[dict[str, Any]]:
    """
    Split content into chunks based on token count.
    
    This function splits text into chunks that fit within the specified token limits,
    with optional overlapping between chunks for context preservation.
    
    Args:
        tokenizer: Tokenizer instance for encoding/decoding text
        content: The text content to chunk
        split_by_character: Optional character to split on first (e.g., "\\n")
        split_by_character_only: If True, only split on character without further chunking
        chunk_overlap_token_size: Number of overlapping tokens between chunks
        chunk_token_size: Maximum tokens per chunk
        
    Returns:
        List of chunk dictionaries with keys:
        - tokens: Number of tokens in the chunk
        - content: The chunk text content
        - chunk_order_index: Position of chunk in sequence
        
    Raises:
        ChunkTokenLimitExceededError: If split_by_character_only is True and a chunk exceeds limit
    """
    tokens = tokenizer.encode(content)
    results: list[dict[str, Any]] = []
    
    if split_by_character:
        raw_chunks = content.split(split_by_character)
        new_chunks = []
        
        if split_by_character_only:
            for chunk in raw_chunks:
                _tokens = tokenizer.encode(chunk)
                if len(_tokens) > chunk_token_size:
                    logger.warning(
                        "Chunk split_by_character exceeds token limit: len=%d limit=%d",
                        len(_tokens),
                        chunk_token_size,
                    )
                    raise ChunkTokenLimitExceededError(
                        chunk_tokens=len(_tokens),
                        chunk_token_limit=chunk_token_size,
                        chunk_preview=chunk[:120],
                    )
                new_chunks.append((len(_tokens), chunk))
        else:
            for chunk in raw_chunks:
                _tokens = tokenizer.encode(chunk)
                if len(_tokens) > chunk_token_size:
                    for start in range(
                        0, len(_tokens), chunk_token_size - chunk_overlap_token_size
                    ):
                        chunk_content = tokenizer.decode(
                            _tokens[start : start + chunk_token_size]
                        )
                        new_chunks.append(
                            (min(chunk_token_size, len(_tokens) - start), chunk_content)
                        )
                else:
                    new_chunks.append((len(_tokens), chunk))
                    
        for index, (_len, chunk) in enumerate(new_chunks):
            results.append(
                {
                    "tokens": _len,
                    "content": chunk.strip(),
                    "chunk_order_index": index,
                }
            )
    else:
        for index, start in enumerate(
            range(0, len(tokens), chunk_token_size - chunk_overlap_token_size)
        ):
            chunk_content = tokenizer.decode(tokens[start : start + chunk_token_size])
            results.append(
                {
                    "tokens": min(chunk_token_size, len(tokens) - start),
                    "content": chunk_content.strip(),
                    "chunk_order_index": index,
                }
            )
            
    return results


def _truncate_entity_identifier(
    identifier: str, limit: int, chunk_key: str, identifier_role: str
) -> str:
    """
    Truncate entity identifiers that exceed the configured length limit.
    
    Args:
        identifier: The entity identifier to potentially truncate
        limit: Maximum allowed length
        chunk_key: Key of the chunk being processed (for logging)
        identifier_role: Role of the identifier (for logging, e.g., "source" or "target")
        
    Returns:
        The truncated identifier if it exceeded the limit, otherwise the original
    """
    if len(identifier) <= limit:
        return identifier

    display_value = identifier[:limit]
    preview = identifier[:20]  # Show first 20 characters as preview
    logger.warning(
        "%s: %s len %d > %d chars (Name: '%s...')",
        chunk_key,
        identifier_role,
        len(identifier),
        limit,
        preview,
    )
    return display_value
