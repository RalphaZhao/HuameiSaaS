import type { FormEvent } from 'react'
import {
  deliveryStatusLabels,
  grantStatusLabels,
  memberStatusLabels,
  type GrantInput,
  type MemberDetail,
  type MemberPermissions,
} from './members'
import { uniqueOrganizations, uniqueStores } from './organizations'
import type { VisibleScope } from './workspace'

export interface MemberFormState {
  username: string
  displayName: string
  contact: string
  invitationNote: string
  roleCode: string
  scopeId: string
  validFrom: string
  validUntil: string
}

export const emptyMemberForm: MemberFormState = {
  username: '',
  displayName: '',
  contact: '',
  invitationNote: '',
  roleCode: '',
  scopeId: '',
  validFrom: '',
  validUntil: '',
}

export function newMemberForm(scopes: VisibleScope[]): MemberFormState {
  return { ...emptyMemberForm, scopeId: scopes[0]?.id ?? '', validFrom: today(), validUntil: oneYearLater() }
}

export function grantFromForm(form: MemberFormState, visibleScopes: VisibleScope[]): GrantInput | undefined {
  const chosen = visibleScopes.find((item) => item.id === form.scopeId)
  if (!chosen || !form.validFrom || !form.validUntil) return undefined
  return {
    roleCode: form.roleCode.trim(),
    organizationId: chosen.organizationId,
    storeId: chosen.storeId,
    departmentId: chosen.departmentId,
    validFrom: form.validFrom,
    validUntil: form.validUntil,
  }
}

