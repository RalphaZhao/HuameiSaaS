export const passwordPolicyMessage = '密码需为12至128个字符，且包含大小写字母、数字、符号中的至少三类'

const messages: Record<string, string> = {
  TENANT_CONFLICT: '租户编码或主体标识已存在。',
  INVALID_CREDENTIALS: '租户编码、账号或密码错误，请确认账号属于当前登录入口。',
  UNAUTHENTICATED: '会话已结束，请重新登录。',
  FORBIDDEN: '当前账号无权执行此操作。',
  FORBIDDEN_ORIGIN: '请求来源未获授权。',
  UNSUPPORTED_MEDIA_TYPE: '请求格式不受支持，请使用 JSON 提交。',
  VALIDATION_ERROR: '提交内容不符合要求，请检查必填项、日期和格式后重试。',
  SERVICE_UNAVAILABLE: '服务暂时不可用，请稍后重试。',
  RESOURCE_NOT_FOUND: '资源不存在或当前账号无权访问。',
  SESSION_NOT_FOUND: '该会话已不可用，请刷新列表。',
  IDEMPOTENCY_CONFLICT: '本次请求与另一组资料冲突，请核对后重新提交。',
  MEMBER_CONFLICT: '成员账号已存在，请更换账号或核对现有成员。',
  VERSION_CONFLICT: '资料已被其他人更新，请刷新并核对后再提交。',
  INVALID_TRANSITION: '当前状态无法转换为目标状态。',
  ORGANIZATION_CONFLICT: '机构编码已存在，请更换编码。',
  STORE_CONFLICT: '门店编码已存在，请更换编码。',
  DEPARTMENT_CONFLICT: '部门编码已存在，请更换编码。',
  INVALID_MEMBER_STATUS: '当前成员状态不允许执行该操作。',
  INVITATION_REQUIRED: '受邀成员必须通过邀请激活后才能启用。',
  LAST_ADMIN_PROTECTED: '不能停用、移除或收窄最后一位有效租户管理员。',
  SCOPE_EXPANSION_DENIED: '不能授予超出当前账号授权范围的机构、门店或部门。',
  INVITATION_DELIVERY_UNAVAILABLE: '邀请投递服务暂时不可用，请稍后重试。',
  INVITATION_OUTBOX_UNAVAILABLE: '邀请加密配置不可用，请联系平台管理员。',
  INVITATION_OUTBOX_KEY_INVALID: '邀请加密配置不可用，请联系平台管理员检查密钥配置。',
  INVITATION_EXPIRED: '邀请已过期，请联系租户管理员重新发送邀请。',
  INVITATION_INVALID: '邀请链接无效，请核对链接后重试。',
  INVITATION_REVOKED: '邀请已撤销，请联系租户管理员重新发送邀请。',
  INVITATION_USED: '该邀请已使用，不能重复激活。',
  PASSWORD_POLICY: passwordPolicyMessage,
}

export function b3ErrorMessage(code: string | undefined): string | undefined {
  return code ? messages[code] : undefined
}