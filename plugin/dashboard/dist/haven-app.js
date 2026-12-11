// Haven 앱(셸)용 진입점. 셸이 넣어 준 다리(window.havenShell)로 플러그인 API를 부른다.
// 다리는 요청마다 게이트웨이의 1회용 티켓을 받아 붙인다. 페이지는 토큰을 만지지 않는다.
(function () {
  'use strict'
  var root = document.getElementById('haven')
  var shell = window.havenShell
  window.HavenPage.mount(root, {
    request: function (path) {
      if (!shell) return Promise.reject(new Error('Haven 앱에서 열어야 한다'))
      return shell.request(path)
    },
  })
})()