export function MemberDetailPanel(props: {
  selected: MemberDetail
  detailPending: boolean
  detailError: string
  permissions: MemberPermissions
  visibleScopes: VisibleScope[]
  profile: { displayName: string; contact: string }
  setProfile: (value: { displayName: string; contact: string }) => void
  profileBusy: boolean
  actionError: string
  actionNotice: string
  conflict: boolean
  statusReason: string
  setStatusReason: (value: string) => void
  grantReason: string
  setGrantReason: (value: string) => void
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  onRefresh: () => void
  onClose: () => void
  onProfile: (event: FormEvent<HTMLFormElement>) => void
  onRenew: () => void
  onChangeStatus: (event: FormEvent<HTMLFormElement>) => void
  onReplaceGrants: (event: FormEvent<HTMLFormElement>) => void
}) {
  const member = props.selected
  return <section className="detail-section member-detail" aria-labelledby="member-detail-heading">
    <div className="section-heading"><div><h3 id="member-detail-heading">{member.displayName}</h3><p>@{member.username} · 版本 {member.version}</p></div>
      <button type="button" className="quiet-button" onClick={props.onClose}>关闭详情</button></div>
    {props.detailPending && <p role="status">正在刷新成员详情</p>}
    {props.detailError && <p className="auth-error" role="alert">{props.detailError}</p>}
    <dl className="service-grid"><div><dt>账号状态</dt><dd>{memberStatusLabels[member.status]}</dd></div>
      <div><dt>联系方式</dt><dd>{member.contact || '—'}</dd></div>
      <div><dt>邀请状态</dt><dd>{member.invitation ? deliveryStatusLabels[member.invitation.deliveryStatus] : '无邀请'}</dd></div>
      <div><dt>邀请有效至</dt><dd>{formatDate(member.invitation?.expiresAt ?? null)}</dd></div></dl>
    <h4>有效授权</h4>
    {member.grants.length === 0 ? <p className="empty-inline">暂无授权记录。</p> : <div className="tenant-table-wrap"><table className="tenant-table">
      <thead><tr><th>角色</th><th>范围</th><th>状态</th><th>有效期</th></tr></thead>
      <tbody>{member.grants.map((grant) => <tr key={grant.id ?? grant.roleCode + grant.organizationId}>
        <td>{grant.roleName || grant.roleCode}</td><td>{grantScopeLabel(grant)}</td>
        <td>{grantStatusLabels[grant.status]}</td><td>{grant.validFrom} 至 {grant.validUntil}</td></tr>)}</tbody>
    </table></div>}
    {props.permissions.canManage && <form className="auth-form member-action" onSubmit={props.onProfile}>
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
    {props.permissions.canReplaceGrants && <form className="auth-form member-action" onSubmit={props.onReplaceGrants}>
      <h4>替换基础范围</h4><label>替换原因<input required value={props.grantReason} disabled={props.profileBusy}
        onChange={(event) => props.setGrantReason(event.target.value)} /></label>
      <MemberGrantFields form={props.form} setForm={props.setForm} visibleScopes={props.visibleScopes} busy={props.profileBusy} />
      <button className="primary-button" disabled={props.profileBusy}>替换全部授权</button></form>}
    {props.actionError && <p className="auth-error" role="alert">{props.actionError}</p>}
    {props.actionNotice && <p className="success-message" role="status">{props.actionNotice}</p>}
    {props.conflict && <button type="button" className="quiet-button" onClick={props.onRefresh}>刷新成员详情</button>}
  </section>
}

export function MemberFormFields({ form, setForm, visibleScopes, busy }: {
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  visibleScopes: VisibleScope[]
  busy: boolean
}) {
  return <>
    <div className="tenant-fields"><label>账号<input required value={form.username} disabled={busy}
      onChange={(event) => setForm({ ...form, username: event.target.value })} /></label>
      <label>显示名称<input required value={form.displayName} disabled={busy}
        onChange={(event) => setForm({ ...form, displayName: event.target.value })} /></label>
      <label>联系方式<input required value={form.contact} disabled={busy}
        onChange={(event) => setForm({ ...form, contact: event.target.value })} /></label>
      <label>邀请备注<input value={form.invitationNote} disabled={busy}
        onChange={(event) => setForm({ ...form, invitationNote: event.target.value })} /></label></div>
    <MemberGrantFields form={form} setForm={setForm} visibleScopes={visibleScopes} busy={busy} />
  </>
}

function MemberGrantFields({ form, setForm, visibleScopes, busy }: {
  form: MemberFormState
  setForm: (value: MemberFormState) => void
  visibleScopes: VisibleScope[]
  busy: boolean
}) {
  const chosen = visibleScopes.find((item) => item.id === form.scopeId)
  const organizations = uniqueOrganizations(visibleScopes)
  const stores = uniqueStores(visibleScopes, chosen?.organizationId ?? '')
  return <div className="tenant-fields"><label>角色编码<input required value={form.roleCode} disabled={busy}
    placeholder="例如 tenant_admin" onChange={(event) => setForm({ ...form, roleCode: event.target.value })} /></label>
    <label>授权范围<select required value={form.scopeId} disabled={busy}
      onChange={(event) => setForm({ ...form, scopeId: event.target.value })}><option value="">请选择范围</option>
      {visibleScopes.map((item) => <option key={item.id} value={item.id}>{visibleScopeLabel(item)}</option>)}</select></label>
    <label>开始日期<input required type="date" value={form.validFrom} disabled={busy}
      onChange={(event) => setForm({ ...form, validFrom: event.target.value })} /></label>
    <label>结束日期<input required type="date" value={form.validUntil} disabled={busy}
      onChange={(event) => setForm({ ...form, validUntil: event.target.value })} /></label>
    <p className="form-hint">当前可选机构 {organizations.length} 个、门店 {stores.length} 个。</p></div>
}

function visibleScopeLabel(scope: VisibleScope): string {
  return [scope.organizationName, scope.storeName, scope.departmentName].filter(Boolean).join(' / ')
}

function grantScopeLabel(grant: { organizationName: string; storeName: string | null; departmentName: string | null }): string {
  return [grant.organizationName, grant.storeName, grant.departmentName].filter(Boolean).join(' / ')
}

const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
function formatDate(value: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : dateTime.format(date)
}

function today(): string {
  return new Date().toISOString().slice(0, 10)
}

function oneYearLater(): string {
  const date = new Date()
  date.setFullYear(date.getFullYear() + 1)
  return date.toISOString().slice(0, 10)
}