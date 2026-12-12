"""REST: 칸반 뷰의 실행 목록과 채팅 3축의 스레드 목록(부록 F의 M2 표, C.1)."""
from __future__ import annotations

from .. import rest
from ..runner import engine, inbox, threads
from ..runner.reconcile import reconcile
from ..state import projects, versions
from ..state.workspace import Workspace

router = rest.new_router()


@router.get("/projects/{project_id}/board")
def get_board(project_id: str):
    """칸반 뷰가 그릴 실행들(카드 없는 실행 포함). 열은 화면이 고른다: `tag` 가 있으면 내 차례, 없으면 실행 상태(부록 C.1)."""
    projects.load(project_id)
    reconcile(rest.board())
    waiting = inbox.items(project_id)
    tags = {item["ref"]["id"]: item["tag"] for item in waiting if item["ref"]["kind"] == "run"}
    tags.update({item["run_id"]: "approval" for item in waiting if item["tag"] == "approval" and item["run_id"]})
    made: dict[str, list[dict]] = {}
    for item in versions.list_versions(Workspace(project_id)):
        if item["run_id"]:
            made.setdefault(item["run_id"], []).append({key: item[key] for key in ("artifact_id", "version", "type", "title", "status")})
    return {"cards": [
        {"run_id": run["id"], "project_id": project_id, "playbook_id": run["playbook_id"], "agent": run["agent"],
         "origin": run["origin"], "status": run["status"], "step": run["current_step"], "reason": run["reason"],
         "tag": tags.get(run["id"]), "kanban_task_id": run["kanban_task_id"], "artifacts": made.get(run["id"], []),
         "started_at": run["started_at"], "updated_at": run["updated_at"], "ended_at": run["ended_at"]}
        for run in engine.list_runs(project_id)]}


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
    return {"threads": sorted(found, key=lambda link: link["created_at"] or "", reverse=True)}
