"""Create the demo users and the sample resume data. Safe to run more than once."""
import io
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy import select  # noqa: E402

from app.core.security import hash_password  # noqa: E402
from app.db.models import Resume, ResumeComparison, User  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.services import documents, matching, storage  # noqa: E402

PASSWORD = "Demo@123"
USERS = [("Demo Evaluator", "evaluator"), ("Demo Candidate", "candidate"), ("Demo Admin", "admin"),
         ("Priya Sharma (sample)", "sample.candidate")]

# --- Sample data: shows the evaluator what an uploaded resume and a finished comparison look like.
# Everything here is invented, including the repository and its code. Filenames start with "sample-".
SAMPLE_RESUMES = {
    "candidate@demo.local": ("sample-resume-demo-candidate.docx", [
        "Demo Candidate", "Backend Engineer",
        "Skills: Python, FastAPI, PostgreSQL, bcrypt, pytest.",
        "Projects",
        "Shop API - built a REST API for an online shop with FastAPI and PostgreSQL.",
        "Implemented password hashing with bcrypt and a fresh salt for every password.",
        "Wrote order handling that reserves stock before an order is confirmed.",
        "Code: https://github.com/sample-candidate/shop-api",
    ]),
    "sample.candidate@demo.local": ("sample-resume-priya-sharma.docx", [
        "Priya Sharma", "Frontend Engineer",
        "Skills: TypeScript, React, Tailwind CSS, Vitest.",
        "Built a dashboard for warehouse staff with React and TypeScript.",
        "Code: https://github.com/sample-priya/warehouse-dashboard",
    ]),
}
SAMPLE_JD = ("Backend Engineer at Company X.\nRequirements: strong Python; building REST APIs with FastAPI; PostgreSQL; "
             "secure password storage; Docker and Kubernetes in production; 3+ years of experience.")
_AUTH = {"file_path": "shop/auth.py", "start_line": 6, "end_line": 8}
_ORDERS = {"file_path": "shop/orders.py", "start_line": 12, "end_line": 16}
_DEPS = {"file_path": "pyproject.toml", "start_line": 7, "end_line": 11}
_CLAIMS = [
    {"claim": "Implemented password hashing with bcrypt and a fresh salt", "status": "supported",
     "note": "hash_password generates a salt and hashes with bcrypt.", "citations": [_AUTH]},
    {"claim": "Wrote order handling that reserves stock before confirming", "status": "supported",
     "note": "create_order calls reserve_item for every item before confirming.", "citations": [_ORDERS]},
    {"claim": "Built a REST API with FastAPI and PostgreSQL", "status": "unverified",
     "note": "FastAPI is a dependency, but no PostgreSQL connection was found in the code that was read.", "citations": []},
]
SAMPLE_RESULT = {
    "jd": {
        "summary": "Sample result. The resume covers the Python, FastAPI and PostgreSQL requirements and secure password "
                   "storage. It does not mention Docker, Kubernetes or years of experience.",
        "tech_stack": [
            {"name": "Python", "in_jd": True, "in_resume": True, "resume_quote": "Skills: Python, FastAPI, PostgreSQL, bcrypt, pytest."},
            {"name": "FastAPI", "in_jd": True, "in_resume": True, "resume_quote": "built a REST API for an online shop with FastAPI and PostgreSQL"},
            {"name": "PostgreSQL", "in_jd": True, "in_resume": True, "resume_quote": "FastAPI and PostgreSQL"},
            {"name": "Docker", "in_jd": True, "in_resume": False, "resume_quote": ""},
            {"name": "Kubernetes", "in_jd": True, "in_resume": False, "resume_quote": ""},
            {"name": "bcrypt", "in_jd": False, "in_resume": True, "resume_quote": "password hashing with bcrypt"},
            {"name": "pytest", "in_jd": False, "in_resume": True, "resume_quote": "pytest"},
        ],
        "requirements": [
            {"requirement": "Strong Python", "status": "matched", "resume_quote": "Skills: Python, FastAPI, PostgreSQL, bcrypt, pytest.", "explanation": "Python is the main language of every project listed."},
            {"requirement": "Building REST APIs with FastAPI", "status": "matched", "resume_quote": "built a REST API for an online shop with FastAPI and PostgreSQL", "explanation": "The Shop API project is exactly this."},
            {"requirement": "PostgreSQL", "status": "partial", "resume_quote": "FastAPI and PostgreSQL", "explanation": "Named, but nothing says how it was used."},
            {"requirement": "Secure password storage", "status": "matched", "resume_quote": "Implemented password hashing with bcrypt and a fresh salt for every password.", "explanation": "Salted bcrypt hashing is described."},
            {"requirement": "Docker and Kubernetes in production", "status": "missing", "resume_quote": "", "explanation": "Neither is mentioned."},
            {"requirement": "3+ years of experience", "status": "missing", "resume_quote": "", "explanation": "The resume gives no dates or durations."},
        ],
        "claims": [{"claim": c["claim"], "resume_quote": ""} for c in _CLAIMS],
    },
    "claims": [c | {"repository": "sample-candidate/shop-api"} for c in _CLAIMS],
    "repositories": [{
        "url": "https://github.com/sample-candidate/shop-api", "name": "sample-candidate/shop-api", "commit_sha": "5a3f1e0c9d2b7a64",
        "summary": "A small shop backend: password handling, orders and stock, written in Python.",
        "languages": {"python": 1840, "javascript": 210},
        "tech": [{"name": "Python", "citations": [_AUTH]}, {"name": "FastAPI", "citations": [_DEPS]},
                 {"name": "bcrypt", "citations": [_AUTH]}, {"name": "pytest", "citations": [_DEPS]}],
        "claims": _CLAIMS,
        "implementation": [
            {"topic": "Framework", "detail": "The API is built on FastAPI, declared as a dependency in pyproject.toml.", "citations": [_DEPS]},
            {"topic": "Key logic", "detail": "hash_password in shop/auth.py salts each password with bcrypt.gensalt before hashing.", "citations": [_AUTH]},
            {"topic": "Key logic", "detail": "create_order in shop/orders.py reserves every item and only then marks the order confirmed.", "citations": [_ORDERS]},
            {"topic": "Testing", "detail": "pytest is the test runner, listed with the development dependencies.", "citations": [_DEPS]},
        ],
        "evidence": [
            {"chunk_id": "sample-auth", "repo_id": "sample", "commit_sha": "5a3f1e0c9d2b7a64", "file_path": "shop/auth.py", "start_line": 5, "end_line": 8,
             "symbol_name": "hash_password", "chunk_type": "function", "language": "python", "rank": 0, "found_by": [], "ranks": {},
             "content": "def hash_password(plain: str) -> bytes:\n    if len(plain) < 8:\n        raise ValueError('password too short')\n    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt())"},
            {"chunk_id": "sample-orders", "repo_id": "sample", "commit_sha": "5a3f1e0c9d2b7a64", "file_path": "shop/orders.py", "start_line": 10, "end_line": 17,
             "symbol_name": "create_order", "chunk_type": "function", "language": "python", "rank": 0, "found_by": [], "ranks": {},
             "content": "def create_order(shelf, items):\n    order = {'items': [], 'confirmed': False}\n    for item in items:\n        reserve_item(shelf, item)\n        order['items'].append(item)\n    order['confirmed'] = True\n    return order\n"},
            {"chunk_id": "sample-deps", "repo_id": "sample", "commit_sha": "5a3f1e0c9d2b7a64", "file_path": "pyproject.toml", "start_line": 6, "end_line": 12,
             "symbol_name": None, "chunk_type": "config", "language": "config", "rank": 0, "found_by": [], "ranks": {},
             "content": "[project]\ndependencies = [\n    \"fastapi\",\n    \"bcrypt\",\n]\n[dependency-groups]\ndev = [\"pytest\"]"},
        ],
    }],
}


