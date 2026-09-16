# Retrieve schema
#
# Author: Yann Gaspoz

"""A tool that returns schemas given a NL query"""

import os

import chromadb
from vllm_client import (
    VLLM_EMBEDDING_BASE_URL,
    VLLM_EMBEDDING_MODEL,
    create_client,
    require_model,
)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(CURRENT_DIR, "RAG", "schema_vector_db")

chroma_client = chromadb.PersistentClient(path=DB_PATH)
embedding_client = create_client(VLLM_EMBEDDING_BASE_URL)
schema_collection = chroma_client.get_or_create_collection(name="postgres_tables")


def tool_get_relevant_schema(user_question: str, top_k: int = 3) -> str:
    """
    Searches the vector database for relevant SQL table schemas.
    """
    print(f"Searching vector database for: '{user_question}'")
    try:
        top_k = max(1, min(int(top_k), 5))
    except (ValueError, TypeError):
        top_k = 3

    require_model(embedding_client, VLLM_EMBEDDING_MODEL, VLLM_EMBEDDING_BASE_URL)
    response = embedding_client.embeddings.create(
        model=VLLM_EMBEDDING_MODEL, input=[user_question]
    )
    question_embedding = response.data[0].embedding

    results = schema_collection.query(
        query_embeddings=[question_embedding], n_results=top_k
    )

    retrieved_schemas = results["documents"][0]
    matched_table_names = results["ids"][0]
    print(f"Found relevant tables: {', '.join(matched_table_names)}\n")

    dynamic_schemas = "\n\n".join(retrieved_schemas)

    return f"RELEVANT TABLES FOR YOUR QUERY:\n{dynamic_schemas}"
