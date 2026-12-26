"""REST: 작업 보드의 실행 목록과 채팅 3축의 스레드 목록(부록 F의 M2 표, C.1)."""
from __future__ import annotations

from .. import board_lanes, hermes_host, playbooks, rest
from ..runner import engine, inbox, threads
from ..runner.reconcile import reconcile
from ..state import artifacts, layout, projects, team_flow, versions
from ..state.workspace import Workspace

router = rest.new_router()


@router.get("/projects/{project_id}/board")
def get_board(project_id: str):
    """작업 보드가 그릴 실행들(카드 없는 실행 포함). 열·표시·내 차례는 board_lanes 가 정한다(부록 C.1)."""
    projects.load(project_id)
    kanban = rest.board()
    reconcile(kanban)
    waiting = inbox.items(project_id)
    tags = {item["ref"]["id"]: item["tag"] for item in waiting if item["ref"]["kind"] == "run"}
    tags.update({item["run_id"]: "approval" for item in waiting if item["tag"] == "approval" and item["run_id"]})
    made: dict[str, list[dict]] = {}
    for item in versions.list_versions(Workspace(project_id)):
        if item["run_id"]:
            made.setdefault(item["run_id"], []).append(artifacts.task_fields(item) | {key: item[key] for key in ("artifact_id", "version", "type", "title", "status")})
    with Workspace(project_id).read() as db:
        started = {row["run_id"] for row in db.execute(
            "SELECT DISTINCT run_id FROM step_result WHERE project_id=? AND status!='pending'", (project_id,))}
    runs = engine.list_runs(project_id, with_reviews=True)
    # 카드 상태(막힘 사유)는 끝나지 않은 실행만 읽는다.
    cards = {run["id"]: kanban.card_status(run["kanban_task_id"]) for run in runs
             if run["kanban_task_id"] and run["status"] in ("queued", "running")}
    return {"cards": [
        {**artifacts.task_fields(run), "run_id": run["id"], "project_id": project_id, "playbook_id": run["playbook_id"], "agent": run["agent"],
         "pipeline_name": run["pipeline_name"], "pipeline_archived": run["pipeline_archived"],
         "pipeline_unreadable": run["pipeline_unreadable"],
         "origin": run["origin"], "status": run["status"], "step": run["current_step"], "reason": run["reason"],
         **({"step_title": run["step_title"]} if "step_title" in run else {}),
         "tag": tags.get(run["id"]), "review": run["review"], "kanban_task_id": run["kanban_task_id"], "artifacts": made.get(run["id"], []),
         "started_at": run["started_at"], "updated_at": run["updated_at"], "ended_at": run["ended_at"],
         **board_lanes.place(run, card=cards.get(run["id"]), tag=tags.get(run["id"]), started=run["id"] in started)}
        for run in runs]}


@router.get("/projects/{project_id}/team-flow")
def get_team_flow(project_id: str, agent: str | None = None, artifact_id: str | None = None,
                  run_id: str | None = None, limit: int = 50, cursor: str | None = None):
    projects.load(project_id)
    if not 1 <= limit <= 100:
        raise ValueError("limit은 1~100이다")
    for value, name in ((agent, "담당 ID"), (artifact_id, "산출물 ID"), (run_id, "실행 ID")):
        if value is not None:
            layout.check_id(value, name)
    with Workspace(project_id).read() as db:
        db.execute("BEGIN")
        result = team_flow.page(db, project_id, agent=agent, artifact_id=artifact_id, run_id=run_id,
                                limit=limit, cursor=cursor)
    for item in result["items"]:
        if item["kind"] == "delegation" and not item["title"]:
            book = playbooks.find(item["playbook_id"])
            item["title"] = book.title if book else None
    return result


@router.get("/threads")
def list_threads(project: str | None = None, agent: str | None = None, artifact_id: str | None = None):
    """채팅 3축: 프로젝트(`project`), 에이전트(`agent`, 프로필 이름), 산출물(`artifact_id`)로 거른 세션 연결. 최근 것부터."""
    if project is not None:
        projects.load(project)
    found = []
    for meta in projects.list_all():
        if project is not None and meta["slug"] != project:
            continue
        for link in threads.list_links(meta["slug"]):
            if (agent is None or link["agent"] == agent) and (artifact_id is None or link["artifact_id"] == artifact_id):
                found.append({"project_id": meta["slug"], **link})
    direct: dict[str, set[str]] = {}
    for link in found:
        if link["direct"]:
            direct.setdefault(link["agent"], set()).add(link["session_id"])
    times = {profile: hermes_host.last_message_times(profile, ids) for profile, ids in direct.items()}
    for link in found:
        if link["direct"] and (stamp := times[link["agent"]].get(link["session_id"])) is not None:
            link["last_message_at"] = stamp
    return {"threads": sorted(found, key=lambda link: link["created_at"] or "", reverse=True)}