def _docx(paragraphs: list[str]) -> bytes:
    """A minimal Word document that Word and our own reader both open."""
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p>' for text in paragraphs)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                         '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        archive.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{w}"><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def seed_samples(db) -> None:  # type: ignore[no-untyped-def]
    """One sample resume per sample candidate, and one finished comparison. Skipped for anyone who has a resume."""
    evaluator = db.scalar(select(User).where(User.email == "evaluator@demo.local"))
    for email, (filename, paragraphs) in SAMPLE_RESUMES.items():
        candidate = db.scalar(select(User).where(User.email == email))
        if candidate is None or db.scalar(select(Resume.id).where(Resume.candidate_id == candidate.id)):
            continue
        document = documents.read_document(_docx(paragraphs), filename, documents.DOCX)
        resume = Resume(candidate_id=candidate.id, filename=document.filename, content_type=document.content_type,
                        size_bytes=document.size_bytes, sha256=document.sha256, text=document.text, version=1,
                        storage_key=storage.save("resumes", document.extension, document.data),
                        github_links=matching.github_links(document.text))
        db.add(resume)
        db.flush()
        if email == "candidate@demo.local" and evaluator is not None:
            db.add(ResumeComparison(
                resume_id=resume.id, evaluator_id=evaluator.id, jd_title="Backend Engineer (sample data)", jd_text=SAMPLE_JD,
                with_github=True, repo_urls=resume.github_links, status="done", jd_score=58.3, github_score=83.3,
                result=SAMPLE_RESULT, provenance={"provider": "sample data", "model": "not produced by a model"},
                completed_at=datetime.now(timezone.utc)))
        print(f"Created sample resume for {email}")
    db.commit()


def main() -> None:
    with SessionLocal() as db:
        for name, role in USERS:
            email = f"{role}@demo.local"
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(User(name=name, email=email, role=role.removeprefix("sample."), password_hash=hash_password(PASSWORD)))
                print(f"Created {email}")
        db.commit()
        seed_samples(db)
    print(f"Demo users ready. Password for all of them: {PASSWORD}")


if __name__ == "__main__":
    main()
