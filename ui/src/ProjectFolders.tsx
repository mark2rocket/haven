import { useContext, useEffect, useRef, useState } from 'react'
import type { Folder, Folders } from './model'
import { Service, Wait } from './state'

function When({ at }: { at: string }) {
  return <time dateTime={at}>{new Date(at).toLocaleString('ko-KR')}</time>
}

function FolderFailure({ message }: { message: string }) {
  return <p role="alert">폴더에 쓰지 못했습니다. {message}</p>
}

function ProjectStatus({ item, busy, retry }: { item: Folder; busy: boolean; retry: () => void }) {
  const failure = item.last_error
  return (
    <article className="hv-sheet" aria-label={item.name}>
      <div className="hv-between">
        <h3>{item.name}</h3>
        {item.pending && <span className="hv-chip" role="status">갱신 대기</span>}
      </div>
      <p>
        {item.filled_at ? <>마지막으로 채운 때 <When at={item.filled_at} /></> : '아직 채운 적이 없습니다.'}
        {' · 파일 '}{item.file_count}개
      </p>
      {failure && (
        <div className="hv-between">
          <div className="hv-stack">
            <FolderFailure message={failure.message} />
            <p className="hv-meta">실패한 때 <When at={failure.at} /> · 작업과 승인은 그대로 진행됩니다.</p>
          </div>
          <button disabled={busy} onClick={retry}>다시 시도</button>
        </div>
      )}
      {item.preserved.length > 0 && (
        <div className="hv-stack">
          <strong>그대로 둔 파일</strong>
          <ul>{item.preserved.map(path => <li key={path}>{path}</li>)}</ul>
          <p className="hv-meta">직접 고친 파일은 덮지 않습니다. 옮기거나 지우면 다시 만듭니다.</p>
        </div>
      )}
    </article>
  )
}

export function ProjectFolders({ project = null }: { project?: string | null }) {
  const { host, tick } = useContext(Service)
  const [folders, setFolders] = useState<Folders>()
  const [attempt, reload] = useState(0)
  const [readError, setReadError] = useState('')
  const [draft, setDraft] = useState('')
  const [progress, setProgress] = useState('')
  const [error, setError] = useState('')
  const busy = !!progress
  const writing = useRef(false)
  const revision = useRef(0)
  const retry = () => reload(n => n + 1)

  function apply(next: Folders) {
    setReadError('')
    // 옛 위치는 PUT 응답에만 있다. 같은 위치를 다시 읽거나 채워도 안내를 유지한다.
    setFolders(last => last?.root === next.root && last.previous_kept && !next.previous_kept
      ? { ...next, previous_root: last.previous_root, previous_kept: true }
      : next)
  }

  useEffect(() => {
    if (writing.current) return
    const started = revision.current
    let active = true
    const current = () => active && !writing.current && revision.current === started
    host.request<Folders>('/folders').then(next => {
      if (current()) apply(next)
    }, e => {
      if (current()) setReadError(e.message)
    })
    return () => { active = false }
  }, [host, tick, attempt])

  useEffect(() => {
    if (busy || !folders?.projects.some(p => p.pending || p.last_error)) return
    const timer = setTimeout(retry, 2000)
    return () => clearTimeout(timer)
  }, [folders, busy, readError])

  async function act(label: string, work: () => Promise<Folders | null>) {
    if (writing.current) return
    writing.current = true
    setProgress(label)
    setError('')
    let result: Folders | null = null
    try {
      result = await work()
      if (result) apply(result)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      revision.current++
      writing.current = false
      setProgress('')
      // 취소·거절·열기는 새 상태를 주지 않으므로 동작 중 놓친 변경을 다시 읽는다.
      if (!result) retry()
    }
  }

  const change = () => act(host.changeFolder ? '폴더 고르는 중…' : '위치 바꾸는 중…', async () => {
    if (host.changeFolder) {
      const stop = host.onFolderPicked?.(() => setProgress('위치 바꾸는 중…'))
      try {
        const picked = await host.changeFolder()
        if (!picked) return null
        if ('error' in picked) throw Error(picked.error)
        return picked.folders
      } finally {
        stop?.()
      }
    }
    const result = await host.request<Folders>('/folders', 'PUT', { root: draft })
    setDraft('')
    return result
  })
  const refill = (slug?: string) => act('사본을 다시 채우는 중…', () =>
    host.request<Folders>('/folders/refill', 'POST', slug ? { project: slug } : {}))

  if (!folders) return <Wait resource={{ error: readError, retry }} />
  const settings = project === null
  const item = folders.projects.find(row => row.project === project)
  const path = settings ? folders.root : item?.path
  const ready = settings ? folders.projects.some(row => row.path && row.filled_at) : item?.filled_at
  const reason = !settings && !item ? '프로젝트 폴더를 찾을 수 없습니다.'
    : !ready ? '아직 채운 적이 없습니다.' : !path ? '폴더 위치가 정해지지 않았습니다.' : ''
  const openButton = host.openFolder && (
    <button disabled={busy || !!reason} onClick={() => act('폴더 여는 중…', async () => {
      const message = await host.openFolder!(project)
      if (message) throw Error(message)
      return null
    })}>폴더 열기</button>
  )
  return (
    <section className="hv-section" aria-label="프로젝트 폴더">
      <div className="hv-between">
        <div className="hv-actions">
          {settings ? <h2>프로젝트 폴더</h2> : <strong>프로젝트 폴더</strong>}
          {path && (settings || !host.openFolder) && <code>{path}</code>}
          {!settings && item?.pending && <span className="hv-chip">갱신 대기</span>}
          {reason && <span className="hv-meta">{reason}</span>}
        </div>
        <div className="hv-actions">
          {settings && host.changeFolder && <button disabled={busy} onClick={change}>위치 바꾸기</button>}
          {openButton}
        </div>
      </div>
      {!settings && item?.last_error && <FolderFailure message={item.last_error.message} />}
      {settings && <>
        <p>결과의 사본이 프로젝트별로 쌓입니다. 원본은 앱 안에 있습니다. 이 폴더의 파일을 고쳐도 앱에는 반영되지 않습니다.</p>
        <p className="hv-meta">위치를 바꿔도 옛 폴더는 그대로 남습니다.</p>
        {!host.changeFolder && (
          <form onSubmit={e => { e.preventDefault(); void change() }}>
            <label>새 위치
              <input aria-label="새 위치" required value={draft} placeholder="절대 경로 또는 ~/로 시작하는 경로"
                disabled={busy} onChange={e => setDraft(e.target.value)} />
            </label>
            <div><button disabled={busy || !draft.trim()}>위치 바꾸기</button></div>
          </form>
        )}
        {folders.previous_kept && folders.previous_root && (
          <p role="status">옛 폴더를 그대로 두었습니다. <code>{folders.previous_root}</code></p>
        )}
        {folders.recovered && <p role="status">파일 목록을 복구했습니다.</p>}
        <div><button disabled={busy} onClick={() => refill()}>지금 다시 채우기</button></div>
      </>}
      {progress && <p role="status">{progress}</p>}
      {error && <p role="alert">{error}</p>}
      {readError && <Wait resource={{ error: readError, retry }} />}
      {settings && folders.projects.map(row => (
        <ProjectStatus key={row.project} item={row} busy={busy} retry={() => refill(row.project)} />
      ))}
    </section>
  )
}
