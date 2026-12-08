import type { FormEvent } from 'react'
import {
  deliveryStatusLabels,
  grantStatusLabels,
  memberStatusLabels,
  type MemberDetail,
  type MemberPermissions,
  type MemberScope,
} from './members'
import type { Role } from './governance'
import { uniqueOrganizations, uniqueStores } from './organizations'
import type { VisibleScope } from './workspace'

export interface MemberFormState {
  username: string
  displayName: string
  contact: string
  roleId: string
  scopeId: string
  validUntil: string
}

export interface MemberScopeInput {
  roleId: string
  scopeType: 'tenant' | 'organization' | 'store' | 'department'
  organizationId: string | null
  storeId: string | null
  departmentId: string | null
  validUntil: string | null
}

export const emptyMemberForm: MemberFormState = {
  username: '',
  displayName: '',
  contact: '',
  roleId: '',
  scopeId: '',
  validUntil: '',
}

export function newMemberForm(scopes: VisibleScope[]): MemberFormState {
  return { ...emptyMemberForm, scopeId: scopes[0]?.id ?? '', validUntil: oneYearLater() }
}

export function scopeInputFromForm(form: MemberFormState, visibleScopes: VisibleScope[]): MemberScopeInput | undefined {
  const chosen = visibleScopes.find((item) => item.id === form.scopeId)
  if (!chosen || !form.roleId.trim()) return undefined
  if (chosen.scopeType === 'tenant') {
    return {
      roleId: form.roleId.trim(), scopeType: 'tenant', organizationId: null,
      storeId: null, departmentId: null, validUntil: form.validUntil || null,
    }
  }
  if (!chosen.organizationId) return undefined
  return {
    roleId: form.roleId.trim(),
    scopeType: chosen.scopeType,
    organizationId: chosen.organizationId,
    storeId: chosen.storeId,
    departmentId: chosen.departmentId,
    validUntil: form.validUntil || null,
  }
}

export function MemberDetailPanel(props: {
  selected: MemberDetail
  detailPending: boolean
  detailError: string
  permissions: MemberPermissions
  visibleScopes: VisibleScope[]
  roles: Role[]
  profile: { displayName: string; contact: string }
  setProfile: (value: { displayName: string; contact: string }) => void
  profileBusy: boolean
  actionError: string
  actionNotice: string
  conflict: boolean
  statusReason: string
  setStatusReason: (value: string) => void
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  onRefresh: () => void
  onClose: () => void
  onProfile: (event: FormEvent<HTMLFormElement>) => void
  onRenew: () => void
  onChangeStatus: (event: FormEvent<HTMLFormElement>) => void
  onReplaceScope: (event: FormEvent<HTMLFormElement>) => void
}) {
  const member = props.selected
  return <section className="detail-section member-detail" aria-labelledby="member-detail-heading">
    <div className="section-heading"><div><h3 id="member-detail-heading">{member.displayName}</h3><p>@{member.username} · 版本 {member.version}</p></div>
      <button type="button" className="quiet-button" onClick={props.onClose}>关闭详情</button></div>
    {props.detailPending && <p role="status">正在刷新成员详情</p>}
    {props.detailError && <p className="auth-error" role="alert">{props.detailError}</p>}
    <dl className="service-grid"><div><dt>账号状态</dt><dd>{memberStatusLabels[member.status]}</dd></div>
      <div><dt>联系方式</dt><dd>{member.contact || '—'}</dd></div>
      <div><dt>邀请投递</dt><dd>{member.invitation ? deliveryStatusLabels[member.invitation.status] : '无邀请'}</dd></div>
      <div><dt>邀请有效至</dt><dd>{formatDate(member.invitation?.expiresAt ?? null)}</dd></div>
      <div><dt>投递渠道</dt><dd>{member.invitation?.deliveryProvider ?? '受控投递'}</dd></div></dl>
    <h4>有效授权</h4>
    {member.scopes.length === 0 ? <p className="empty-inline">暂无授权记录。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>授权范围</th><th>授权状态</th></tr></thead>
      <tbody>{member.scopes.map((scope, index) => <tr key={scopeKey(scope, index)}>
        <td>{memberScopeLabel(scope, props.visibleScopes)}</td>
        <td>{grantStatusLabels[scope.status ?? 'active']}</td></tr>)}</tbody>
    </table></div>}
    {props.permissions.canUpdate && <form className="auth-form member-action" onSubmit={props.onProfile}>
      <h4>修改成员资料</h4><div className="tenant-fields"><label>显示名称<input required value={props.profile.displayName} disabled={props.profileBusy}
        onChange={(event) => props.setProfile({ ...props.profile, displayName: event.target.value })} /></label>
        <label>联系方式<input required value={props.profile.contact} disabled={props.profileBusy}
          onChange={(event) => props.setProfile({ ...props.profile, contact: event.target.value })} /></label></div>
      <button className="primary-button" disabled={props.profileBusy}>保存资料</button></form>}
    {props.permissions.canRenew && member.status === 'invited' && <div className="member-action"><h4>邀请续期</h4>
      <button type="button" className="quiet-button" disabled={props.profileBusy} onClick={props.onRenew}>续期邀请</button></div>}
    {props.permissions.canChangeStatus && member.status !== 'invited' && <form className="auth-form member-action" onSubmit={props.onChangeStatus}>
      <h4>{member.status === 'disabled' ? '恢复成员' : '停用成员'}</h4><label>变更原因<textarea required maxLength={500} value={props.statusReason} disabled={props.profileBusy}
        onChange={(event) => props.setStatusReason(event.target.value)} /></label>
      <button className="primary-button" disabled={props.profileBusy}>{member.status === 'disabled' ? '恢复成员' : '停用成员'}</button></form>}
    {props.permissions.canReplaceGrants && <form className="auth-form member-action" onSubmit={props.onReplaceScope}>
      <h4>替换基础范围</h4>
      <MemberScopeFields form={props.form} setForm={props.setForm} visibleScopes={props.visibleScopes} roles={props.roles} busy={props.profileBusy} />
      <button className="primary-button" disabled={props.profileBusy}>替换全部授权</button></form>}
    {props.actionError && <p className="auth-error" role="alert">{props.actionError}</p>}
    {props.actionNotice && <p className="success-message" role="status">{props.actionNotice}</p>}
    {props.conflict && <button type="button" className="quiet-button" onClick={props.onRefresh}>刷新成员详情</button>}
  </section>
}

