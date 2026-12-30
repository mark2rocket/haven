import type { Enums } from './enums'
import { BasicChecks } from './TaskResult'
import type { Approval, Detail, TaskInfo } from './model'
import { Warnings } from './Validation'
import type { CardDetail } from './Inbox'
import { useResource, Wait } from './state'

export interface ReviewEvent {
  versions: { artifact_id: string; version: number }[]
  self_review: boolean
  status: Enums['review_status']
  verdict: Enums['review_verdict'] | null
  outcome: Enums['review_outcome'] | null
  comment: string | null
  refusal: string | null
  close_reason: { kind: Enums['review_close_reason'] } | null
}
interface Review extends ReviewEvent {
  id: string
  opened_at: string
  closed_at: string | null
}
export interface ReviewSummary {
  recorded: boolean
  current: Review | null
  redo: Review | null
  redo_used: number
}

const reasons: Record<Enums['review_close_reason'], string> = {
  timeout: '시간 초과로 검수가 끝나지 않았습니다.',
  worker_gave_up: '검수 에이전트가 판정을 마치지 못했습니다.',
  card_closed: '판정 전에 검수 카드가 닫혔습니다.',
  no_reviewer: '검수자 없음 · 검수를 맡을 에이전트를 부를 수 없었습니다.',
  unattended: '무인 실행이라 검수 에이전트를 부르지 않았습니다.',
  error: '검수 카드를 만들지 못했습니다.',
  run_cancelled: '검수 중 작업이 취소됐습니다.'
}

function undecided(review: ReviewEvent) {
  return review.status === 'lapsed' || review.status === 'cancelled'
}

export function Opinion({ review, at, previous, artifact, task }: {
  task?: TaskInfo
  review: ReviewEvent
  at: string | null
  previous?: boolean
  artifact?: string
}) {
  const versions = review.versions.filter(v => !artifact || v.artifact_id === artifact)
  const label = review.status === 'open' ? '검수 시작'
    : undecided(review) ? '검수 의견 없음'
    : review.verdict === 'pass' ? '그대로 올림'
    : review.outcome === 'returned' ? '다시 요청' : '다시 요청 거절'
  return <div className="hv-opinion" data-undecided={undecided(review) || undefined}>
    <div className="hv-between">
      <strong>{!artifact && 'CMO 에이전트 · '}{label}
        {versions.length > 0 && ' · ' + [...new Set(versions.map(v => 'v' + v.version))].join(', ')}
        {previous && ' · 이전 판의 의견'}
      </strong>
      {at && <time className="hv-meta" dateTime={at}>{new Date(at).toLocaleString('ko-KR')}</time>}
    </div>
    {task?.basic_checks_only && <p>{task.task_name} <BasicChecks item={task} /></p>}
    {review.comment && <p className="hv-prose">{review.comment}</p>}
    {review.refusal && <p>{review.refusal}</p>}
    {review.close_reason && <p>{reasons[review.close_reason.kind]}</p>}
    {!artifact && review.self_review && review.status === 'decided' && <SelfReview />}
  </div>
}

function SelfReview() {
  return <span className="hv-meta">CMO 에이전트가 자기 결과를 다시 읽었습니다.</span>
}

function covers(review: ReviewEvent, id: string, version: number) {
  return review.versions.some(v => v.artifact_id === id && v.version === version)
}

export function ReviewNotes({ summary, id, version, previous, task }: {
  task?: TaskInfo
  summary?: ReviewSummary
  id: string
  version: number
  previous?: boolean
}) {
  if (!summary?.recorded || !summary.current) return <p className="hv-meta">검수 기록 없음</p>
  const { current, redo, redo_used } = summary
  const rows = redo && redo.id !== current.id ? [redo, current] : [current]
  return <section className="hv-review" data-undecided={undecided(current) || undefined} aria-label="CMO 에이전트 검수 의견">
    <div className="hv-between">
      <strong>CMO 에이전트 검수 의견</strong>
      {redo_used > 0 && <span className="hv-meta">다시 요청 {redo_used}회 사용</span>}
    </div>
    {task?.basic_checks_only && <p>{task.task_name} <BasicChecks item={task} /></p>}
    {task?.basic_checks_only && current.status === 'decided' && covers(current, id, version) && (
      <p className="hv-meta">요청의 대상·범위·예산·기간·금지 사항을 결과와 대조하고 근거와 검사 요약을 봅니다. 숫자와 출처의 정확성을 보장하지는 않습니다.</p>
    )}
    {rows.some(r => r.self_review && r.status === 'decided') && <SelfReview />}
    {rows.map(r => <Opinion key={r.id} review={r} artifact={id} at={r.closed_at ?? r.opened_at}
      previous={previous || !covers(r, id, version)} />)}
  </section>
}

export function ApprovalReview({ item, card }: { item: Approval; card: CardDetail }) {
  const current = card.review?.current
  const missed = !!current && undecided(current) && covers(current, item.artifact_id, item.version)
  return <>
    <ReviewNotes task={item} summary={card.review} id={item.artifact_id} version={item.version}
      previous={card.status === 'superseded'} />
    {missed && <strong>CMO 에이전트 검수 없이 올라온 결과입니다. 직접 확인한 뒤 승인하세요.</strong>}
    <Warnings items={card.warnings} compact={!item.batch_id} expanded={missed} />
  </>
}

export function ResultReview({ detail }: { detail: Detail }) {
  const run = useResource<{ review: ReviewSummary; reviews: Review[] }>(
    detail.run_id ? '/runs/' + detail.run_id : null
  )
  if (detail.run_id && !run.data) return <Wait resource={run} />
  const { artifact_id: id, version } = detail
  // 실행 요약은 최신 검수이므로 선택한 판에 속한 마지막 기록을 따로 찾는다.
  const current = run.data?.reviews?.filter(r => covers(r, id, version)).at(-1)
  const summary = current && run.data && { ...run.data.review, current }
  return <ReviewNotes task={detail} summary={summary} id={id} version={version} />
}
