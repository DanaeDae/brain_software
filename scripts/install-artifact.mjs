export function defaultArtifactStem(productSpec, version) {
  return `${productSpec === 'full' ? '全量' : productSpec}-${version}`
}

export function validateArtifactStem(stem) {
  if (typeof stem !== 'string' || !stem || stem !== stem.trim() || /[<>:"/\\|?*$\x00-\x1f]|\.$/.test(stem) ||
      /^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)/i.test(stem)) {
    throw new Error('请输入有效的安装包文件名。')
  }
  return stem
}
