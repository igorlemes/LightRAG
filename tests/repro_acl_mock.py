import asyncio
import os
import sys

from unittest.mock import MagicMock, AsyncMock
import unittest
# Mock dotenv before importing lightrag
sys.modules["dotenv"] = MagicMock()
sys.modules["dotenv"].load_dotenv = MagicMock()

import numpy as np

# Add the project root directory to the Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Mock neo4j module before import
sys.modules["neo4j"] = MagicMock()
sys.modules["neo4j.exceptions"] = MagicMock()

# Mock qdrant_client
sys.modules["qdrant_client"] = MagicMock()
sys.modules["qdrant_client.models"] = MagicMock()

# Mock tenacity to avoid import errors if missing
sys.modules["tenacity"] = MagicMock()
def mock_retry(*args, **kwargs):
    def decorator(f):
        return f
    return decorator
sys.modules["tenacity"].retry = mock_retry
sys.modules["tenacity"].stop_after_attempt = MagicMock()
sys.modules["tenacity"].wait_exponential = MagicMock()
sys.modules["tenacity"].retry_if_exception_type = MagicMock()

# Mock pipmaster to prevent auto-installation
sys.modules["pipmaster"] = MagicMock()
sys.modules["pipmaster"].is_installed.return_value = True


from lightrag.lightrag import LightRAG
# We can't import Neo4JStorage directly if it fails, so we might need to rely on mocking it completely
# from lightrag.kg.neo4j_impl import Neo4JStorage 
# Instead of importing Neo4JStorage, we can just use a dummy class for the spec

class MockNeo4JStorage:
    pass

from lightrag.kg.qdrant_impl import QdrantVectorDBStorage
from lightrag.utils import EmbeddingFunc

# Mock embedding function
async def mock_embedding_func(texts: list[str]) -> np.ndarray:
    return np.random.rand(len(texts), 384)

# Mock LLM function to return predictable entities/relations in JSON format
async def mock_llm_model_func(prompt, system_prompt=None, history_messages=[], **kwargs) -> str:
    return """
    {
        "entities": [
            {
                "entity_name": "TestEntity",
                "entity_type": "TestType",
                "entity_description": "Test Description",
                "importance_score": 10
            },
            {
                "entity_name": "RelatedEntity",
                "entity_type": "TestType",
                "entity_description": "Related Description",
                "importance_score": 10
            }
        ],
        "relationships": [
            {
                "source_entity": "TestEntity",
                "target_entity": "RelatedEntity",
                "relationship_keywords": ["test", "related"],
                "relationship_description": "relates_to",
                 "relationship_strength": 1.0
            }
        ]
    }
    """

