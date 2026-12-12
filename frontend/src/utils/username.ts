export function validateNewUsername(username: string): string {
  if (!/^[A-Za-z0-9_-]{4,20}$/.test(username)) return '账号须为 4–20 位英文字母、数字、下划线或短横线'
  if (/^[0-9]+$/.test(username)) return '账号不能为纯数字'
  if (['admin', 'root', 'test'].includes(username.toLowerCase())) return '该账号名称为保留名称'
  return ''
}
