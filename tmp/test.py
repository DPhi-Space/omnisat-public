import os

import httpx


def omnisat_token() -> str:
    response = httpx.post(
        os.environ["OMNISAT_TOKEN_URL"],
        data={
            "grant_type": "client_credentials",
            "client_id": os.environ["OMNISAT_CLIENT_ID"],
            "client_secret": os.environ["OMNISAT_CLIENT_SECRET"],
        },
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]
