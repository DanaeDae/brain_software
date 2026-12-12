import { test } from 'node:test'
import assert from 'node:assert/strict'
import { randomUUID } from '../frontend/src/platform/uuid.js'

test('HTTP 页面使用 getRandomValues 生成符合 UUID v4 格式的不重复标识', () => {
  const source = { getRandomValues: value => crypto.getRandomValues(value) }
  const values = Array.from({ length: 100 }, () => randomUUID(source))
  assert.equal(new Set(values).size, values.length)
  for (const value of values) assert.match(value, /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/)
})

test('安全上下文复用浏览器原生 randomUUID', () => {
  assert.equal(randomUUID({ randomUUID: () => 'native' }), 'native')
})
