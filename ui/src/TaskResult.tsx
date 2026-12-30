import { useContext } from 'react'
import type { Detail, Labels, TaskInfo } from './model'
import { Sources } from './Research'

export function BasicChecks({ item }: { item?: TaskInfo }) {
  return item?.basic_checks_only ? <span className="hv-chip" style={{ justifySelf: 'start' }}>기본 검사만</span> : null
}

// 일반 산출물의 checked 표시 문구는 내 작업에 맞지 않는다.
export function resultStatus(labels: Labels, status: string, item?: TaskInfo) {
  return item?.basic_checks_only && status === 'checked' ? '기본 검사만' : labels[status]
}

type Section = { title: string; body: string }

export function FirstSection({ detail }: { detail: Detail }) {
  const first = (detail.data.sections as Section[] | undefined)?.[0]
  return first ? <p className="hv-prose"><strong>{first.title}</strong> · {first.body}</p> : null
}

export function TaskBody({ detail }: { detail: Detail }) {
  const { list } = useContext(Sources)
  const sections = detail.data.sections as Section[]
  const sources = detail.data.sources as { section: string; evidence_id: string }[]
  return <>
    {sections.map(s => <section className="hv-sheet" key={s.title}>
      <h3>{s.title}</h3>
      <p className="hv-prose">{s.body}</p>
    </section>)}
    <h3>출처</h3>
    {!sources.length && <p className="hv-meta">없음</p>}
    {sources.map(source => {
      const page = list.find(e => e.id === source.evidence_id)
      return <div className="hv-stack" key={source.section + ':' + source.evidence_id}>
        <strong>{page ? page.title || '제목 없음' : '출처를 확인할 수 없습니다.'}</strong>
        {page && <span>{page.source_uri}</span>}
        <span className="hv-meta">항목 · {source.section}</span>
      </div>
    })}
  </>
}
