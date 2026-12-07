#!/usr/bin/env python3
"""Fixed Google API transport over inherited pipes; no credential-file access."""
import json
import importlib.util
import os
from pathlib import Path
import re
import socket
import sys

# Load only this hash-verified sibling without adding a writable directory to the import search path.
ROOT = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("youtube_mcp", ROOT / "youtube_mcp.py")
_server = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_server)
Google, SafeError = _server.Google, _server.SafeError
API_HOST, ANALYTICS_HOST, TOKEN_HOST = _server.API_HOST, _server.ANALYTICS_HOST, _server.TOKEN_HOST
ENDPOINTS, METRICS, PUB = _server.ENDPOINTS, _server.METRICS, _server.PUB


def validate(message):
    if not isinstance(message, dict) or set(message) != {"method", "host", "path", "query", "form", "token"}:
        raise SafeError("Invalid broker request.")
    method, host, path = message["method"], message["host"], message["path"]
    if not all(isinstance(v, str) for v in (method, host, path)) or (method, host, path) not in ENDPOINTS:
        raise SafeError("Unapproved Google endpoint or operation.")
    token = message["token"]
    if token is not None and (not isinstance(token, str) or not 1 <= len(token) <= 8192 or "\r" in token or "\n" in token):
        raise SafeError("Invalid bearer token.")
    query, form = message["query"], message["form"]
    if host == TOKEN_HOST:
        allowed = {"client_id", "client_secret", "grant_type", "refresh_token", "code", "code_verifier", "redirect_uri"}
        if query is not None or token is not None or not isinstance(form, dict) or set(form) - allowed:
            raise SafeError("Invalid token exchange.")
        if any(not isinstance(v, str) or len(v) > 8192 for v in form.values()):
            raise SafeError("Invalid OAuth field.")
        if not form.get("client_id", "").endswith(".apps.googleusercontent.com"):
            raise SafeError("Invalid Google client.")
        grant = form.get("grant_type")
        required = {"client_id", "grant_type"}
        if "client_secret" in form:
            required.add("client_secret")
        if grant == "refresh_token":
            required.add("refresh_token")
        elif grant == "authorization_code":
            required |= {"code", "code_verifier", "redirect_uri"}
            if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/callback", form.get("redirect_uri", "")):
                raise SafeError("Invalid loopback redirect.")
        else:
            raise SafeError("Unsupported OAuth grant.")
        if set(form) != required or any(not v for v in form.values()):
            raise SafeError("Missing or extra OAuth fields.")
        return
    if form is not None or not token or not isinstance(query, dict):
        raise SafeError("Expected a read-only API query.")
    if any(not isinstance(v, (str, int)) or isinstance(v, bool) or len(str(v)) > 4096 for v in query.values()):
        raise SafeError("Invalid API parameter value.")
    if host == API_HOST:
        if path in ("/youtube/v3/commentThreads", "/youtube/v3/comments"):
            _server.validate_comment_query(path, query)
        elif path.endswith("/channels"):
            if query.get("part") not in ("id,snippet", "id,snippet,statistics,contentDetails"):
                raise SafeError("Invalid channel fields.")
            if set(query) == {"part", "mine"} and query["mine"] == "true":
                return
            if set(query) != {"part", "id"} or not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", str(query["id"])):
                raise SafeError("Invalid channel query.")
        elif path.endswith("/videos"):
            if set(query) != {"part", "id"} or query["part"] != "id,snippet,statistics,contentDetails,status" or not re.fullmatch(r"[A-Za-z0-9_-]{11}(,[A-Za-z0-9_-]{11}){0,49}", str(query["id"])):
                raise SafeError("Invalid video query.")
        elif path.endswith("/playlistItems"):
            if set(query) - {"part", "playlistId", "maxResults", "pageToken"} or query.get("part") != "contentDetails" or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", str(query.get("playlistId", ""))):
                raise SafeError("Invalid uploads query.")
            if not 1 <= int(query.get("maxResults", 0)) <= 50 or len(str(query.get("pageToken", ""))) > 1000:
                raise SafeError("Invalid pagination.")
    elif host == ANALYTICS_HOST:
        if set(query) - {"ids", "startDate", "endDate", "metrics", "dimensions", "filters", "sort", "maxResults"}:
            raise SafeError("Unapproved analytics parameters.")
        if not re.fullmatch(r"channel==UC[A-Za-z0-9_-]{22}", str(query.get("ids", ""))):
            raise SafeError("Invalid analytics channel.")
        if any(not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(query.get(key, ""))) for key in ("startDate", "endDate")):
            raise SafeError("Invalid analytics dates.")
        metrics = set(str(query.get("metrics", "")).split(","))
        if not metrics or metrics - set(METRICS) - {"audienceWatchRatio", "relativeRetentionPerformance"}:
            raise SafeError("Unapproved analytics metrics.")
        if query.get("dimensions", "") not in ("", "video", "day", "elapsedVideoTimeRatio", "insightTrafficSourceType") or query.get("sort", "") not in ("", "-views", "day"):
            raise SafeError("Unapproved analytics dimensions or sorting.")
        if "filters" in query and not re.fullmatch(r"video==[A-Za-z0-9_-]{11}", str(query["filters"])):
            raise SafeError("Invalid analytics filter.")
        if "maxResults" in query and not 1 <= int(query["maxResults"]) <= 50:
            raise SafeError("Invalid analytics result limit.")


def serve(read_fd, write_fd):
    google = None
    with os.fdopen(read_fd) as source, os.fdopen(write_fd, "w", buffering=1) as destination:
        while True:
            line = source.readline(524289)
            if not line or len(line) > 524288:
                return
            try:
                message = json.loads(line)
                publishing = isinstance(message, dict) and set(message) == {"publication", "token", "arguments"}
                if publishing:
                    PUB.validate_request(message["publication"], message["token"], message["arguments"])
                else:
                    validate(message)
                if google is None:
                    addresses = {host: sorted({row[4][0] for row in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)})[:4]
                                 for host in (API_HOST, ANALYTICS_HOST, TOKEN_HOST)}
                    google = Google(addresses)
                if publishing:
                    result = {"data": PUB.handle_request(message["publication"], message["token"], message["arguments"], ROOT / "uploads", lambda: _server.PinnedHTTPS(API_HOST, google.addresses[API_HOST]))}
                else:
                    result = {"data": google.request(**message)}
            except PUB.VideoWriteBlocked as exc:
                result = {"error": str(exc), "video_write_block": exc.code}
            except (SafeError, PUB.PublicationError) as exc:
                result = {"error": str(exc)}
            except Exception:
                result = {"error": "Google broker request failed. No private payload or provider response was logged."}
            destination.write(json.dumps(result) + "\n")
            destination.flush()


if __name__ == "__main__":
    try:
        serve(int(sys.argv[1]), int(sys.argv[2]))
    except Exception:
        sys.exit(1)
