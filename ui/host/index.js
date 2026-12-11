// 대시보드 레지스트리는 진입 스크립트가 실행되는 동안 선택된 프로필에 탭을 등록한다.
;(function () {
  const sdk = window.__HERMES_PLUGIN_SDK__
  const plugins = window.__HERMES_PLUGINS__
  if (!sdk || !plugins) return
  const entry = new URL(document.currentScript.src)
  function asset(name) {
    const url = new URL(name, entry)
    url.search = entry.search
    return url.href
  }
  let ready
  function load() {
    if (ready) return ready
    const css = document.createElement('link')
    css.rel = 'stylesheet'
    css.href = asset('haven.css')
    const script = document.createElement('script')
    script.src = asset('haven.js')
    ready = new Promise((resolve, reject) => {
      script.onload = resolve
      script.onerror = () => {
        ready = null
        css.remove()
        script.remove()
        reject(new Error('Haven 화면을 불러오지 못했습니다.'))
      }
      document.head.append(css, script)
    })
    return ready
  }
  plugins.register('haven-marketing', function HavenTab() {
    const ref = sdk.hooks.useRef(null)
    const [failure, setFailure] = sdk.hooks.useState('')
    const [attempt, setAttempt] = sdk.hooks.useState(0)
    sdk.hooks.useEffect(() => {
      let active = true,
        unmount
      load()
        .then(() => {
          if (active) unmount = window.Haven.mount(ref.current, window.Haven.dashboard(sdk))
        })
        .catch((error) => {
          if (active) setFailure(error.message)
        })
      return () => {
        active = false
        if (unmount) queueMicrotask(unmount)
      }
    }, [attempt])
    return failure
      ? sdk.React.createElement(
          'button',
          {
            onClick() {
              setFailure('')
              setAttempt(attempt + 1)
            }
          },
          failure + ' 다시 시도'
        )
      : sdk.React.createElement('div', { ref })
  })
})()
