"""사람이 설정하는 내 작업. 실행은 채팅에서만 시작한다."""
from fastapi import Body

from .. import agents, custom_tasks, settings
from ..pipeline_definitions import MAX_NAME, Conflict
from ..roster import load_roster
from . import as_object, error, new_router

router = new_router()


@router.get("/custom-tasks")
def list_tasks(include_archived: bool = False):
    tasks = custom_tasks.list_tasks(include_archived)
    for task in tasks:
        if not task.get("archived", True):
            task["member"] = custom_tasks.member(task["id"])
    return {"tasks": tasks,
            "agents": [{"id": a.id, "name": a.display_name} for a in load_roster().agents if not agents.held(a)],
            "read_types": custom_tasks.READ_TYPES,
            "limits": {"name": MAX_NAME, "instruction": settings.MAX_CUSTOM_INSTRUCTIONS,
                       "sections": custom_tasks.MAX_SECTIONS, "title": custom_tasks.MAX_TITLE}}


@router.get("/custom-tasks/{task_id}")
def get_task(task_id: str):
    return custom_tasks.get(task_id)


@router.post("/custom-tasks")
def create_task(body: dict = Body(...)):
    return custom_tasks.create(as_object(body))


def _change(key: str, body: dict, archive: bool | None = None):
    try:
        return custom_tasks.change(key, as_object(body), archive)
    except Conflict as conflict:
        return error(409, str(conflict), current_revision=conflict.revision)


@router.put("/custom-tasks/{task_id}")
def edit_task(task_id: str, body: dict = Body(...)):
    return _change(task_id, body)


@router.post("/custom-tasks/{task_id}/archive")
def archive_task(task_id: str, body: dict = Body(...)):
    return _change(task_id, body, True)


@router.post("/custom-tasks/{task_id}/restore")
def restore_task(task_id: str, body: dict = Body(...)):
    return _change(task_id, body, False)