export function MemberFormFields({ form, setForm, visibleScopes, roles, busy }: {
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  visibleScopes: VisibleScope[]
  roles: Role[]
  busy: boolean
}) {
  return <>
    <div className="tenant-fields"><label>账号<input required value={form.username} disabled={busy}
      onChange={(event) => setForm({ ...form, username: event.target.value })} /></label>
      <label>显示名称<input required value={form.displayName} disabled={busy}
        onChange={(event) => setForm({ ...form, displayName: event.target.value })} /></label>
      <label>联系方式<input required value={form.contact} disabled={busy}
        onChange={(event) => setForm({ ...form, contact: event.target.value })} /></label></div>
    <MemberScopeFields form={form} setForm={setForm} visibleScopes={visibleScopes} roles={roles} busy={busy} />
  </>
}

function MemberScopeFields({ form, setForm, visibleScopes, roles, busy }: {
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  visibleScopes: VisibleScope[]
  roles: Role[]
  busy: boolean
}) {
  const chosen = visibleScopes.find((item) => item.id === form.scopeId)
  const organizations = uniqueOrganizations(visibleScopes)
  const stores = uniqueStores(visibleScopes, chosen?.organizationId ?? '')
  return <div className="tenant-fields"><label>角色<select required value={form.roleId} disabled={busy}
    onChange={(event) => setForm({ ...form, roleId: event.target.value })}><option value="">请选择角色</option>
    {roles.map((role) => <option key={role.id} value={role.id}>{role.name}（{role.code}）</option>)}</select></label>
    <label>授权范围<select required value={form.scopeId} disabled={busy}
      onChange={(event) => setForm({ ...form, scopeId: event.target.value })}><option value="">请选择范围</option>
      {visibleScopes.map((item) => <option key={item.id} value={item.id}>{visibleScopeLabel(item)}</option>)}</select></label>
    <label>有效期至<input type="date" value={form.validUntil} disabled={busy}
      onChange={(event) => setForm({ ...form, validUntil: event.target.value })} /></label>
    <p className="form-hint">当前可选机构 {organizations.length} 个、门店 {stores.length} 个。</p></div>
}

function visibleScopeLabel(scope: VisibleScope): string {
  return [scope.organizationName, scope.storeName, scope.departmentName].filter(Boolean).join(' / ')
}

function memberScopeLabel(scope: MemberScope, visibleScopes: VisibleScope[]): string {
  if (scope.scopeType === 'tenant') return '全租户范围'
  const match = visibleScopes.find((item) => item.scopeType === scope.scopeType
    && item.organizationId === scope.organizationId
    && item.storeId === scope.storeId && item.departmentId === scope.departmentId)
  if (match) return visibleScopeLabel(match)
  if (scope.scopeType === 'store') return '门店授权范围（名称不可用）'
  if (scope.scopeType === 'department') return '部门授权范围（名称不可用）'
  return '机构授权范围（名称不可用）'
}

function scopeKey(scope: MemberScope, index: number): string {
  return [scope.scopeType, scope.organizationId ?? 'tenant', scope.storeId ?? '-', scope.departmentId ?? '-', index].join(':')
}

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTime.format(date)
}

function oneYearLater(): string {
  const date = new Date()
  date.setFullYear(date.getFullYear() + 1)
  return date.toISOString().slice(0, 10)
}