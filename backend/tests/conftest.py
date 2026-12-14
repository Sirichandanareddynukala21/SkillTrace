"""Test setup: SQLite instead of PostgreSQL, in-memory Chroma, a fake embedder, and no real LLM calls."""
import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

_TMP = Path(tempfile.mkdtemp()).resolve()
REPO_ROOT = _TMP / "repos"
GEMINI_KEY = "test-gemini-key-do-not-log-1234567890"
os.environ.update({
    "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
    "JWT_SECRET": "test-secret-that-is-at-least-32-bytes-long",
    "ALLOW_LOCAL_REPOS": "true",
    "LOCAL_REPO_ROOT": str(REPO_ROOT),
    "GEMINI_API_KEY": GEMINI_KEY,
    "CHROMA_URL": "",
    "LLM_LOCAL_ONLY": "false",
    "LLM_PRIMARY_PROVIDER": "gemini",
    "LLM_FALLBACK_PROVIDER": "ollama",
    "LOG_DIAGNOSTICS": "false",
    "EMBEDDING_MODEL": "fake-embedder",
    "EMBEDDING_VERSION": "test-v1",
    "RESEND_API_KEY": "",  # never the developer's real key: tests must not send email
    "EMAIL_FROM": "",
    "APP_BASE_URL": "https://app.test/",
    "UPLOAD_ROOT": str(_TMP / "uploads"),
    "MAX_UPLOAD_MB": "1",
})

import chromadb  # noqa: E402
import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db.models import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services import embeddings, llm, vector_store  # noqa: E402
from app.services.retrieval import tokenize  # noqa: E402

PASSWORD = "Demo@123"
REAL_GET_LLM = llm.get_llm.__wrapped__  # builds the chain from settings, uncached
# Words the fake embedder treats as the same concept, so a query can match code it shares no words with.
SYNONYMS = {"credentials": "password", "credential": "password", "protected": "hash", "bcrypt": "hash",
            "hashed": "hash", "basket": "cart"}


class FakeEmbedder:
    """Deterministic bag-of-concepts vectors. Stands in for CodeBERT so tests need no model download."""

    name = "fake-embedder"
    version = "test-v1"
    ready = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text in texts:
            vector = [0.0] * 64
            for token in tokenize(text):
                token = SYNONYMS.get(token, token)
                vector[sum(map(ord, token)) % 64] += 1.0
            norm = sum(v * v for v in vector) ** 0.5 or 1.0
            vectors.append([v / norm for v in vector])
        return vectors


@pytest.fixture(autouse=True)
def _fakes(monkeypatch: pytest.MonkeyPatch) -> None:
    store = vector_store.ChromaStore(chromadb.EphemeralClient())
    monkeypatch.setattr(embeddings, "get_embedder", lambda: FakeEmbedder())
    monkeypatch.setattr(vector_store, "get_store", lambda: store)

    def no_llm() -> llm.LLMClient:
        raise AssertionError("This test made an LLM call without installing a mock (use the `mock_llm` fixture).")

    monkeypatch.setattr(llm, "get_llm", no_llm)


@pytest.fixture()
def client() -> TestClient:
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    return TestClient(app, raise_server_exceptions=False)


