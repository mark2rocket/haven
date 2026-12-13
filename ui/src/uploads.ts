import type { Host } from './model'

export function readBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.onerror = () => reject(Error('파일을 읽지 못했습니다. 파일을 다시 선택하세요.'))
    reader.readAsDataURL(file)
  })
}

export async function uploadImage(host: Host, project: string, file: File) {
  if (!file.size || file.size > 8 * 1024 * 1024) throw Error('8MiB 이하의 PNG 또는 JPEG를 선택하세요.')
  const result = await host.request<{ source_id: string }>('/projects/' + project + '/assets/sources', 'POST', {
    content_base64: await readBase64(file)
  })
  return result.source_id
}
