// Hermes 대시보드(`hermes dashboard`)용 진입점: Haven 탭에 Haven 페이지를 올린다.
// 대시보드 SDK(window.__HERMES_PLUGIN_SDK__)가 React 와 인증된 fetch 를 준다.
(function () {
  'use strict'
  var SDK = window.__HERMES_PLUGIN_SDK__
  if (!SDK || !window.__HERMES_PLUGINS__) return

  var React = SDK.React
  var base = document.currentScript ? document.currentScript.src.replace(/index\.js(\?.*)?$/, '') : ''

  function loadPage() {
    if (window.HavenPage) return Promise.resolve()
    return new Promise(function (resolve, reject) {
      var style = document.createElement('link')
      style.rel = 'stylesheet'
      style.href = base + 'haven.css'
      document.head.appendChild(style)
      var script = document.createElement('script')
      script.src = base + 'haven.js'
      script.onload = function () { resolve() }
      script.onerror = function () { reject(new Error('Haven 페이지 파일을 불러오지 못했다')) }
      document.head.appendChild(script)
    })
  }

  function HavenTab() {
    var ref = SDK.hooks.useRef(null)
    SDK.hooks.useEffect(function () {
      loadPage().then(function () {
        if (!ref.current) return
        window.HavenPage.mount(ref.current, {
          request: function (path) { return SDK.fetchJSON('/api/plugins/haven-marketing' + path) },
        })
      })
    }, [])
    return React.createElement('div', { ref: ref })
  }

  window.__HERMES_PLUGINS__.register('haven-marketing', HavenTab)
})()