def login(client: TestClient, role: str = "candidate", name: str = "asha") -> dict[str, str]:
    """Register (if needed) and sign in. Returns the Authorization header."""
    email = f"{name}@demo.local"
    client.post("/api/auth/register", json={"name": name, "email": email, "password": PASSWORD, "role": role})
    token = client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def git(repo: Path, *args: str) -> str:
    command = ["git", "-c", "user.name=Test", "-c", "user.email=test@demo.local", *args]
    return subprocess.run(command, cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


SAMPLE: dict[str, str | bytes] = {
    "auth.py": (
        "import bcrypt\nimport jwt\nfrom datetime import datetime\n\n\n"
        "def hash_password(plain):\n    salt = bcrypt.gensalt()\n    return bcrypt.hashpw(plain.encode(), salt)\n\n\n"
        "def verify_password(plain, hashed):\n    candidate = plain.encode()\n"
        "    return bcrypt.checkpw(candidate, hashed)\n\n\n"
        "class TokenService:\n    secret = 'dev'\n\n"
        "    def issue(self, user_id):\n        payload = {'sub': user_id}\n"
        "        return jwt.encode(payload, self.secret)\n\n"
        "    @staticmethod\n    def decode(token):\n        data = jwt.decode(token)\n        return data['sub']\n"
    ),
    "web/cart.js": (
        "export function addToCart(cart, item) {\n  cart.items.push(item);\n  return cart;\n}\n\n"
        "export const cartTotal = (cart) => {\n  const prices = cart.items.map((i) => i.price);\n"
        "  return prices.reduce((a, b) => a + b, 0);\n};\n\n"
        "export class Cart {\n  constructor() {\n    this.items = [];\n  }\n\n"
        "  clear() {\n    this.items = [];\n    return this;\n  }\n}\n"
    ),
    "README.md": "# Shop\n\nA small shop.\nIt has a cart.\n\n## Setup\n\nInstall things.\nRun it.\nDone.\n",
    "notes.xyz": "line one\nline two\nline three\nline four\n",
    ".env": "SECRET_TOKEN=supersecretvalue\nDB=postgres\nKEY=1\n",
    "deploy/id_rsa": "-----BEGIN KEY-----\nsupersecretvalue\n-----END KEY-----\n",
    "config/credentials.json": '{\n "password": "supersecretvalue",\n "user": "x"\n}\n',
    "dist/bundle.js": "function bundled() {\n  return 1;\n}\n",
    "web/app.min.js": "function a(){return 1}\nfunction b(){return 2}\nfunction c(){return 3}\n",
    "gen.py": "# AUTO-GENERATED by protoc - DO NOT EDIT\ndef generated_thing():\n    x = 1\n    return x\n",
    "logo.dat": b"\x89PNG\x00\x00binary\x00data",
}


# A project with enough substantial functions, across several files, to write eight questions about.
INTERVIEW_REPO: dict[str, str | bytes] = {
    "shop/auth.py": (
        "import bcrypt\nimport jwt\n\n\n"
        "def hash_password(plain):\n    if len(plain) < 8:\n        raise ValueError('too short')\n"
        "    salt = bcrypt.gensalt()\n    digest = bcrypt.hashpw(plain.encode(), salt)\n    return digest\n\n\n"
        "def verify_password(plain, hashed):\n    if not hashed:\n        return False\n"
        "    candidate = plain.encode()\n    matches = bcrypt.checkpw(candidate, hashed)\n    return matches\n\n\n"
        "def issue_token(user_id, secret):\n    if user_id is None:\n        raise ValueError('no user')\n"
        "    payload = {'sub': user_id}\n    token = jwt.encode(payload, secret)\n    return token\n"
    ),
    "shop/orders.py": (
        "from shop.auth import verify_password\nfrom shop.stock import reserve_item\n\n\n"
        "def create_order(user, items, shelf):\n    if not items:\n        raise ValueError('empty order')\n"
        "    for item in items:\n        reserve_item(shelf, item)\n    order = {'user': user, 'items': items}\n"
        "    return order\n\n\n"
        "def order_total(order, prices):\n    total = 0\n    for item in order['items']:\n"
        "        price = prices[item]\n        total += price\n    return total\n\n\n"
        "def cancel_order(order, password, hashed):\n    if not verify_password(password, hashed):\n"
        "        raise PermissionError('wrong password')\n    order['cancelled'] = True\n"
        "    order['items'] = []\n    return order\n"
    ),
    "shop/stock.py": (
        "class OutOfStock(Exception):\n    pass\n\n\n"
        "def reserve_item(shelf, item):\n    count = shelf.get(item, 0)\n    if count < 1:\n"
        "        raise OutOfStock(item)\n    shelf[item] = count - 1\n    return shelf[item]\n\n\n"
        "def restock_item(shelf, item, amount):\n    if amount <= 0:\n        raise ValueError('amount')\n"
        "    current = shelf.get(item, 0)\n    shelf[item] = current + amount\n    return shelf[item]\n"
    ),
    "web/cart.js": (
        "export function addToCart(cart, item) {\n  if (!item) {\n    throw new Error('no item');\n  }\n"
        "  cart.items.push(item);\n  cart.updated = Date.now();\n  return cart;\n}\n\n"
        "export function cartTotal(cart) {\n  let total = 0;\n  for (const item of cart.items) {\n"
        "    total += item.price;\n  }\n  return total;\n}\n"
    ),
    "tests/test_orders.py": (
        "def test_create_order_reserves_stock():\n    shelf = {'a': 1}\n    order = {'items': ['a']}\n"
        "    assert shelf['a'] == 1\n    assert order['items'] == ['a']\n    assert True\n"
    ),
    "README.md": "# Shop\n\nA small shop.\nIt takes orders.\n",
}


def smart_llm(request: httpx.Request) -> httpx.Response:
    """Plays the model for both prompts: writes a question about the seed chunk, or judges an answer."""
    prompt = json.loads(request.content)["messages"][-1]["content"]
    header = re.search(r"\[chunk (\w+)\] (\S+) lines (\d+)-(\d+)", prompt)
    assert header, "the prompt carries no evidence"
    chunk_id, path, start = header.group(1), header.group(2), int(header.group(3))
    if "Write ONE question" in prompt:
        symbol = re.search(r"(?:def|function|class)\s+(\w+)", prompt[header.end():])
        name = symbol.group(1) if symbol else path.rsplit("/", 1)[-1].split(".")[0]
        return chat_reply({
            "question": f"In {path.rsplit('/', 1)[-1]}, explain how {name} works and why it is written that way.",
            "type": re.search(r'of type "(\w+)"', prompt).group(1),
            "difficulty": re.search(r"at (\w+) difficulty", prompt).group(1),
            "key_identifiers": [name, "invented_identifier"], "reference_answer": f"{name} validates, then acts.",
            "rubric": [f"Names {name}", "Explains the validation step", "Explains what is returned"],
            "evidence_chunk_ids": [chunk_id, "not-a-real-chunk"],
        })
    answer = prompt.split("ANSWER:", 1)[1].split("Return JSON only", 1)[0].strip()
    points = len(re.findall(r"^\d+\. ", prompt.split("RUBRIC:", 1)[1].split("ANSWER:", 1)[0], re.MULTILINE))
    words = answer.split()
    real = {"file_path": path, "start_line": start, "end_line": start + 1}
    ghost = {"file_path": "ghost.py", "start_line": 1, "end_line": 9}
    verdicts = [
        {"point": 1, "verdict": "met", "candidate_said": " ".join(words[:4]), "citations": [real, ghost], "note": "ok"},
        {"point": 2, "verdict": "partial", "candidate_said": " ".join(words[:2]), "citations": [], "note": "vague"},
        {"point": 3, "verdict": "met", "candidate_said": "words the candidate never wrote", "citations": [real]},
    ]
    return chat_reply({
        "summary": "Covers the main idea.", "rubric": verdicts[:points],
        "observed": [{"text": "The function validates its input first.", "citations": [real]},
                     {"text": "Passwords are stored in a vault.", "citations": [ghost]}],
        "candidate_claims": [{"claim": " ".join(words[:4]), "status": "supported", "citations": [real]},
                             {"claim": "It uses md5.", "status": "contradicted", "citations": [ghost]}],
        "inferences": ["The author probably wanted early failure."],
        "strengths": ["Knows the entry point"], "gaps": ["Did not explain the return value"],
    })


@pytest.fixture()
def make_repo() -> Callable[..., Path]:
    """Create a committed git repository under the allowed local root."""

    def build(name: str, files: dict[str, str | bytes] | None = None) -> Path:
        repo = REPO_ROOT / name
        repo.mkdir(parents=True, exist_ok=True)
        if not (repo / ".git").exists():
            git(repo, "init", "-q", "-b", "main")
        for path, content in (SAMPLE if files is None else files).items():
            target = repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content if isinstance(content, bytes) else content.encode())
        git(repo, "add", "-A", "-f")
        git(repo, "commit", "-q", "-m", "work", "--allow-empty")
        return repo

    return build


