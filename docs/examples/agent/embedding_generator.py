# Create embeddings
#
# Author: Yann Gaspoz

"""A script to create embeddings"""

import json
import os

import chromadb
import psycopg2
from vllm_client import (
    VLLM_EMBEDDING_BASE_URL,
    VLLM_EMBEDDING_MODEL,
    create_client,
    require_model,
)

DB_CONFIG = {
    "dbname": os.environ.get("DB_NAME", default="agent"),
    "user": os.environ.get("DB_USER", default="agent"),
    "password": os.environ.get("DB_PASSWORD"),
    "host": os.environ.get("DB_HOST", default="localhost"),
    "port": os.environ.get("DB_PORT", default=5432),
}
chroma_client = chromadb.PersistentClient(path="tools/RAG/schema_vector_db")
embedding_client = create_client(VLLM_EMBEDDING_BASE_URL)

EXCLUDED_TABLE_PREFIXES = (
    "alembic_",
    "django_",
    "auth_",
    "pg_",
    "schema_migrations",
)

schema_collection = chroma_client.get_or_create_collection(name="postgres_tables")


def fetch_postgres_schemas():
    """Connects to Postgres and dynamically extracts table schemas."""
    print("Connecting to PostgreSQL to fetch schema...")
    table_dict = {}
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        cur = conn.cursor()
        cur.execute("""
                    SELECT table_name, column_name, data_type
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    ORDER BY table_name, ordinal_position;
                    """)
        for table_name, column_name, data_type in cur.fetchall():
            if table_name not in table_dict:
                table_dict[table_name] = []
            table_dict[table_name].append(f"- {column_name} ({data_type})")
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Database connection error: {e}")
        return [], []

    schema_strings = []
    table_names = []
    for table, columns in table_dict.items():
        schema_str = f"TABLE: {table}\nCOLUMNS:\n" + "\n".join(columns)
        schema_strings.append(schema_str)
        table_names.append(table)

    return table_names, schema_strings


def cleanup_schemas(table_names, table_schemas):
    """Filters out unwanted tables and cleans up the schema text."""
    clean_names = []
    clean_schemas = []

    for name, schema_text in zip(table_names, table_schemas, strict=True):
        if name.startswith(EXCLUDED_TABLE_PREFIXES):
            continue

        cleaned_text = schema_text.strip()

        clean_names.append(name)
        clean_schemas.append(cleaned_text)

    filtered_count = len(table_names) - len(clean_names)
    print(
        f"Cleanup: Kept {len(clean_names)} tables "
        f"(Filtered out {filtered_count} system/migration tables)."
    )

    return clean_names, clean_schemas


def populate_vector_db():
    """Generates embeddings and stores them in ChromaDB."""
    table_names, table_schemas = fetch_postgres_schemas()

    table_names, table_schemas = cleanup_schemas(table_names, table_schemas)

    if not table_schemas:
        print("No schemas left to embed after cleanup. Exiting.")
        return

    print(f"Generating embeddings for {len(table_schemas)} tables...\n")

    require_model(embedding_client, VLLM_EMBEDDING_MODEL, VLLM_EMBEDDING_BASE_URL)
    response = embedding_client.embeddings.create(
        model=VLLM_EMBEDDING_MODEL, input=table_schemas
    )
    embeddings = [item.embedding for item in response.data]

    print("Saving to ChromaDB...")
    schema_collection.upsert(
        ids=table_names,
        documents=table_schemas,
        embeddings=embeddings,
        metadatas=[{"source": "postgres"} for _ in table_names],
    )
    print("Database successfully populated with embedded schemas!\n")


def extract_and_save_schemas(filepath="database_schemas.json"):
    """Fetches schemas from Postgres and saves them to an editable JSON dictionary."""
    table_names, table_schemas = fetch_postgres_schemas()

    if not table_schemas:
        print("No schemas were fetched to save.")
        return

    export_data = {}
    for name, schema_str in zip(table_names, table_schemas, strict=True):
        parts = schema_str.split("COLUMNS:\n")
        columns_list = []
        if len(parts) > 1:
            columns_list = [
                line.strip() for line in parts[1].split("\n") if line.strip()
            ]

        export_data[name] = {"description": "", "columns": columns_list}

    with open(filepath, "w") as f:
        json.dump(export_data, f, indent=4)

    print(f"Saved {len(table_names)} tables to '{filepath}'")
    print(
        "   -> Open the JSON file and fill out the 'description' fields before embedding!\n"
    )


def embed_and_store_from_file(filepath="database_schemas.json"):
    """Reads schemas from the editable file, generates embeddings, and stores them in ChromaDB."""
    try:
        with open(filepath) as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"Error: File '{filepath}' not found. Please extract schemas first.")
        return

    table_names = []
    table_schemas = []

    for table, details in data.items():
        desc = details.get("description", "").strip()
        cols = "\n".join(details.get("columns", []))

        schema_str = f"TABLE: {table}\n"
        if desc:
            schema_str += f"DESCRIPTION: {desc}\n"
        schema_str += f"COLUMNS:\n{cols}"

        table_names.append(table)
        table_schemas.append(schema_str)

    if not table_schemas:
        print("No schemas found in the file to embed.")
        return

    print(
        f"Generating embeddings for {len(table_schemas)} tables from '{filepath}'...\n"
    )

    require_model(embedding_client, VLLM_EMBEDDING_MODEL, VLLM_EMBEDDING_BASE_URL)
    response = embedding_client.embeddings.create(
        model=VLLM_EMBEDDING_MODEL, input=table_schemas
    )
    embeddings = [item.embedding for item in response.data]

    print("Saving to ChromaDB...")
    schema_collection.upsert(
        ids=table_names,
        documents=table_schemas,
        embeddings=embeddings,
        metadatas=[{"source": "postgres"} for _ in table_names],
    )
    print("Database successfully populated with embedded schemas!\n")


def tool_get_relevant_schema(user_question, top_k=2):
    """
    It takes the user's natural language question, embeds it,
    and returns the most relevant table schemas.
    """
    print(f"Searching vector database for: '{user_question}'")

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

    return "\n\n".join(retrieved_schemas)


def initialize():
    extract_and_save_schemas()
    embed_and_store_from_file()
    populate_vector_db()


if __name__ == "__main__":
    initialize()
