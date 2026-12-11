import { useContext, useState } from 'react'
import { Service, useResource, useAction, Wait } from './state'
import { display, names } from './model'
import type { Contract, Dict, Value } from './model'

interface Schema {
  properties?: Record<string, Schema>
  additionalProperties?: Schema
  enum?: string[]
  minimum?: number
  maximum?: number
}
function isMap(v: unknown): v is Dict {
  return !!v && typeof v === 'object' && !Array.isArray(v)
}
// 프로젝트 파일에는 실제로 고친 잎만 덮어쓴다. 기존의 삭제(null)와 다른 덮어쓰기를 보존한다.
function overlay(before: Dict, after: Dict, layer: Dict): Dict {
  const result = { ...layer }
  for (const k of new Set([...Object.keys(before), ...Object.keys(after)])) {
    if (JSON.stringify(before[k]) === JSON.stringify(after[k])) continue
    result[k] =
      isMap(before[k]) && isMap(after[k])
        ? overlay(before[k], after[k], isMap(layer[k]) ? layer[k] : {})
        : (after[k] ?? null)
  }
  return result
}
interface FieldProps {
  data: Dict
  schema: Schema
  update: (data: Dict) => void
  path?: string
  tables: string[]
}
function Fields({ data, schema, update, path = '', tables }: FieldProps) {
  return (
    <div className="hv-stack">
      {Object.entries(data)
        .filter(([k]) => k !== 'version')
        .map(([k, v]) => {
          const title = names[k] || k,
            sub = schema.properties?.[k] || schema.additionalProperties || {}
          const change = (value: Value) => update({ ...data, [k]: value })
          const remove = () => {
            const next = { ...data }
            delete next[k]
            update(next)
          }
          if (isMap(v))
            return (
              <details key={k}>
                <summary>
                  {title} · {Object.keys(v).length}
                </summary>
                {Object.keys(v).length ? (
                  <Fields data={v} schema={sub} update={change} tables={tables} path={path + '/' + k} />
                ) : (
                  <span className="hv-meta">등록됨</span>
                )}
                {tables.includes(path) && (
                  <button type="button" onClick={remove}>
                    {k} 제외
                  </button>
                )}
              </details>
            )
          if (sub.enum)
            return (
              <label key={k}>
                {title}
                <select value={String(v)} onChange={(e) => change(e.target.value)}>
                  {sub.enum.map((s) => (
                    <option key={s} value={s}>
                      {names[s] || s}
                    </option>
                  ))}
                </select>
              </label>
            )
          if (Array.isArray(v))
            return (
              <label key={k}>
                {title} (한 줄에 하나)
                <textarea value={v.join('\n')} onChange={(e) => change(e.target.value.split('\n'))} />
              </label>
            )
          return (
            <label key={k}>
              {title}
              <input
                type={typeof v === 'number' ? 'number' : 'text'}
                min={sub.minimum}
                max={sub.maximum}
                value={String(v ?? '')}
                onChange={(e) => change(typeof v === 'number' ? Number(e.target.value) : e.target.value)}
              />
            </label>
          )
        })}
    </div>
  )
}
interface Suggestion {
  rules: Dict
  report: {
    examples: number
    matched: number
    separator: string
    level: string
    unmatched: string[]
    changes: string[]
    problems: string[]
  }
}
function Editor({
  contract,
  path,
  project,
  reload
}: {
  contract: Contract & { schema: Schema }
  path: string
  project: string
  reload: (notice: string) => void
}) {
  const { host } = useContext(Service),
    a = useAction()
  const [draft, set] = useState(contract.effective),
    [examples, example] = useState(''),
    [proposal, propose] = useState<Suggestion | null>(null)
  const [level, setLevel] = useState('campaign')
  const tables =
    contract.name === 'channel_vocab'
      ? [
          '/channels',
          '/targeting_keys',
          '/bid_strategies',
          '/cta',
          ...Object.keys(draft.placements as Dict).map((k) => '/placements/' + k)
        ]
      : contract.name === 'naming_rules'
        ? Object.keys(draft.codes as Dict).map((k) => '/codes/' + k)
        : ['/source_medium', ...Object.keys(draft.source_medium as Dict).map((k) => '/source_medium/' + k)]
  const save = (value: Dict) =>
    a.act(async () => {
      const content = project ? overlay(contract.effective, value, contract.project_layer || {}) : value
      await host.request(path, 'PUT', {
        content,
        expected_version: contract.versions[project ? 'project' : 'global']
      })
      reload('규칙을 저장했습니다.')
    })
  const dirty = JSON.stringify(draft) !== JSON.stringify(contract.effective)
  return (
    <div className="hv-section">
      <section className="hv-sheet">
        <div className="hv-between">
          <h3>{names[contract.name]}</h3>
          <span className="hv-chip">
            전역 v{contract.versions.global}
            {contract.versions.project ? ' · 프로젝트 v' + contract.versions.project : ''}
          </span>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void save(draft)
          }}
        >
          <Fields data={draft} schema={contract.schema} update={set} tables={tables} />
          <div>
            <button className="hv-primary" disabled={a.busy || !dirty}>
              규칙 저장
            </button>
          </div>
        </form>
      </section>
      <form
        className="hv-sheet"
        onSubmit={(e) => {
          e.preventDefault()
          const f = new FormData(e.currentTarget)
          void a.act(async () => {
            await host.request(
              '/contracts/' + contract.name + '/vocab' + (project ? '?project=' + project : ''),
              'POST',
              {
                table: f.get('table'),
                code: String(f.get('code')).trim(),
                ...(f.get('label') ? { label: f.get('label') } : {})
              }
            )
            reload('어휘에 추가했습니다.')
          })
        }}
      >
        <h3>어휘 추가</h3>
        <div className="hv-fields">
          <label>
            어휘 표
            <select name="table">
              {tables.map((t) => (
                <option key={t} value={t}>
                  {t
                    .split('/')
                    .filter(Boolean)
                    .map((k) => names[k] || k)
                    .join(' · ')}
                </option>
              ))}
            </select>
          </label>
          <label>
            추가할 코드
            <input name="code" required />
          </label>
          {contract.name !== 'utm_rules' && (
            <label>
              표시 이름
              <input name="label" />
            </label>
          )}
        </div>
        <div>
          <button disabled={a.busy || dirty}>어휘에 추가</button>
        </div>
      </form>
      {contract.name === 'naming_rules' && (
        <section className="hv-sheet">
          <h3>기존 이름에서 규칙 찾기</h3>
          <label>
            추론할 단계
            <select
              value={level}
              onChange={(e) => {
                setLevel(e.target.value)
                propose(null)
              }}
            >
              {Object.keys(draft.levels as Dict).map((k) => (
                <option key={k} value={k}>
                  {names[k] || k}
                </option>
              ))}
            </select>
          </label>
          <label>
            캠페인 이름 예시 (한 줄에 하나)
            <textarea
              value={examples}
              onChange={(e) => {
                example(e.target.value)
                propose(null)
              }}
            />
          </label>
          <div>
            <button
              disabled={a.busy || dirty || !examples.trim()}
              onClick={() =>
                void a.act(async () =>
                  propose(
                    await host.request<Suggestion>('/contracts/naming/infer', 'POST', {
                      text: examples,
                      level,
                      ...(project ? { project } : {})
                    })
                  )
                )
              }
            >
              규칙 추론
            </button>
          </div>
          {proposal && (
            <section className="hv-sheet">
              <h3>제안한 규칙</h3>
              <p>
                일치 {proposal.report.matched}/{proposal.report.examples} · 구분자 {proposal.report.separator}
              </p>
              <p>{display((proposal.rules.levels as Dict)[level])}</p>
              {proposal.report.changes.map((c, i) => (
                <p key={i}>{c}</p>
              ))}
              {!!proposal.report.unmatched.length && (
                <p>맞지 않는 예시 · {proposal.report.unmatched.join(', ')}</p>
              )}
              {proposal.report.problems.map((m) => (
                <p role="alert" key={m}>
                  {m}
                </p>
              ))}
              <button
                disabled={a.busy || dirty || !!proposal.report.problems.length}
                onClick={() => void save(proposal.rules)}
              >
                제안 적용
              </button>
            </section>
          )}
        </section>
      )}
      {a.feedback}
    </div>
  )
}
export function Contracts({ project }: { project: string }) {
  const [name, setName] = useState('channel_vocab'),
    [scope, setScope] = useState('project'),
    [notice, setNotice] = useState('')
  const id = scope === 'project' ? project : '',
    path = '/contracts/' + name + (id ? '?project=' + id : '')
  const result = useResource<Contract & { schema: Schema }>(path, false)
  return (
    <section className="hv-section">
      <div className="hv-actions">
        <label>
          계약 범위
          <select
            value={scope}
            onChange={(e) => {
              setNotice('')
              setScope(e.target.value)
            }}
          >
            <option value="project">이 프로젝트</option>
            <option value="global">전역</option>
          </select>
        </label>
        <label>
          계약
          <select
            aria-label="계약"
            value={name}
            onChange={(e) => {
              setNotice('')
              setName(e.target.value)
            }}
          >
            {['channel_vocab', 'naming_rules', 'utm_rules'].map((k) => (
              <option key={k} value={k}>
                {names[k]}
              </option>
            ))}
          </select>
        </label>
      </div>
      {notice && <p role="status">{notice}</p>}
      {result.data ? (
        <Editor
          key={path + ':' + result.data.versions.global + ':' + result.data.versions.project}
          contract={result.data}
          path={path}
          project={id}
          reload={(message) => {
            result.retry()
            setNotice(message)
          }}
        />
      ) : (
        <Wait resource={result} />
      )}
    </section>
  )
}
