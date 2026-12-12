export interface User {
  id: number
  username: string
  role: 'admin' | 'doctor'
  must_change_password: boolean
  advanced_access?: boolean
}

export interface Credentials {
  username: string
  password: string
}
