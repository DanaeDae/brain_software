import type { AuditEvent } from '../../../../api/audit'

export const actions: Record<string, string> = {
  'auth.login': '登录', 'auth.lock': '账号锁定', 'auth.logout': '注销', 'auth.first_password': '首次改密',
  'auth.change_password': '修改密码',
  'auth.advanced_access': '验证高级功能授权',
  'auth.debug_mode': '切换暗门调试模式',
  'account.create': '创建账号', 'account.reset_password': '重置密码', 'account.set_active': '启停账号',
  'patient.list': '查询患者', 'patient.detail': '查看患者', 'patient.create': '新增患者', 'patient.edit': '编辑患者',
  'patient.delete': '删除患者', 'record.list': '查询检查', 'record.detail': '查看检查', 'record.delete': '删除检查',
  'record.playback': '打开回放', 'record.download': '下载原始记录', 'export.request': '申请导出',
  'export.generate': '生成导出文件', 'export.download': '下载导出文件', 'acquisition.start': '开始采集', 'acquisition.marker': '采集事件标记',
  'acquisition.pause': '暂停采集', 'acquisition.resume': '继续采集',
  'acquisition.channel_inputs': '发送采集硬件设置',
  'report.request': '申请频谱报告', 'report.prepare_pdf': '生成频谱报告 PDF', 'report.download': '下载频谱报告 PDF',
  'acquisition_box.pair': '配对采集盒', 'acquisition_box.unpair': '解除采集盒配对',
  'device.firmware_upgrade': '升级采集盒固件',
  'acquisition.save': '保存采集记录', 'integration.configure': '设置三方服务', 'integration.create': '创建应用凭据',
  'integration.update': '更新应用凭据', 'integration.set_active': '启停应用凭据', 'integration.rotate': '轮换应用凭据',
  'integration.download': '三方取件', 'audit.query': '查询审计', 'audit.export': '导出审计', 'audit.verify': '核验审计',
  'audit.gap': '审计覆盖缺口', 'audit.recovered': '审计恢复',
}
export const results: Record<string, string> = { success: '成功', denied: '拒绝', failed: '失败', started: '开始发送',
  sent: '发送完成', range_sent: '请求范围已发送', interrupted: '中断', unknown: '结果未确认' }

export const actor = (event: Pick<AuditEvent, 'actor_type' | 'actor'>) => event.actor_type === 'system' ? '系统' : event.actor_type === 'anonymous'
  ? '未认证' : event.actor_type === 'application' ? `应用 ${event.actor}` : event.actor
export const source = (value: string) => value === 'local' ? '本机' : value === 'unknown' ? '未知' : value
