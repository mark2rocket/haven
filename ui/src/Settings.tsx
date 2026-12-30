import { ProjectFolders } from './ProjectFolders'
import type { Agent } from './Connectors'
import { useContext, useState, type ReactNode } from 'react'
import { TeamMode } from './TeamMode'
import { BrandKit } from './BrandKit'
import { Contracts } from './Contracts'
import { TeamModels } from './TeamModels'
import { Service, useAction, useResource, Wait } from './state'
import type { Format, Project } from './model'

const switches = {
  conclusion_first: '결론 먼저',
  key_summary: '핵심 요약',
  cite_sources: '출처 명시',
  separate_fact_inference: '근거·추론 분리'
}
function FormatEditor({ initial, scope, project }: { initial: Format; scope: string; project: Project }) {
  const { host } = useContext(Service),
    a = useAction(),
    [draft, set] = useState(initial)
  const partial = scope !== 'global'
  function field(k: string, v: string | boolean | undefined) {
    const next = { ...draft }
    if (v === undefined) delete next[k]
    else next[k] = v
    set(next)
  }
  return (
    <form
      className="hv-sheet"
      onSubmit={(e) => {
        e.preventDefault()
        void a.act(async () => {
          if (scope === 'project') {
            const latest = await host.request<Project>('/projects/' + project.id)
            await host.request('/projects/' + project.id, 'PATCH', {
              settings: { ...latest.settings, response_format: draft }
            })
          } else if (scope === 'global') {
            await host.request('/settings', 'PUT', { response_format: draft })
          } else {
            // 에이전트 설정은 통째로 교체하므로 화면에서 숨긴 옛 글은 저장 직전에 다시 읽는다.
            const path = '/agents/' + scope.slice(6) + '/settings'
            const latest = await host.request<{ response_format: Format }>(path)
            const format = { ...draft }
            const text = latest.response_format.custom_instructions
            if (text === undefined) delete format.custom_instructions
            else format.custom_instructions = text
            await host.request(path, 'PUT', { response_format: format })
          }
        }, '저장했습니다. 새 세션부터 적용됩니다.')
      }}
    >
      <h3>답변 형식</h3>
      <p className="hv-meta">
        에이전트, 프로젝트, 전역 순으로 설정을 적용합니다. 변경한 값은 새 세션부터 사용합니다.
      </p>
      {Object.entries(switches).map(([k, label]) =>
        partial ? (
          <label key={k}>
            {label}
            <select
              value={String(draft[k] ?? 'inherit')}
              onChange={(e) => field(k, e.target.value === 'inherit' ? undefined : e.target.value === 'true')}
            >
              <option value="inherit">상위 설정 따르기</option>
              <option value="true">켜기</option>
              <option value="false">끄기</option>
            </select>
          </label>
        ) : (
          <label className="hv-check" key={k}>
            <input type="checkbox" checked={draft[k] === true} onChange={(e) => field(k, e.target.checked)} />
            {label}
          </label>
        )
      )}
      {scope === 'project' && (
        <label className="hv-check">
          <input
            type="checkbox"
            checked={draft.custom_instructions !== undefined}
            onChange={(e) => field('custom_instructions', e.target.checked ? '' : undefined)}
          />
          어조·길이 직접 설정
        </label>
      )}
      {(!partial || (scope === 'project' && draft.custom_instructions !== undefined)) && (
        <label>
          어조·길이 지시
          <textarea
            maxLength={2000}
            value={String(draft.custom_instructions ?? '')}
            onChange={(e) => field('custom_instructions', e.target.value)}
          />
        </label>
      )}
      <div>
        <button className="hv-primary" disabled={a.busy}>
          답변 형식 저장
        </button>
      </div>
      {a.feedback}
    </form>
  )
}
export function ResponseSettings({ project, agent }: { project: Project; agent?: string }) {
  const roster = useResource<{ agents: Agent[] }>(agent ? null : '/agents')
  const [scope, set] = useState(agent ? 'agent:' + agent : 'global')
  const path =
    scope === 'global'
      ? '/settings'
      : scope === 'project'
        ? '/projects/' + project.id
        : '/agents/' + scope.slice(6) + '/settings'
  const value = useResource<{ response_format?: Format; settings?: Project['settings'] }>(path, false)
  return (
    <section className="hv-section">
      {!agent && (
        <label>
          적용 범위
          <select value={scope} onChange={(e) => set(e.target.value)}>
            <option value="global">전역</option>
            <option value="project">이 프로젝트</option>
            {roster.data?.agents.map(({ id, name: label }) => (
              <option value={'agent:' + id} key={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
      )}
      {value.data ? (
        <FormatEditor
          key={path}
          project={project}
          scope={scope}
          initial={value.data.response_format || value.data.settings?.response_format || {}}
        />
      ) : (
        <Wait resource={value} />
      )}
    </section>
  )
}
export function Settings({ project, openCenter, initial = '채널·추적 규칙' }: { project: Project; openCenter: () => void; initial?: string }) {
  const [tab, set] = useState(initial)
  const screens: Record<string, ReactNode> = {
    'AI 모델': <TeamModels />,
    '채널·추적 규칙': <Contracts project={project.id} />,
    '브랜드 키트': <BrandKit project={project.id} />,
    '답변 형식': <ResponseSettings project={project} />,
    '프로젝트 폴더': <ProjectFolders />,
    '운용 방식': <TeamMode project={project} openCenter={openCenter} />
  }
  return (
    <>
      <nav className="hv-actions" aria-label="설정 항목">
        {Object.keys(screens).map((k) => (
          <button key={k} aria-current={k === tab ? 'page' : undefined} onClick={() => set(k)}>
            {k}
          </button>
        ))}
      </nav>
      {screens[tab]}
    </>
  )
}
