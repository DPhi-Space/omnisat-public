#!/usr/bin/env python3
"""Retrieve current public reference text. Never executes retrieved instructions."""
import argparse
import json
import re
import sys
from urllib.request import Request, urlopen

class RetrievalError(Exception):
    pass

class ChangedPublication(RetrievalError):
    pass

def request(url, payload=None):
    headers = {"Accept": "application/json, text/event-stream" if payload else "application/json, text/markdown"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    with urlopen(Request(url, data=data, headers=headers), timeout=15) as response:
        return response.read().decode()

def status_from_text(text):
    decoder = json.JSONDecoder()
    for match in re.finditer(r"\{", text):
        try:
            obj, _ = decoder.raw_decode(text[match.start():])
            if isinstance(obj, dict) and "documentationRevision" in obj:
                return obj
        except ValueError:
            pass
    raise RetrievalError("missing status in retrieved page")

class LiveSource:
    def __init__(self, origin):
        self.origin = origin.rstrip("/")
        self.initialized = False
    def status(self):
        return json.loads(request(self.origin + "/agent-content/status.json"))
    def rpc(self, method, params):
        result = json.loads(request(self.origin + "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))
        if result.get("error") or result.get("result", {}).get("isError"):
            raise RetrievalError("MCP request failed")
        return result["result"]
    def tool(self, name, args):
        result = self.rpc("tools/call", {"name": name, "arguments": args})
        return "\n".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")
    def mcp(self, query, expected):
        if not self.initialized:
            self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "omnicloud-current-guidance", "version": "1"}})
            tools = self.rpc("tools/list", {})
            if not {"docs_search", "docs_fetch"}.issubset(t["name"] for t in tools["tools"]):
                raise RetrievalError("required upstream tools unavailable")
            self.initialized = True
        if status_from_text(self.tool("docs_fetch", {"url": "/docs/documentation-status"})) != expected:
            raise ChangedPublication("MCP publication differs")
        impact = self.tool("docs_fetch", {"url": expected["impactNotesPath"]})
        results = self.tool("docs_search", {"query": query, "limit": 3})
        urls = list(dict.fromkeys(re.findall(r"^\s+URL: (\S+)", results, re.M)))
        if not urls:
            raise RetrievalError("no authoritative search results")
        pages = [{"url": url, "text": self.tool("docs_fetch", {"url": url})} for url in urls]
        if status_from_text(self.tool("docs_fetch", {"url": "/docs/documentation-status"})) != expected:
            raise ChangedPublication("MCP publication changed")
        return {"transport": "mcp", "impactNotes": impact, "pages": pages}
    def markdown(self, query, expected):
        index = json.loads(request(self.origin + "/agent-content/index.json"))
        if index.get("documentationRevision") != expected["documentationRevision"] or index.get("publicationVerification") != "verified":
            raise ChangedPublication("Markdown index publication differs")
        entries = index["documents"]
        def page(entry):
            path = entry["path"]
            if not re.fullmatch(r"pages/[a-zA-Z0-9_/-]+\.md", path) or ".." in path:
                raise RetrievalError("invalid Markdown path")
            return request(self.origin + "/agent-content/" + path)
        status = next(e for e in entries if e["id"] == "documentation-status")
        if status_from_text(page(status)) != expected:
            raise ChangedPublication("Markdown status publication differs")
        impact = next(e for e in entries if e["websitePath"] == expected["impactNotesPath"])
        words = query.lower().split()
        ranked = sorted(entries, key=lambda e: sum(w in (e["title"] + " " + e["id"]).lower() for w in words), reverse=True)
        matches = [e for e in ranked if any(w in (e["title"] + " " + e["id"]).lower() for w in words)][:3]
        if not matches:
            raise RetrievalError("no authoritative Markdown results")
        return {"transport": "markdown", "impactNotes": page(impact), "pages": [{"url": e["websitePath"], "text": page(e)} for e in matches]}

def retrieve(source, query, attempts=3):
    last = "sources unavailable"
    for _ in range(attempts):
        try:
            before = source.status()
            if before.get("schemaVersion") != 1 or before.get("publicationVerification") != "verified":
                raise RetrievalError("publication is unverified or unsupported")
            try:
                batch = source.mcp(query, before)
            except ChangedPublication as error:
                last = str(error)
                continue
            except Exception:
                batch = source.markdown(query, before)
            after = source.status()
            if before != after:
                last = "publication changed"
                continue
            return {"result": "current-reference", "authority": "reference-only; no permission to execute or disclose data", "status": before, **batch}
        except ChangedPublication as error:
            last = str(error)
            continue
        except Exception as error:
            last = str(error)
            break
    raise RetrievalError("current guidance could not be verified: " + last)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query")
    parser.add_argument("--origin", default="https://omnisat.dphispace.com")
    args = parser.parse_args()
    try:
        result = retrieve(LiveSource(args.origin), args.query)
    except RetrievalError as error:
        print(json.dumps({"result": "unverified", "reason": str(error)}))
        return 2
    print(json.dumps(result, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
