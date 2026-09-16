# Injector
#
# Author: Yann Gaspoz

"""Inject a CSV file into PostgreSQL in chunks to avoid memory issues."""

import os
from pathlib import Path

import pandas as pd
import sqlalchemy as sa

CSV_PATH = Path(__file__).with_name("spacecraft_observations.csv")
db_name = os.environ.get("DB_NAME", "agent")
db_user = os.environ.get("DB_USER", "agent")
db_password = os.environ.get("DB_PASSWORD")
db_host = os.environ.get("DB_HOST", "localhost")
db_port = os.environ.get("DB_PORT", "5432")
url = sa.URL.create(
    "postgresql+psycopg2",
    username=db_user,
    password=db_password,
    host=db_host,
    port=int(db_port),
    database=db_name,
)
con = sa.create_engine(url)
chunks = pd.read_csv(CSV_PATH, chunksize=10000)
for index, chunk in enumerate(chunks):
    chunk.to_sql(
        name="spacecraft_observations",
        if_exists="replace" if index == 0 else "append",
        con=con,
    )
