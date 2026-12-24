"""프로세스 사이 잠금. 같은 프로젝트의 상태 쓰기는 한 번에 하나만 한다(부록 G).

폴더 자체에 flock 을 건다. 잠금 파일을 따로 두지 않고, 잠근 프로세스가 죽으면 운영체제가 푼다.
flock 은 macOS·Linux 에 있다. Windows 는 MVP 대상이 아니다(PRD §1).
같은 스레드가 같은 폴더를 겹쳐 잠그면 멈추므로 겹쳐 부르지 않는다.
"""
from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def locked(directory: Path, *, wait: bool = True) -> Iterator[bool]:
    directory.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if wait:
                raise
            yield False
            return
        yield True
    finally:
        os.close(descriptor)  # 닫으면 잠금도 풀린다
