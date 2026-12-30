"""Local dashboard for reviewing schema-validated paper-code verification evidence.

Run from the workspace root:
  python runtime_tests/ui/server.py
Then open http://127.0.0.1:8765 in a browser.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
import secrets


WORKSPACE = Path(__file__).resolve().parents[2]
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

UI_ROOT = Path(__file__).resolve().parent
EVIDENCE_ROOT = WORKSPACE / "runtime_tests" / "evidence" / "automated-runs"
INDEX_PATH = EVIDENCE_ROOT / "index.json"
WORKFLOW_STORE = WORKSPACE / "runtime_tests" / "workflow" / "tasks.json"
REPORT_PATH = WORKSPACE / "runtime_tests" / "reporting" / "latest_verification_report.md"
INTAKE_PATH = WORKSPACE / "runtime_tests" / "workflow" / "intake.json"
from runtime_tests.workflow import interactive
from runtime_tests.workflow import catalog_web
SESSION_TOKEN = secrets.token_urlsafe(32)


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def safe_result_path(run_id: str) -> Path:
    if not run_id.startswith("PCV-") or "/" in run_id or "\\" in run_id or ".." in run_id:
        raise ValueError("Invalid run ID")
    path = (EVIDENCE_ROOT / run_id / "result.json").resolve()
    if EVIDENCE_ROOT.resolve() not in path.parents or not path.is_file():
        raise FileNotFoundError("Run result not found")
    return path


def load_intake() -> dict:
    if not INTAKE_PATH.is_file():
        return {"schema_version": "0.1.0", "submissions": []}
    return load_json(INTAKE_PATH)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DashboardHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(UI_ROOT), **kwargs)

    def send_json(self, value: object, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if self.headers.get('Host', '') not in ('127.0.0.1:8765', 'localhost:8765'):
            self.send_json({'error': 'Local host only'}, 403)
            return
        path = unquote(urlparse(self.path).path)
        if path == '/api/catalog':
            self.send_json(dict(candidates=catalog_web.library(),tasks=catalog_web.tasks(),health=catalog_web.health(),token=SESSION_TOKEN))
            return
        if path.startswith('/api/catalog/'):
            try:
                parts=path.removeprefix('/api/catalog/').split('/')
                task_id=parts[0]
                action=parts[1] if len(parts)>1 else ''
                if action=='logs': self.send_json(catalog_web.logs(task_id))
                elif action in ('report','report.md'):
                    task=catalog_web.view(task_id)
                    if task['state']!='completed': raise ValueError('The run has not finished')
                    markdown=action=='report.md'
                    body=(catalog_web.markdown(task_id) if markdown else json.dumps(task,ensure_ascii=False,indent=2)).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type','text/markdown; charset=utf-8' if markdown else 'application/json; charset=utf-8')
                    self.send_header('Content-Disposition',f'attachment; filename="{task_id}-report.{"md" if markdown else "json"}"')
                    self.send_header('Content-Length',str(len(body)))
                    self.end_headers(); self.wfile.write(body)
                elif action=='artifact' and len(parts)==3:
                    file=catalog_web.artifact(task_id,parts[2]); body=file.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type','application/octet-stream')
                    self.send_header('Content-Disposition',f'attachment; filename="{file.name}"')
                    self.send_header('Content-Length',str(len(body)))
                    self.end_headers(); self.wfile.write(body)
                elif not action: self.send_json(catalog_web.view(task_id))
                else: raise ValueError('Unknown catalog endpoint')
            except (ValueError,FileNotFoundError,KeyError) as error:
                self.send_json(dict(error=str(error)),400)
            return
        if path == "/api/interactive":
            self.send_json({"tasks": interactive.tasks(), "candidates": interactive.CANDIDATES, "token": SESSION_TOKEN})
            return
        if path.startswith("/api/interactive/"):
            try:
                task_id, action = path.removeprefix("/api/interactive/").split("/", 1)
                if action == "logs":
                    self.send_json(interactive.logs(task_id))
                elif action.startswith('artifact/'):
                    file = interactive.artifact(task_id, action.removeprefix('artifact/'))
                    body = file.read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/octet-stream')
                    self.send_header('Content-Disposition', f'attachment; filename="{file.name}"')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif action == "download":
                    task = interactive.load(task_id)
                    if task['state'] != 'completed':
                        raise ValueError('No completed report yet')
                    body = json.dumps(task, ensure_ascii=False, indent=2).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json; charset=utf-8')
                    self.send_header('Content-Disposition', f'attachment; filename={task_id}-report.json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    raise ValueError('Unknown interactive endpoint')
            except (ValueError, FileNotFoundError, KeyError) as error:
                self.send_json({'error': str(error)}, 400)
            return
        if path == "/api/summary":
            try:
                index = load_json(INDEX_PATH)
                self.send_json(index)
            except FileNotFoundError:
                self.send_json({"error": "No automated evidence index is available yet."}, HTTPStatus.NOT_FOUND)
            return
        if path == "/api/tasks":
            if not WORKFLOW_STORE.is_file():
                self.send_json({"schema_version": "0.1.0", "tasks": []})
                return
            self.send_json(load_json(WORKFLOW_STORE))
            return
        if path == "/api/intake":
            self.send_json(load_intake())
            return
        if path == "/api/report":
            if not REPORT_PATH.is_file():
                self.send_json({"error": "The latest verification report has not been generated."}, HTTPStatus.NOT_FOUND)
                return
            body = REPORT_PATH.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/markdown; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=latest_verification_report.md")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith("/api/run/"):
            run_id = path.removeprefix("/api/run/")
            try:
                self.send_json(load_json(safe_result_path(run_id)))
            except ValueError as error:
                self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
            except FileNotFoundError:
                self.send_json({"error": "Run result not found."}, HTTPStatus.NOT_FOUND)
            return
        if path == "/":
            self.path = "/index.html"
        super().do_GET()

    def do_POST(self) -> None:
        path = unquote(urlparse(self.path).path)
        # Reject cross-site forms/fetches; local binding alone is not a write guard.
        host = self.headers.get('Host', '')
        origin = self.headers.get('Origin')
        if host not in ('127.0.0.1:8765', 'localhost:8765') or origin and origin not in ('http://127.0.0.1:8765', 'http://localhost:8765'):
            self.send_json({'error': 'Local same-origin requests only'}, 403)
            return
        if path.startswith('/api/catalog/'):
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=65536: raise ValueError('Request must be between 1 and 65536 bytes')
                body=self.rfile.read(length)
                if self.headers.get('X-Review-Token')!=SESSION_TOKEN:
                    self.send_json({'error':'Missing session token'},403); return
                data=json.loads(body)
                action=path.removeprefix('/api/catalog/')
                if action=='create': result=catalog_web.start(data['candidate'],data.get('mode','fresh'),data.get('source_task_id'))
                else:
                    task_id,verb=action.split('/',1)
                    if verb=='plan': result=catalog_web.edit(task_id,data['draft'],data['reason'])
                    elif verb=='decision': result=catalog_web.decide(task_id,data['plan_hash'],data['reviewer'],data['note'],data['approve'])
                    else: raise ValueError('Unknown catalog action')
                self.send_json(result,202)
            except (ValueError,KeyError,TypeError,FileNotFoundError) as error:
                self.send_json({'error':str(error)},400)
            return
        if path.startswith('/api/interactive/'):
            try:
                if self.headers.get('X-Review-Token') != SESSION_TOKEN:
                    self.send_json({'error': 'Missing session token'}, 403)
                    return
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 16384:
                    raise ValueError('Invalid request size')
                data = json.loads(self.rfile.read(length))
                action = path.removeprefix('/api/interactive/')
                if action == 'analyze':
                    result = interactive.start(data['candidate'])
                elif action == 'propose':
                    result = interactive.propose_again(data['task_id'])
                elif action == 'prepare':
                    result = interactive.prepare(data['task_id'], data['argv'], data['artifacts'], data['fixture'], data['reason'])
                elif action == 'decide':
                    if not isinstance(data['approve'], bool):
                        raise ValueError('Approval must be a boolean')
                    result = interactive.decide(data['task_id'], data['plan_hash'], data['reviewer'], data['note'], data['approve'])
                else:
                    raise ValueError('Unknown action')
                self.send_json(result, 202)
            except (ValueError, KeyError, TypeError, FileNotFoundError) as error:
                self.send_json({'error': str(error)}, 400)
            return
        if path != "/api/intake":
            self.send_json({"error": "Unknown API endpoint."}, HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 16_384:
                raise ValueError("Submission size must be between 1 and 16384 bytes.")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            paper_url = str(payload.get("paper_url", "")).strip()
            repository_url = str(payload.get("repository_url", "")).strip()
            note = str(payload.get("note", "")).strip()
            if not paper_url.startswith(("https://", "http://")):
                raise ValueError("A paper URL starting with http:// or https:// is required.")
            if not repository_url.startswith(("https://github.com/", "http://github.com/")):
                raise ValueError("A GitHub repository URL is required.")
            if len(note) > 1000:
                raise ValueError("The optional note must be 1000 characters or fewer.")
            store = load_intake()
            submission = {
                "submission_id": f"PCV-INTAKE-{uuid.uuid4().hex[:8].upper()}",
                "paper_url": paper_url,
                "repository_url": repository_url,
                "note": note or None,
                "state": "submitted_for_review",
                "created_at": utc_now(),
                "notice": "Links are recorded only. No repository has been cloned, downloaded, or executed.",
            }
            store["submissions"].append(submission)
            INTAKE_PATH.parent.mkdir(parents=True, exist_ok=True)
            INTAKE_PATH.write_text(json.dumps(store, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            self.send_json(submission, HTTPStatus.CREATED)
        except (ValueError, json.JSONDecodeError) as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)


def main() -> None:
    host, port = "127.0.0.1", 8765
    server = ThreadingHTTPServer((host, port), DashboardHandler)
    print(f"Paper-code verification dashboard: http://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
