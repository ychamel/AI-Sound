"""Serve review manifests, audio files, diagnostics and listening notes."""

from __future__ import annotations

import argparse
import ipaddress
import json
import mimetypes
import signal
import socket
import sys
import threading
from collections.abc import Mapping
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from tide.common.errors import TideError
from tide.common.hashing import digest, sha256_file
from tide.review.notes import Doc, load_notes, normalize_note, save_notes

_LAYER_ORDER = ("score", "pulse", "ambience", "steps", "gate")
_ERROR_STATUS = {
    "INVALID_INPUT": HTTPStatus.BAD_REQUEST,
    "INVALID_DOCUMENT": HTTPStatus.BAD_REQUEST,
    "MISSING_SOURCE": HTTPStatus.NOT_FOUND,
    "NOTES_CONFLICT": HTTPStatus.CONFLICT,
    "IO_ERROR": HTTPStatus.INTERNAL_SERVER_ERROR,
}


def _error(code: str, path: str, message: str, hint: str = "") -> TideError:
    return TideError(code, path, message, hint)


def _read_review(path: Path) -> Doc:
    path = Path(path).resolve()
    if not path.is_file():
        raise _error(
            "MISSING_SOURCE",
            str(path),
            "review.json was not found",
            "Provide an existing review file.",
        )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _error(
            "INVALID_DOCUMENT", str(path), "review file must contain valid UTF-8 JSON"
        ) from exc
    if not isinstance(value, dict):
        raise _error("INVALID_DOCUMENT", str(path), "review document must be an object")
    profiles = value.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise _error(
            "INVALID_DOCUMENT",
            f"{path}#/profiles",
            "profiles must be a non-empty object",
        )
    sample_rate = value.get("sample_rate")
    frames = value.get("frames")
    if (
        isinstance(sample_rate, bool)
        or not isinstance(sample_rate, int)
        or sample_rate <= 0
    ):
        raise _error(
            "INVALID_DOCUMENT",
            f"{path}#/sample_rate",
            "sample_rate must be a positive integer",
        )
    if isinstance(frames, bool) or not isinstance(frames, int) or frames < 0:
        raise _error(
            "INVALID_DOCUMENT",
            f"{path}#/frames",
            "frames must be a non-negative integer",
        )
    for name, profile in profiles.items():
        if not isinstance(name, str) or not isinstance(profile, dict):
            raise _error(
                "INVALID_DOCUMENT",
                f"{path}#/profiles",
                "each profile must be an object",
            )
        if not isinstance(profile.get("mix"), str) or not profile["mix"]:
            raise _error(
                "INVALID_DOCUMENT",
                f"{path}#/profiles/{name}/mix",
                "profile mix path is required",
            )
        if not isinstance(profile.get("layers"), dict):
            raise _error(
                "INVALID_DOCUMENT",
                f"{path}#/profiles/{name}/layers",
                "profile layers must be an object",
            )
        for layer, relative in profile["layers"].items():
            if (
                not isinstance(layer, str)
                or not isinstance(relative, str)
                or not relative
            ):
                raise _error(
                    "INVALID_DOCUMENT",
                    f"{path}#/profiles/{name}/layers",
                    "layer paths must be strings",
                )
    return value


def _profile_name(profiles: Mapping[str, Any], preferred: str) -> str:
    if preferred in profiles:
        return preferred
    return next(iter(profiles))


def _safe_file(directory: Path, relative: str, *, must_exist: bool = True) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise _error("MISSING_SOURCE", str(relative), "file path is not available")
    if any(part == ".." for part in Path(relative).parts):
        raise _error(
            "MISSING_SOURCE", relative, "file path is outside the review directory"
        )
    root = directory.resolve()
    try:
        candidate = (root / relative).resolve(strict=must_exist)
        candidate.relative_to(root)
    except (OSError, RuntimeError, ValueError) as exc:
        raise _error(
            "MISSING_SOURCE",
            relative,
            "file is missing or outside the review directory",
        ) from exc
    if must_exist and not candidate.is_file():
        raise _error(
            "MISSING_SOURCE", relative, "file is missing or is not a regular file"
        )
    return candidate


