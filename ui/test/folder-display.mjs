// 캡처에 전달할 경로만 가린다. 실제 요청과 폴더 열기 대상은 바꾸지 않는다.
export function displayFolders(data, home = '/home/example') {
  const mask = path => path?.replace(process.env.HOME + '/', home + '/') ?? null
  return {
    ...data, root: mask(data.root), previous_root: mask(data.previous_root),
    projects: data.projects.map(item => ({ ...item, path: mask(item.path) }))
  }
}
