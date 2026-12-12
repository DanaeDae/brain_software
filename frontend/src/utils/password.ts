export const PASSWORD_RULE = '密码须为 8–32 位英文字母和数字，且同时包含字母与数字'

export function validatePassword(password: string, username?: string, formatError = PASSWORD_RULE): string {
  if (!/^(?=.*[A-Za-z])(?=.*[0-9])[A-Za-z0-9]{8,32}$/.test(password)) return formatError
  return username !== undefined && password === username ? '密码不能与账号相同' : ''
}