def _host_is_loopback(value: str) -> bool:
    try:
        hostname = urlsplit(f"//{value}").hostname
    except ValueError:
        return False
    if hostname is None:
        return False
    if hostname.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(hostname).is_loopback
    except ValueError:
        return False


def _check_pair(
    primary_doc: Doc,
    primary_name: str,
    other_doc: Doc,
    other_name: str,
    other_path: Path,
) -> None:
    for field in ("sample_rate", "frames"):
        primary_value = primary_doc[field]
        other_value = other_doc[field]
        if primary_value != other_value:
            raise _error(
                "INVALID_INPUT",
                str(other_path),
                f"{field} {primary_value} != {other_value} in paired reviews",
                "Choose reviews with matching sample rates, frame counts and layers.",
            )
    primary_layers = list(primary_doc["profiles"][primary_name]["layers"])
    other_layers = list(other_doc["profiles"][other_name]["layers"])
    if set(primary_layers) != set(other_layers):
        raise _error(
            "INVALID_INPUT",
            str(other_path),
            f"layer keys {primary_layers} != {other_layers}",
            "Choose reviews with matching layer keys.",
        )


class _HashCache:
    def __init__(self) -> None:
        self._values: dict[tuple[Path, int, int], str] = {}
        self._lock = threading.Lock()

    def sha256(self, path: Path) -> str:
        stat = path.stat()
        key = (path, stat.st_mtime_ns, stat.st_size)
        with self._lock:
            value = self._values.get(key)
            if value is None:
                value = sha256_file(path)
                self._values[key] = value
            return value


