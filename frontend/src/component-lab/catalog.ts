export const componentGroups = [
  { directory: 'common', label: '通用组件' },
  { directory: 'busi', label: '业务组件' },
] as const

export function isCatalogComponent(path: string) {
  const [directory, ...segments] = path.split('/')
  return componentGroups.some(group => group.directory === directory)
    && path.endsWith('.vue')
    && !path.includes('\\')
    && segments.every(segment => segment && segment !== '.' && segment !== '..' && segment !== 'parts')
}
