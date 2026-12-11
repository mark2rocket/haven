// Hermes 데스크톱·웹앱용 진입점: 사이드바에 Haven 을 넣고 Haven 페이지를 올린다.
// 이 파일은 빌드 없이 그대로 실리고 `@hermes/plugin-sdk`, `react` 만 가져올 수 있다.
// M0은 빈 페이지다. M1에서 ui/ 번들 빌드가 이 파일을 만들어 낸다.
import { ROUTES_AREA, SIDEBAR_NAV_AREA } from '@hermes/plugin-sdk'
import { useEffect, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const PAGE_PATH = '/haven'

function statusLine(state) {
  if (state.error) return `연결 안 됨 · ${state.error}`
  if (!state.health) return '연결 확인 중'
  if (!state.health.ok) return `확인 필요 · ${state.health.problems.join(' ')}`
  return `연결됨 · Haven ${state.health.version} · Hermes ${state.health.hermes.version || '버전 표시 없음'}`
}

function HavenPage({ rest }) {
  const [state, setState] = useState({})
  useEffect(() => {
    rest('/health').then(
      (health) => setState({ health }),
      (error) => setState({ error: error && error.message ? error.message : '원인을 알 수 없다' }),
    )
  }, [rest])
  return jsxs('div', {
    style: { padding: 24 },
    children: [
      jsx('h1', { style: { margin: '0 0 8px', fontSize: 15, fontWeight: 600 }, children: 'Haven' }),
      jsx('p', { role: 'status', style: { margin: 0 }, children: statusLine(state) }),
    ],
  })
}

export default {
  id: 'haven-marketing', // 폴더 이름과 같아야 한다
  name: 'Haven',
  register(ctx) {
    ctx.registerMany([
      { id: 'page', area: ROUTES_AREA, data: { path: PAGE_PATH }, render: () => jsx(HavenPage, { rest: ctx.rest }) },
      { id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PAGE_PATH, label: 'Haven', codicon: 'megaphone' } },
    ])
  },
}
