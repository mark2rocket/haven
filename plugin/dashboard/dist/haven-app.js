const shell = window.havenShell
window.Haven.mount(document.getElementById('haven'), {
  ...shell,
  async request(...args) {
    const result = await shell.request(...args)
    if (result?.havenFailure) {
      const { status, error, violations, problems, project_layer } = result.havenFailure
      throw Object.assign(new Error(error || 'Haven API 응답 ' + status), { status, violations, problems, project_layer })
    }
    return result
  }
})
