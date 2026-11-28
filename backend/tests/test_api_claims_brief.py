"""Read-only claims / relations / brief endpoints."""

import asyncio

from app.db.models import Brief, Claim, ClaimRelation, Evidence, Mission, Paper, ResearchRun
from tests.test_api import client, make_app


def seed(app):
    f = app.state.services.session_factory
    with f() as s:
        m = Mission(name="m", research_question="q")
        s.add(m)
        s.flush()
        p1 = Paper(external_id="1", source="arxiv", title="P1")
        p2 = Paper(external_id="2", source="arxiv", title="P2")
        p3 = Paper(external_id="3", source="arxiv", title="P3")
        s.add_all([p1, p2, p3])
        s.flush()
        c1 = Claim(paper_id=p1.id, mission_id=m.id, claim_text="A beats B")
        c2 = Claim(paper_id=p2.id, mission_id=m.id, claim_text="B beats A")
        s.add_all([c1, c2])
        s.flush()
        s.add_all([
            Evidence(claim_id=c1.id, paper_id=p1.id, excerpt="real quote",
                     verification_status="VERIFIED"),
            Evidence(claim_id=c1.id, paper_id=p1.id, excerpt="made up",
                     verification_status="UNVERIFIED"),
        ])
        # The DB forbids duplicate pairs, so give relations 5 distinct partners.
        others = [c2] + [Claim(paper_id=p2.id, mission_id=m.id, claim_text="B beats A")
                         for _ in range(4)]
        s.add_all(others[1:])
        s.flush()
        for i, other in enumerate(others):
            s.add(ClaimRelation(claim_id_a=c1.id, claim_id_b=other.id, relation_type="CONTRADICTS",
                                explanation=f"e{i}", confidence=0.4))
        run = ResearchRun(mission_id=m.id)
        run2 = ResearchRun(mission_id=m.id)
        s.add_all([run, run2])
        s.flush()
        s.add(Brief(mission_id=m.id, run_id=run.id, content="# Brief"))
        s.commit()
        return {"p1": p1.id, "p2": p2.id, "p3": p3.id, "run": run.id, "run2": run2.id}


def get(app, url):
    async def go():
        async with client(app) as c:
            return await c.get(url)
    return asyncio.run(go())


def test_claims_with_evidence_keep_unverified(tmp_path):
    app = make_app(tmp_path)
    ids = seed(app)
    r = get(app, f"/api/papers/{ids['p1']}/claims")
    assert r.status_code == 200
    ev = r.json()[0]["evidence"]
    assert {e["verification_status"] for e in ev} == {"VERIFIED", "UNVERIFIED"}
    assert next(e for e in ev if e["excerpt"] == "made up")["verification_status"] == "UNVERIFIED"


def test_claims_empty_and_404(tmp_path):
    app = make_app(tmp_path)
    ids = seed(app)
    assert get(app, f"/api/papers/{ids['p3']}/claims").json() == []
    assert get(app, "/api/papers/9999/claims").status_code == 404


def test_relations_shape_and_potential_label(tmp_path):
    app = make_app(tmp_path)
    seed(app)
    rows = get(app, "/api/relations").json()
    assert len(rows) == 5
    assert rows[0]["claim_a_text"] == "A beats B" and rows[0]["claim_b_text"] == "B beats A"
    assert {x["verification_status"] for x in rows} == {"POTENTIAL"}


def test_relations_label_is_from_db_only(tmp_path):
    app = make_app(tmp_path)
    seed(app)
    with app.state.services.session_factory() as s:
        s.get(ClaimRelation, 1).verification_status = "CONFIRMED"
        s.commit()
    rows = {x["id"]: x["verification_status"] for x in get(app, "/api/relations").json()}
    assert rows[1] == "CONFIRMED" and rows[2] == "POTENTIAL"


def test_relations_paging_cap_and_filter(tmp_path):
    app = make_app(tmp_path)
    ids = seed(app)
    assert len(get(app, "/api/relations?limit=2").json()) == 2
    assert len(get(app, "/api/relations?limit=2&offset=4").json()) == 1
    assert len(get(app, "/api/relations?limit=0").json()) == 1  # floor of 1
    assert len(get(app, "/api/relations?limit=99999").json()) == 5  # capped, no error
    assert len(get(app, f"/api/relations?paper_id={ids['p2']}").json()) == 5
    assert get(app, f"/api/relations?paper_id={ids['p3']}").json() == []


def test_relations_page_size_hard_cap(tmp_path):
    app = make_app(tmp_path)
    seed(app)
    with app.state.services.session_factory() as s:
        base = s.get(Claim, 1)
        extra = [Claim(paper_id=base.paper_id, mission_id=base.mission_id, claim_text=f"x{i}")
                 for i in range(210)]
        s.add_all(extra)
        s.flush()
        s.add_all(ClaimRelation(claim_id_a=base.id, claim_id_b=c.id, relation_type="RELATED")
                  for c in extra)
        s.commit()
    assert len(get(app, "/api/relations?limit=99999").json()) == 200


def test_run_brief(tmp_path):
    app = make_app(tmp_path)
    ids = seed(app)
    r = get(app, f"/api/runs/{ids['run']}/brief")
    assert r.status_code == 200 and r.json()["content"] == "# Brief"
    assert get(app, f"/api/runs/{ids['run2']}/brief").status_code == 404
    assert get(app, "/api/runs/9999/brief").status_code == 404
