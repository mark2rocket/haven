import { useContext, type ReactElement } from 'react'
import { BasicChecks, resultStatus } from './TaskResult'
import { Inbox, summary } from './Inbox'
import { names, versionPath, type Approval, type Artifact, type Detail, type Input, type Project, type Run, type Version } from './model'
import { Service, useResource, Wait } from './state'
import { ResearchSources } from './Research'
import type { Thread } from './Threads'
import type { Agent } from './Connectors'

type Open = (id: string, n: number) => void
export interface ChatEvent {
  time?: string | number
  seq?: number
  card: ReactElement
}

function Result({ item, version, open }: { item: Artifact; version: Version; open: Open }) {
  const { labels } = useContext(Service)
  const id = item.artifact_id
  const n = version.version
  const detail = useResource<Detail>(item.type === 'asset' ? null : versionPath(id, n), false)
  const line = detail.data && summary(detail.data).join(' · ')
  const description = detail.data?.data.summary
  return (
    <div className="hv-sheet">
      <div className="hv-between">
        <h3>{version.task_name || item.title} · v{n}</h3>
        <BasicChecks item={version} />
        <span className="hv-chip">{resultStatus(labels, version.status, version)}{version.stale && ' · 근거 낡음'}</span>
      </div>
      <p>{line || (typeof description === 'string' && description) || names[item.type]}</p>
      {item.type === 'research' && (detail.data ? <ResearchSources detail={detail.data} /> : <Wait resource={detail} />)}
      <div><button onClick={() => open(id, n)}>옆에서 열기</button></div>
    </div>
  )
}

export function chatEvents({ project, list, items, related, agents, runs, open, version, run, delegation }: {
  delegation: string
  project: Project
  list: Artifact[]
  items: (Approval | Input)[]
  related: Thread[]
  agents: Agent[]
  runs?: Run[]
  open: Open
  version?: { id: string; n: number }
  run?: string
}) {
  const events: ChatEvent[] = []
  const linked = (id: string, n: number, runId: string | null) => {
    if (version) return version.id === id && version.n === n
    if (run) return runId === run
    return related.some(t => (runId && t.run_id === runId) || (t.artifact_id === id && t.version === n))
  }
  const approvals = items.filter((i): i is Approval => i.tag === 'approval' &&
    (linked(i.artifact_id, i.version, i.run_id) || list.some(x => x.artifact_id === i.artifact_id &&
      x.versions.some(v => v.version === i.version && linked(x.artifact_id, v.version, v.run_id)))))
  for (const item of approvals) {
    const group = item.batch_id ? approvals.filter(a => a.batch_id === item.batch_id) : [item]
    if (group[0] !== item) continue
    events.push({
      time: item.since,
      card: <Inbox key={'approval:' + (item.batch_id || item.ref.id)} inline items={group} project={project} open={open} />
    })
  }
  for (const item of list) {
    for (const v of item.versions) {
      if (!linked(item.artifact_id, v.version, v.run_id) ||
          approvals.some(i => i.artifact_id === item.artifact_id && i.version === v.version)) continue
      events.push({
        time: v.created_at || runs?.find(r => r.id === v.run_id)?.started_at,
        card: <Result key={versionPath(item.artifact_id, v.version)} item={item} version={v} open={open} />
      })
    }
  }
  for (const r of runs || []) {
    if (r.status !== 'running' || !related.some(t => t.run_id === r.id) || (run && run !== r.id)) continue
    if (version && !list.find(x => x.artifact_id === version.id)?.versions.some(v => v.version === version.n && v.run_id === r.id)) continue
    const owner = agents.find(a => a.id === r.agent)
    if (!owner || owner.id === 'cmo' || !(r.task_name || names[r.playbook_id])) continue
    const fromCMO = related.some(t => t.run_id === r.id && t.agent === agents.find(a => a.id === 'cmo')?.profile)
    events.push({
      time: r.started_at,
      card: <p key={'run:' + r.id} className="hv-meta">
        {fromCMO && 'CMO 에이전트 → '}{owner.name}에게 {r.task_name || names[r.playbook_id]} {delegation} · 진행 중
      </p>
    })
  }
  return events
}