async def run_test():
    print("Starting ACL Propagation Verification...")

    # 1. Create Mock Storages
    # We use AsyncMock for async methods
    mock_kg_storage = AsyncMock()
    mock_kg_storage.get_node.return_value = None # Simulate new node
    mock_kg_storage.has_edge.return_value = False # Simulate new edge
    # neo4j storage has index_done_callback?
    mock_kg_storage.index_done_callback = AsyncMock() 
    
    mock_vector_storage = MagicMock()
    mock_vector_storage.upsert = AsyncMock() 
    mock_vector_storage.index_done_callback = AsyncMock()

    
    # Patch LightRAG._get_storage_class to avoid import errors and abstract class errors
    with unittest.mock.patch('lightrag.lightrag.LightRAG._get_storage_class') as mock_get_cls:
        # Return a Mock Class that acts as the storage class
        MockStorageClass = MagicMock()
        # Ensure it doesn't fail abstract class instantiation checks if it were a real class
        # But since it's a MagicMock, it should be fine.
        # However, the previous error 'TypeError: Can't instantiate abstract class NetworkXStorage...' suggested
        # that maybe some real classes were being instantiated or specific checks were running.
        # Our patch 'lightrag.lightrag.LightRAG._get_storage_class' implementation below should return this MockStorageClass.
        
        MockStorageClass.return_value = AsyncMock() 
        mock_get_cls.return_value = MockStorageClass

        rag = LightRAG(
            working_dir="./repro_workdir",
            embedding_func=EmbeddingFunc(
                embedding_dim=384,
                max_token_size=8192,
                func=mock_embedding_func
            ),
            llm_model_func=mock_llm_model_func,
        )
    
    # Inject our mocks
    rag.key_string_value_json_storage_cls = MagicMock()
    rag.vector_db_storage_cls = MagicMock(return_value=mock_vector_storage)
    rag.graph_storage_cls = MagicMock(return_value=mock_kg_storage)
    
    # Manually overwrite the initialized storages
    rag.entities_vdb = mock_vector_storage
    rag.relationships_vdb = mock_vector_storage # Use same mock for simplicity
    rag.chunk_entity_relation_graph = mock_kg_storage
    
    # We also need to mock the KV storages to avoid file I/O or errors
    rag.full_docs = AsyncMock()
    rag.text_chunks = AsyncMock()
    rag.llm_response_cache = AsyncMock()
    # operate.py uses these. upsert method needs to be mocked.
    rag.full_docs.upsert = AsyncMock()
    rag.text_chunks.upsert = AsyncMock()
    rag.text_chunks.get_by_ids = AsyncMock(return_value=[])
    rag.llm_response_cache.upsert = AsyncMock()
    rag.llm_response_cache.get_by_ids = AsyncMock(return_value=[])
    rag.llm_response_cache.global_config = {"enable_llm_cache_for_entity_extract": False}
    
    # Mock chunks_vdb
    rag.chunks_vdb = mock_vector_storage
    
    # Storage for entities/relations lists
    rag.doc_status = AsyncMock()
    rag.doc_status.get_by_ids.return_value = {} # Return empty dict, not AsyncMock
    rag.doc_status.get_docs_by_status.return_value = {} # Return empty dict
    rag.doc_status.filter_keys.side_effect = lambda keys: keys # Return all keys as missing (new)
    
    # If filter_keys returns empty, it means no keys are missing (all exist).
    # To simulate "new" data, it should return the keys that are missing.
    rag.doc_status.filter_keys.side_effect = lambda keys: set(keys) 
    rag.full_docs.filter_keys.side_effect = lambda keys: set(keys)
    rag.text_chunks.filter_keys.side_effect = lambda keys: set(keys)
    
    # Mocking get_docs_by_status to return a pending doc
    mock_status_doc = MagicMock()
    mock_status_doc.file_path = "mock_file.txt"
    mock_status_doc.content_length = 100
    
    def side_effect_get_docs_by_status(status):
        # We need to import DocStatus enum or just check value
        if str(status) == "DocStatus.PENDING":
             return {"mock_doc_id": mock_status_doc}
        return {}
    
    rag.doc_status.get_docs_by_status.side_effect = lambda s: {"mock_doc_id": mock_status_doc} if str(s) == "DocStatus.PENDING" else {}

    # Define access_control_tags BEFORE using it in mocks
    access_control_tags = ["team:engineering", "level:confidential"]
    print(f"Ingesting document with tags: {access_control_tags}")

    # Mock full_docs.get_by_id to return content
    rag.full_docs.get_by_id = AsyncMock(return_value={
        "content": "This is a test document about TestEntity and RelatedEntity.",
        "file_path": "mock_file.txt",
        "access_control_tags": access_control_tags
    })

    # Restore mock_pipeline_status
    mock_pipeline_status = {
        "status": "ready",
        "cancellation_requested": False,
        "history_messages": []
    }
    
    # Patch lightrag.lightrag.get_namespace_data
    with unittest.mock.patch('lightrag.lightrag.get_namespace_data', new=AsyncMock(return_value=mock_pipeline_status)):
        try:
            await rag.ainsert(
                "This is a test document about TestEntity and RelatedEntity.",
                access_control_tags=access_control_tags
            )
        except Exception as e:
            # Check if error is related to mocked internal logic, but usually this is fine
            print(f"Caught exception during ainsert (might be expected given mocks): {e}")
            import traceback
            traceback.print_exc()

    # 4. Verification
    
    # Verify Neo4j Node Upsert
    print("\nVerifying Neo4j Node Upsert...")
    found_node_acl = False
    for call in mock_kg_storage.upsert_node.call_args_list:
        args, kwargs = call
        if 'node_data' in kwargs:
            data = kwargs['node_data']
        else:
            data = args[1] # 2nd argument
            
        tags = data.get('access_control_tags')
        if tags and set(tags) == set(access_control_tags):
            found_node_acl = True
            
    if found_node_acl:
        print("SUCCESS: Neo4j Node upsert includes correct tags.")
    else:
        print("FAILURE: Neo4j Node upsert missing or incorrect tags.")
        
    # Verify Neo4j Edge Upsert
    print("\nVerifying Neo4j Edge Upsert...")
    found_edge_acl = False
    for call in mock_kg_storage.upsert_edge.call_args_list:
        args, kwargs = call
        if 'edge_data' in kwargs:
            data = kwargs['edge_data']
        else:
            data = args[2] # 3rd argument
            
        tags = data.get('access_control_tags')
        print(f"Edge Tags check for {args[0]}->{args[1]}: {tags}")
        if tags and set(tags) == set(access_control_tags):
            found_edge_acl = True

    if found_edge_acl:
        print("SUCCESS: Neo4j Edge upsert includes correct tags.")
    else:
        print("FAILURE: Neo4j Edge upsert missing or incorrect tags.")

    # Verify Qdrant Upsert (Entities)
    print("\nVerifying Qdrant Entity/Relationship Upsert...")
    found_vdb_acl = False
    
    for call in mock_vector_storage.upsert.call_args_list:
        args, kwargs = call
        data = args[0]
        for key, value in data.items():
            tags = value.get('access_control_tags')
            # Check if it matches
            if tags and set(tags) == set(access_control_tags):
                print(f"Vector: {key}, Tags: {tags}")
                found_vdb_acl = True
    
    if found_vdb_acl:
        print("SUCCESS: Qdrant Vector upsert includes correct tags.")
    else:
        print("FAILURE: Qdrant Vector upsert missing or incorrect tags.")

if __name__ == "__main__":
    asyncio.run(run_test())
