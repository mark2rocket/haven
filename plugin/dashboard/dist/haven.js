// Haven 페이지. 틀에 묶이지 않은 한 파일이라 세 곳에서 같은 것을 올린다:
//   - Haven 앱: haven.html 이 이 파일을 싣는다.
//   - Hermes 대시보드: index.js 가 이 파일을 불러 탭 안에 올린다.
//   - Hermes 데스크톱·웹앱: desktop/plugin.js (그쪽은 자기 파일 하나만 싣는다).
// M0은 빈 페이지다. 연결 상태 한 줄만 보여 준다. M1에서 ui/ 번들이 이 자리를 대신한다.
//
// request(path): `/api/plugins/haven-marketing` + path 를 불러 JSON 을 돌려주는 함수. 호스트가 준다.
(function () {
  'use strict'

  function mount(root, options) {
    root.classList.add('hv-root')
    root.textContent = ''

    var title = document.createElement('h1')
    title.className = 'hv-title'
    title.textContent = 'Haven'

    var status = document.createElement('p')
    status.className = 'hv-status'
    status.setAttribute('role', 'status')
    status.textContent = '연결 확인 중'

    root.append(title, status)

    options.request('/health').then(
      function (health) {
        status.dataset.state = health.ok ? 'ok' : 'error'
        status.textContent = health.ok
          ? '연결됨 · Haven ' + health.version + ' · Hermes ' + (health.hermes.version || '버전 표시 없음')
          : '확인 필요 · ' + health.problems.join(' ')
      },
      function (error) {
        status.dataset.state = 'error'
        status.textContent = '연결 안 됨 · ' + (error && error.message ? error.message : '원인을 알 수 없다')
      },
    )
  }

  window.HavenPage = { mount: mount }
})()
