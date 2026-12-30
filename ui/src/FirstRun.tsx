import { useContext, useEffect, useState } from 'react'
import { TeamMode } from './TeamMode'
import { Service, Wait } from './state'
import type { Host } from './model'
import './first-run.css'

type Summary = Awaited<ReturnType<NonNullable<Host['setupSummary']>>>

export function FirstRun({ finish }: { finish: () => void }) {
  const { host } = useContext(Service)
  const [mode, setMode] = useState<'team' | 'solo'>()
  const [summary, setSummary] = useState<Summary>()
  const [error, report] = useState('')
  const [busy, setBusy] = useState(false)
  const [attempt, retry] = useState(0)
  useEffect(() => {
    if (!mode) return
    let active = true
    report('')
    host.setupSummary?.().then(
      data => { if (active) setSummary(data) },
      () => { if (active) report('설정 내용을 확인하지 못했습니다.') }
    )
    return () => { active = false }
  }, [host, mode, attempt])
  async function start() {
    if (!summary || busy) return
    setBusy(true)
    try {
      await host.begin?.(summary.autostart === true)
      finish()
    } catch {
      report('자동 시작 설정을 저장하지 못했습니다. 선택을 확인하고 다시 시도하세요.')
      setBusy(false)
    }
  }
  const step = mode ? 4 : 3
  return (
    <main className="hv-first">
      <div className="hv-steps" aria-live="polite">
        {[1, 2, 3, 4].map(n => <i key={n} data-on={n <= step} />)}
        <span>{step} / 4 {mode ? '완료' : '운용 방식'}</span>
      </div>
      {!mode ? <TeamMode finish={next => host.setupSummary ? setMode(next) : finish()} />
        : !summary ? <Wait resource={{ error, retry: () => retry(n => n + 1) }} />
        : <section className="hv-sheet">
          <h1>일을 위임할 준비가 끝났습니다</h1>
          <p className="hv-meta">{summary.sample ? '샘플 프로젝트에서 팀이 일하는 모습을 먼저 볼 수 있습니다.' : '새 프로젝트를 만들어 일을 위임할 수 있습니다.'}</p>
          <dl>
            <div><dt>AI 계정</dt><dd>{summary.account ? summary.account + (summary.unconfirmed ? ' · 로그인 확인 불가' : ' · 연결됨') : '연결 안 됨 · 화면 맨 위 메뉴 막대의 ‘AI 계정’에서 연결'}</dd></div>
            <div><dt>운용 방식</dt><dd>{mode === 'team' ? '팀 · 에이전트 4개' : '1인 · CMO 에이전트'}</dd></div>
            <div><dt>샘플 프로젝트</dt><dd>{summary.sample ? '준비됨' : '준비되지 않음'}</dd></div>
            <div><dt>승인 없이 밖으로 나가는 일</dt><dd>없음</dd></div>
          </dl>
          {summary.autostart !== null && <label className="hv-check">
            <input type="checkbox" checked={summary.autostart} disabled={busy}
              onChange={event => setSummary({ ...summary, autostart: event.target.checked })} />
            로그인할 때 Haven 시작 <span className="hv-meta">(예약한 일이 제때 돌게 합니다)</span>
          </label>}
          <div className="hv-actions">
            <button className="hv-primary" onClick={start} disabled={busy}>{busy ? '시작 중…' : 'Haven 시작'}</button>
          </div>
          {error && <p role="alert">{error}</p>}
          <p className="hv-notice">운용 방식은 이 컴퓨터에 저장합니다.{summary.autostart !== null && ' 자동 시작은 Haven 메뉴에서 바꿀 수 있습니다.'}</p>
        </section>}
    </main>
  )
}
