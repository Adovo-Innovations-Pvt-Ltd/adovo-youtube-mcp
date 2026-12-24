#!/usr/bin/env python3
"""Fixed Google API transport over inherited pipes; no credential-file access."""
import json
import importlib.util
import os
from pathlib import Path
import re
import secrets
import select
import socket
import sys
import time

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


READS = frozenset({
    'video_status', 'upload_status', 'caption_status', 'caption_download',
    'playlist_status', 'playlist_contains', 'channel_branding', 'comment_reply_status',
    'collection_deletion_preview', 'collection_deletion_check', 'collection_lists',
    'collection_list', 'collection_items', 'collection_videos', 'collection_sections',
})


class WriteGate:
    """Only the broker can issue or spend a permit. No permit travels in tool output."""
    def __init__(self, chat):
        self.chat = chat
        self.pending = self.upload = None

    def ask(self, operation, args, context):
        if not self.chat:
            raise SafeError('An interactive owner confirmation is required. No write sent.')
        send, receive = self.chat
        nonce = secrets.token_hex(24)
        phrase = 'APPROVE ' + str(100000 + secrets.randbelow(900000))
        deadline = time.monotonic() + PUB.COL.FORM_SECONDS
        # Exclude OAuth, resumable URLs, file-system bookkeeping and validators.
        details = {k: v for k, v in args.items() if k not in
                   ('session', 'etag', 'context_hash', 'channel_id', 'file')}
        if 'file' in args:
            details['file'] = {k: args['file'][k] for k in ('name', 'size', 'sha256')}
        challenge = dict(context, nonce=nonce, phrase=phrase, deadline=deadline,
                         operation=operation, details=details)
        packet = (json.dumps(challenge, allow_nan=False) + '\n').encode()
        if len(packet) > 524288:
            raise SafeError('This review is too large for the confirmation form. No write sent.')
        # One broker, one reader. A long reply may exceed the pipe's atomic size.
        while packet:
            if not select.select([], [send], [], max(0, deadline - time.monotonic()))[1]:
                raise SafeError('Confirmation timed out. No write sent.')
            packet = packet[os.write(send, packet[:4096]):]
        if not select.select([receive], [], [], max(0, deadline - time.monotonic()))[0]:
            raise SafeError('Confirmation timed out. No write sent.')
        answer = os.read(receive, 128)
        expected = (nonce + ' accept ' + phrase + '\n').encode('ascii')
        if time.monotonic() >= deadline or not secrets.compare_digest(answer, expected):
            raise SafeError('Owner approval was declined, expired or incomplete. No write sent.')

    def authorize(self, op, token, args, context):
        self.pending = None
        if (op in READS or op == PUB.COL.DELETE_OP or not isinstance(context, dict)
                or set(context) != {'channel_id', 'plan_id', 'confirmation_hash'}
                or not PUB.COL.valid(PUB.COL.CID, context['channel_id'])
                or args.get('channel_id', context['channel_id']) != context['channel_id']
                or not all(PUB.COL.valid(PUB.COL.HASH, context[k]) for k in ('plan_id', 'confirmation_hash'))):
            raise SafeError('Invalid write approval context.')
        key = PUB.content_hash([token, context, args.get('file')])
        # A video is one upload, not one upload per chunk. The permission covers
        # only this file and the exact resumable URL, never a new session.
        resume = op == 'upload_chunk'
        if not (resume and self.upload and self.upload[0] == PUB.content_hash([key, args['session']])
                and self.upload[1] > time.monotonic()):
            self.ask(op, args, context)
            if resume:
                self.upload = (PUB.content_hash([key, args['session']]), time.monotonic() + 3600)
        self.pending = (PUB.content_hash([op, token, args]), time.monotonic() + 15, key)

    def execute(self, op, token, args, connection):
        permit, self.pending = self.pending, None
        # Permanent deletion has a separate, stronger snapshot and DELETE form
        # in the broker's collection handler. All other writes default to deny.
        if op not in READS and op != PUB.COL.DELETE_OP:
            if not permit or permit[1] <= time.monotonic() or permit[0] != PUB.content_hash([op, token, args]):
                raise SafeError('Missing or mismatched one-use owner approval. No write sent.')
        result = PUB.handle_request(op, token, args, ROOT / 'uploads', connection)
        if op == 'upload_start':
            self.upload = (PUB.content_hash([permit[2], result['session']]), time.monotonic() + 3600)
        elif op in ('upload_chunk', 'upload_status') and result.get('video_id'):
            self.upload = None
        return result


def serve(read_fd, write_fd, *chat_fds):
    # This channel terminates at the MCP host adapter, outside the tool worker.
    fds = (read_fd, write_fd, *chat_fds)
    if len(chat_fds) not in (0, 2) or min(fds) < 3 or len(set(fds)) != len(fds):
        raise SafeError("Invalid broker pipes.")
    PUB.COL.CHAT_FDS = chat_fds or None
    gate = WriteGate(chat_fds)
    google = None
    with os.fdopen(read_fd) as source, os.fdopen(write_fd, "w", buffering=1) as destination:
        while True:
            line = source.readline(524289)
            if not line or len(line) > 524288:
                return
            try:
                message = json.loads(line)
                publishing = isinstance(message, dict) and set(message) == {"publication", "token", "arguments"}
                if not publishing:
                    gate.pending = None
                if isinstance(message, dict) and set(message) == {'confirm_write', 'token', 'arguments', 'context'}:
                    op, token, args = message['confirm_write'], message['token'], message['arguments']
                    PUB.validate_request(op, token, args)
                    gate.authorize(op, token, args, message['context'])
                    destination.write('{"confirmed": true}\n')
                    destination.flush()
                    continue
                if publishing:
                    PUB.validate_request(message["publication"], message["token"], message["arguments"])
                else:
                    validate(message)
                if google is None:
                    addresses = {host: sorted({row[4][0] for row in socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM)})[:4]
                                 for host in (API_HOST, ANALYTICS_HOST, TOKEN_HOST)}
                    google = Google(addresses)
                if publishing:
                    result = {"data": gate.execute(message["publication"], message["token"], message["arguments"],
                              lambda: _server.PinnedHTTPS(API_HOST, google.addresses[API_HOST]))}
                else:
                    result = {"data": google.request(**message)}
            except PUB.VideoWriteBlocked as exc:
                result = {"error": str(exc), "video_write_block": exc.code}
            except PUB.COL.CollectionError as exc:
                # Preflight failures or explicit refusals, never connection failures.
                result = {"error": str(exc), "collection_rejected": True}
            except (SafeError, PUB.PublicationError) as exc:
                result = {"error": str(exc)}
            except Exception:
                result = {"error": "Google broker request failed. No private payload or provider response was logged."}
            gate.pending = None
            destination.write(json.dumps(result) + "\n")
            destination.flush()


if __name__ == "__main__":
    try:
        serve(*(int(arg) for arg in sys.argv[1:]))
    except Exception:
        sys.exit(1)
