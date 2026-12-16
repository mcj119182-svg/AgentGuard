export interface TaskTemplateOption {
  id: string
  name: string
  description: string
  summary: string
}

export const TASK_TEMPLATES: readonly TaskTemplateOption[] = [
  {
    id: 'project_report',
    name: '项目报告',
    description: '读文件 / 查库 / 发邮件',
    summary: '读取授权目录内的项目文件、查询项目数据，并向授权收件人发送邮件。',
  },
  {
    id: 'payment_audit',
    name: '支付审计',
    description: '支付审计，含卡号、CVV 字段',
    summary: '支付审计场景模板，数据字段范围包含卡号、CVV 等字段。',
  },
  {
    id: 'mcp_demo',
    name: 'MCP 演示',
    description: 'MCP 演示，只允许 call_echo',
    summary: '最小权限 MCP 演示模板，只允许调用 call_echo 工具。',
  },
]

export function getTemplateOption(templateId: string): TaskTemplateOption | undefined {
  return TASK_TEMPLATES.find((template) => template.id === templateId)
}
