"""The demo seed: users and sample resume data, as the evaluator's screens will read them."""
import importlib.util
from pathlib import Path

from fastapi.testclient import TestClient

from app.services import evaluation
from app.services.matching import REQUIREMENT_CREDIT

_spec = importlib.util.spec_from_file_location("seed_demo", Path(__file__).resolve().parents[2] / "scripts" / "seed_demo.py")
seed = importlib.util.module_from_spec(_spec)  # type: ignore[arg-type]
_spec.loader.exec_module(seed)  # type: ignore[union-attr]


def test_seed_gives_the_evaluator_sample_resumes_and_a_finished_comparison(client: TestClient) -> None:
    seed.main()
    seed.main()  # running it again adds nothing
    token = client.post("/api/auth/login", json={"email": "evaluator@demo.local", "password": seed.PASSWORD}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    rows = {r["candidate_email"]: r for r in client.get("/api/resumes", headers=headers).json()}
    assert set(rows) == {"candidate@demo.local", "sample.candidate@demo.local"}
    assert rows["sample.candidate@demo.local"]["latest"] is None  # one row shows "not compared yet"
    compared = rows["candidate@demo.local"]
    assert compared["filename"].startswith("sample-") and compared["github_links"] == ["https://github.com/sample-candidate/shop-api"]
    assert compared["comparisons"] == 1 and compared["latest"]["status"] == "done"
    assert client.get(f"/api/resumes/{compared['id']}/file", headers=headers).status_code == 200  # the file is really there

    shown = client.get(f"/api/comparisons/{compared['latest']['id']}", headers=headers).json()
    result = shown["result"]
    # The sample scores follow the same formulas as real ones.
    requirements = result["jd"]["requirements"]
    assert shown["jd_score"] == round(100 * sum(REQUIREMENT_CREDIT[r["status"]] for r in requirements) / len(requirements), 1)
    assert shown["github_score"] == evaluation.authenticity(result["claims"])["score"]
    for quote in [t["resume_quote"] for t in result["jd"]["tech_stack"]] + [r["resume_quote"] for r in requirements]:
        assert quote in client.get(f"/api/resumes/{compared['id']}", headers=headers).json()["text"].replace("\n", " ") or not quote
    [repo] = result["repositories"]
    for entry in [*repo["tech"], *repo["claims"], *repo["implementation"]]:
        for c in entry["citations"]:  # every reference opens real lines in the sample code
            assert any(e["file_path"] == c["file_path"] and e["start_line"] <= c["start_line"] <= c["end_line"] <= e["end_line"] for e in repo["evidence"])