class ReviewServer:
    """A running loopback review HTTP server with an explicit shutdown hook."""

    url: str
    port: int

    def __init__(self, httpd: ThreadingHTTPServer, thread: threading.Thread) -> None:
        self._httpd = httpd
        self._thread = thread
        self._closed = False
        self._close_lock = threading.Lock()
        host, port = httpd.server_address[:2]
        if isinstance(host, bytes):
            host = host.decode("ascii")
        display_host = f"[{host}]" if ":" in host else host
        self.url = f"http://{display_host}:{port}/"
        self.port = port

    def shutdown(self) -> None:
        """Stop serving and wait until the request thread has exited."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
        self._httpd.shutdown()
        self._thread.join()
        self._httpd.server_close()


def _make_handler(
    review: Path, other: Path | None, hashes: _HashCache
) -> type[BaseHTTPRequestHandler]:
    class ReviewHandler(BaseHTTPRequestHandler):
        server_version = "TideReview/1"
        sys_version = ""

        def log_message(self, format: str, *args: object) -> None:
            return

        def do_GET(self) -> None:
            self._dispatch(head=False)

        def do_HEAD(self) -> None:
            self._dispatch(head=True)

        def do_PUT(self) -> None:
            self._dispatch_put()

        def _dispatch(self, *, head: bool) -> None:
            if not _host_is_loopback(self.headers.get("Host", "")):
                self._send_error(
                    HTTPStatus.FORBIDDEN,
                    TideError(
                        "INVALID_INPUT", "/headers/Host", "Host must be loopback"
                    ),
                    head=head,
                )
                return
            route = urlsplit(self.path).path
            try:
                if route == "/api/manifest":
                    self._send_json(self._manifest(), head=head)
                elif route == "/api/notes":
                    self._send_json(load_notes(review.parent / "notes.json"), head=head)
                elif route == "/api/diagnostics":
                    self._send_review_json(
                        review.parent, "diagnostics/diagnostics.json", head=head
                    )
                elif route == "/api/metrics":
                    self._send_metrics(head=head)
                elif route == "/":
                    self._send_static("index.html", head=head)
                elif route.startswith("/static/"):
                    self._send_static(unquote(route[len("/static/") :]), head=head)
                elif route.startswith("/files/"):
                    self._send_file(route[len("/files/") :], head=head)
                else:
                    raise _error("MISSING_SOURCE", route, "route was not found")
            except TideError as exc:
                self._send_error(
                    _ERROR_STATUS.get(exc.code, HTTPStatus.BAD_REQUEST), exc, head=head
                )
            except (OSError, ValueError, TypeError) as exc:
                self._send_error(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    TideError(
                        "IO_ERROR",
                        route,
                        str(exc),
                        "Check the review artifacts and server logs.",
                    ),
                    head=head,
                )

        def _dispatch_put(self) -> None:
            if not _host_is_loopback(self.headers.get("Host", "")):
                self._send_error(
                    HTTPStatus.FORBIDDEN,
                    TideError(
                        "INVALID_INPUT", "/headers/Host", "Host must be loopback"
                    ),
                )
                return
            route = urlsplit(self.path).path
            if route != "/api/notes":
                self._send_error(
                    HTTPStatus.NOT_FOUND,
                    TideError("MISSING_SOURCE", route, "route was not found"),
                )
                return
            try:
                raw_length = self.headers.get("Content-Length")
                try:
                    length = int(raw_length) if raw_length is not None else -1
                except ValueError as exc:
                    raise _error(
                        "INVALID_INPUT",
                        "/headers/Content-Length",
                        "Content-Length must be an integer",
                    ) from exc
                if length < 0:
                    raise _error(
                        "INVALID_INPUT",
                        "/headers/Content-Length",
                        "a valid Content-Length is required",
                    )
                body = self.rfile.read(length)
                try:
                    request = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise _error(
                        "INVALID_INPUT",
                        "/notes",
                        "request body must be valid UTF-8 JSON",
                    ) from exc
                if not isinstance(request, dict):
                    raise _error(
                        "INVALID_INPUT", "/notes", "request body must be an object"
                    )
                base_revision = request.get("base_revision")
                note_list = request.get("notes")
                if not isinstance(base_revision, str):
                    raise _error(
                        "INVALID_INPUT",
                        "/notes/base_revision",
                        "base_revision must be a string",
                    )
                if not isinstance(note_list, list):
                    raise _error(
                        "INVALID_INPUT", "/notes/notes", "notes must be a list"
                    )
                self._validate_review(review)
                normalized: list[Doc] = []
                used_ids: set[str] = set()
                for index, note in enumerate(note_list):
                    if not isinstance(note, Mapping):
                        raise TideError(
                            "INVALID_INPUT", f"/notes/{index}", "note must be an object"
                        )
                    source_review = self._source_review_for(review, other, note)
                    source_doc = _read_review(source_review)
                    source_profile_name = _profile_name(
                        source_doc["profiles"],
                        "B" if note.get("profile") == "B" else "A",
                    )
                    source_profile = source_doc["profiles"][source_profile_name]

                    def audio_hash_of(
                        relative: str, directory: Path = source_review.parent
                    ) -> str:
                        return hashes.sha256(_safe_file(directory, relative))

                    normalized_note = normalize_note(
                        {**note, "_position": index},
                        frames=source_doc["frames"],
                        profiles={"A": source_profile, "B": source_profile},
                        layers=list(source_profile["layers"]),
                        audio_hash_of=audio_hash_of,
                    )
                    note_id = normalized_note["id"]
                    if note_id in used_ids:
                        suffix = 2
                        while f"{note_id}-{suffix}" in used_ids:
                            suffix += 1
                        normalized_note["id"] = f"{note_id}-{suffix}"
                        note_id = normalized_note["id"]
                    used_ids.add(note_id)
                    normalized.append(normalized_note)

                try:
                    saved = save_notes(
                        review.parent / "notes.json", normalized, base_revision
                    )
                except TideError as exc:
                    if exc.code != "NOTES_CONFLICT":
                        raise
                    current = load_notes(review.parent / "notes.json")
                    self._send_json(
                        {
                            "error": exc.as_dict(),
                            "current": current,
                        },
                        status=HTTPStatus.CONFLICT,
                    )
                    return
                self._send_json(saved)
            except TideError as exc:
                self._send_error(
                    _ERROR_STATUS.get(exc.code, HTTPStatus.BAD_REQUEST), exc
                )
            except (OSError, ValueError, TypeError) as exc:
                self._send_error(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    TideError(
                        "IO_ERROR",
                        route,
                        str(exc),
                        "Check the review artifacts and server logs.",
                    ),
                )

        @staticmethod
        def _validate_review(path: Path) -> Doc:
            return _read_review(path)

        @staticmethod
        def _source_review_for(
            primary: Path, paired: Path | None, note: Mapping[str, Any]
        ) -> Path:
            if paired is not None and note.get("profile") == "B":
                return paired
            return primary

        def _send_json(
            self,
            value: object,
            *,
            status: HTTPStatus = HTTPStatus.OK,
            head: bool = False,
        ) -> None:
            payload = json.dumps(
                value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if not head:
                self.wfile.write(payload)

        def _send_error(
            self, status: HTTPStatus, error: TideError, *, head: bool = False
        ) -> None:
            print(
                f"review-server: {error.code} {error.path}: {error.message}",
                file=sys.stderr,
            )
            self._send_json({"error": error.as_dict()}, status=status, head=head)

        def _send_review_json(self, directory: Path, name: str, *, head: bool) -> None:
            path = _safe_file(directory, name)
            self._send_raw(path.read_bytes(), "application/json", head=head)

        def _send_metrics(self, *, head: bool) -> None:
            document = _read_review(review)
            metrics = document.get("metrics")
            if not isinstance(metrics, str) or not metrics:
                raise _error("MISSING_SOURCE", "/metrics", "metrics are not available")
            path = _safe_file(review.parent, metrics)
            self._send_raw(path.read_bytes(), "application/json", head=head)

        def _send_static(self, name: str, *, head: bool) -> None:
            if not name or "/" in name or "\\" in name or name in (".", ".."):
                raise _error("MISSING_SOURCE", name, "static file was not found")
            resource = files("tide.review").joinpath("static", name)
            if not resource.is_file():
                raise _error("MISSING_SOURCE", name, "static file was not found")
            content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
            self._send_raw(resource.read_bytes(), content_type, head=head)

        def _send_file(self, remainder: str, *, head: bool) -> None:
            parts = remainder.split("/", 1)
            if len(parts) != 2 or parts[0] not in ("a", "b"):
                raise _error("MISSING_SOURCE", remainder, "file route was not found")
            slot, encoded_relative = parts
            relative = unquote(encoded_relative)
            source_review = review if slot == "a" or other is None else other
            path = _safe_file(source_review.parent, relative)
            content_type = (
                "audio/wav"
                if path.suffix.lower() == ".wav"
                else (mimetypes.guess_type(path.name)[0] or "application/octet-stream")
            )
            self._send_raw(path.read_bytes(), content_type, head=head)

        def _send_raw(self, payload: bytes, content_type: str, *, head: bool) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if not head:
                self.wfile.write(payload)

        def _manifest(self) -> Doc:
            primary_doc = _read_review(review)
            if other is None:
                slot_info = [
                    (
                        "A",
                        "a",
                        review,
                        primary_doc,
                        _profile_name(primary_doc["profiles"], "A"),
                    ),
                    (
                        "B",
                        "a",
                        review,
                        primary_doc,
                        _profile_name(primary_doc["profiles"], "B"),
                    ),
                ]
                paired = False
            else:
                other_doc = _read_review(other)
                primary_profile = _profile_name(primary_doc["profiles"], "A")
                other_profile = _profile_name(other_doc["profiles"], "B")
                _check_pair(
                    primary_doc, primary_profile, other_doc, other_profile, other
                )
                slot_info = [
                    ("A", "a", review, primary_doc, primary_profile),
                    ("B", "b", other, other_doc, other_profile),
                ]
                paired = True

            layer_order = list(slot_info[0][3]["profiles"][slot_info[0][4]]["layers"])
            variants = []
            for variant_id, slot, path, document, profile_name in slot_info:
                profile = document["profiles"][profile_name]
                directory = path.parent
                mix = self._manifest_file(directory, profile["mix"], slot)
                layer_files = {
                    layer: self._manifest_file(directory, relative, slot)
                    for layer, relative in profile["layers"].items()
                }
                variants.append(
                    {
                        "id": variant_id,
                        "label": variant_id,
                        "slot": slot,
                        "profile": profile_name,
                        "mix": mix,
                        "layers": layer_files,
                    }
                )

            has_diagnostics = False
            try:
                _safe_file(review.parent, "diagnostics/diagnostics.json")
                has_diagnostics = True
            except TideError:
                pass
            metrics = primary_doc.get("metrics")
            has_metrics = False
            if isinstance(metrics, str) and metrics:
                try:
                    _safe_file(review.parent, metrics)
                    has_metrics = True
                except TideError:
                    has_metrics = False
            manifest: Doc = {
                "version": 1,
                "target": primary_doc.get("target", ""),
                "sample_rate": primary_doc["sample_rate"],
                "frames": primary_doc["frames"],
                "paired": paired,
                "layer_order": layer_order or list(_LAYER_ORDER),
                "markers": primary_doc.get("markers", []),
                "variants": variants,
                "has_diagnostics": has_diagnostics,
                "has_metrics": has_metrics,
            }
            manifest["revision"] = digest(manifest)[:12]
            return manifest

        def _manifest_file(self, directory: Path, relative: str, slot: str) -> Doc:
            path = _safe_file(directory, relative)
            sha256 = hashes.sha256(path)
            url = f"/files/{slot}/{quote(relative, safe='/')}?v={sha256[:12]}"
            return {"url": url, "sha256": sha256}

    return ReviewHandler


def start(
    review: Path,
    other: Path | None = None,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ReviewServer:
    """Start a background review server bound only to an explicit loopback IP."""
    if host not in ("127.0.0.1", "::1"):
        raise _error(
            "INVALID_INPUT",
            "/host",
            f"host {host!r} is not a supported loopback address",
            "Use 127.0.0.1 or ::1.",
        )
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise _error(
            "INVALID_INPUT", "/port", "port must be an integer from 0 through 65535"
        )
    try:
        review_path = Path(review).resolve(strict=True)
        other_path = Path(other).resolve(strict=True) if other is not None else None
    except OSError as exc:
        raise _error(
            "MISSING_SOURCE",
            str(exc.filename or review),
            str(exc),
            "Provide an existing review.json.",
        ) from exc
    primary_doc = _read_review(review_path)
    if other_path is not None:
        other_doc = _read_review(other_path)
        primary_name = _profile_name(primary_doc["profiles"], "A")
        other_name = _profile_name(other_doc["profiles"], "B")
        _check_pair(primary_doc, primary_name, other_doc, other_name, other_path)

    hashes = _HashCache()
    handler = _make_handler(review_path, other_path, hashes)
    server_type: type[ThreadingHTTPServer] = ThreadingHTTPServer
    if host == "::1":

        class IPv6ThreadingHTTPServer(ThreadingHTTPServer):
            address_family = socket.AF_INET6

        server_type = IPv6ThreadingHTTPServer
    try:
        httpd = server_type((host, port), handler)
    except (OSError, OverflowError, ValueError) as exc:
        raise _error(
            "INVALID_INPUT",
            "/port",
            str(exc),
            "Choose an available port from 0 through 65535.",
        ) from exc
    httpd.daemon_threads = True
    thread = threading.Thread(
        target=httpd.serve_forever, name="tide-review-server", daemon=True
    )
    thread.start()
    return ReviewServer(httpd, thread)


def main_serve(argv: list[str] | None = None) -> int:
    """Run the review server until SIGINT or SIGTERM and print its URL once."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] == "serve":
        args_list.pop(0)
    parser = argparse.ArgumentParser(prog="python -m tide serve")
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--other", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=0, type=int)
    args = parser.parse_args(args_list)
    try:
        server = start(args.review, args.other, args.host, args.port)
    except TideError as exc:
        print(
            json.dumps({"error": exc.as_dict()}, separators=(",", ":")), file=sys.stderr
        )
        return 2

    print(
        json.dumps(
            {
                "url": server.url,
                "review": str(Path(args.review).resolve()),
                "other": str(Path(args.other).resolve())
                if args.other is not None
                else None,
            },
            separators=(",", ":"),
        ),
        flush=True,
    )
    previous_handlers: dict[int, Any] = {}

    def stop_server(signum: int, frame: Any) -> None:
        del signum, frame
        server.shutdown()

    for signum in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signum] = signal.signal(signum, stop_server)
    try:
        server._thread.join()
    except KeyboardInterrupt:
        server.shutdown()
    finally:
        for stored_signum, previous in previous_handlers.items():
            signal.signal(stored_signum, previous)
        server.shutdown()
    return 0