def ingest(client: TestClient, headers: dict[str, str], repo: Path) -> dict[str, Any]:
    """Submit a local repository. TestClient runs the background job before returning."""
    res = client.post("/api/repos", json={"local_path": str(repo)}, headers=headers)
    assert res.status_code in (200, 202), res.text
    return client.get(f"/api/repos/{res.json()['id']}", headers=headers).json()


Handler = Callable[[httpx.Request], httpx.Response]


def chat_reply(content: Any, model: str = "test-model") -> httpx.Response:
    """A chat-completions response. Dicts are sent as JSON text, as a model in JSON mode would."""
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(200, json={
        "model": model, "choices": [{"message": {"content": text}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
    })


def make_llm(handler: Handler, max_retries: int = 1) -> llm.LLMClient:
    """The real client and providers, with HTTP replaced by `handler`."""
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return llm.LLMClient([
        llm.OpenAICompatProvider("gemini", "https://gemini.test/v1", "gemini-test", GEMINI_KEY, 5, http),
        llm.OpenAICompatProvider("ollama", "http://ollama.test/v1", "llama-test", "ollama", 5, http),
    ], max_retries, backoff_s=0)


@pytest.fixture()
def mock_llm(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], list[httpx.Request]]:
    """Install a mocked provider chain. Returns the list that collects every request sent."""

    def install(handler: Handler) -> list[httpx.Request]:
        sent: list[httpx.Request] = []

        def recording(request: httpx.Request) -> httpx.Response:
            sent.append(request)
            return handler(request)

        client = make_llm(recording)
        monkeypatch.setattr(llm, "get_llm", lambda: client)
        return sent

    return install


@pytest.fixture()
def workspace(client: TestClient, make_repo: Callable[..., Path],
              mock_llm: Callable[[Handler], list[httpx.Request]]) -> dict[str, Any]:
    """An evaluator with an ingested repository, a candidate, and the mocked model installed."""
    evaluator, candidate = login(client, "evaluator", "meera"), login(client, "candidate", "asha")
    repo = ingest(client, evaluator, make_repo("interview-shop", INTERVIEW_REPO))
    assert repo["status"] == "completed"
    return {"client": client, "evaluator": evaluator, "candidate": candidate, "repo": repo,
            "sent": mock_llm(smart_llm)}


def new_assessment(w: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body = {"title": "Shop backend", "description": "About your shop project", "repo_id": w["repo"]["id"],
            "duration_minutes": 30, "question_count": 8, **overrides}
    res = w["client"].post("/api/assessments", json=body, headers=w["evaluator"])
    assert res.status_code == 201, res.text
    return res.json()


def published_assessment(w: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    """Create, generate and publish. Returns the assessment detail (with questions)."""
    client, headers = w["client"], w["evaluator"]
    assessment = new_assessment(w, **overrides)
    assert client.post(f"/api/assessments/{assessment['id']}/generate-questions", headers=headers).status_code == 202
    assert client.post(f"/api/assessments/{assessment['id']}/publish", headers=headers).status_code == 200
    return client.get(f"/api/assessments/{assessment['id']}", headers=headers).json()


def assigned(w: dict[str, Any], assessment_id: str, email: str = "asha@demo.local") -> dict[str, Any]:
    res = w["client"].post(f"/api/assessments/{assessment_id}/assign", json={"candidate_email": email},
                           headers=w["evaluator"])
    assert res.status_code == 201, res.text
    return res.json()
