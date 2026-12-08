import { useRef, useState, type FormEvent } from 'react'
import { handleTenantError, tenantApi, type Onboarding, type ServiceFields } from './tenants'

const serviceLabels: Record<keyof ServiceFields, string> = {
  legalName: '服务主体',
  subjectIdentifier: '主体标识',
  contactName: '联系人',
  contactPhone: '联系电话',
  validFrom: '有效期开始',
  validUntil: '有效期结束',
}

const steps = ['服务主体及有效期', '初始机构、门店和部门', '首位管理员']
const initial = {
  code: '',
  name: '',
  legalName: '',
  subjectIdentifier: '',
  contactName: '',
  contactPhone: '',
  validFrom: '',
  validUntil: '',
  organizationCode: '',
  organizationName: '',
  storeCode: '',
  storeName: '',
  address: '',
  confirmedBy: '',
  departmentCode: '',
  departmentName: '',
  scope: 'organization',
  username: '',
  displayName: '',
  contact: '',
}

export function TenantOnboarding({ onCancel, onCreated, onExpired }: {
  onCancel: () => void
  onCreated: (id: string) => void
  onExpired: () => void
}) {
  const [step, setStep] = useState(0)
  const [fields, setFields] = useState(initial)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submissions = useRef(new Map<string, string>())
  const submissionLock = useRef(false)

  function update(name: keyof typeof initial, value: string) {
    setFields((current) => ({ ...current, [name]: value }))
    setError('')
  }

  function field(name: keyof typeof initial, label: string, type = 'text') {
    const inputId = `onboarding-${name}`
    return (
      <label key={name} htmlFor={inputId}>
        {label}
        <input
          id={inputId}
          required
          type={type}
          value={fields[name]}
          disabled={busy}
          onChange={(event) => update(name, event.target.value)}
        />
      </label>
    )
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || submissionLock.current) return
    setError('')
    if (step === 0 && fields.validFrom > fields.validUntil) {
      setError('有效期结束日期应晚于或等于开始日期。')
      return
    }
    if (step < 2) {
      setStep(step + 1)
      return
    }

    const body: Onboarding = {
      tenant: {
        code: fields.code,
        name: fields.name,
        legalName: fields.legalName,
        subjectIdentifier: fields.subjectIdentifier,
        contactName: fields.contactName,
        contactPhone: fields.contactPhone,
        validFrom: fields.validFrom,
        validUntil: fields.validUntil,
      },
      organization: { code: fields.organizationCode, name: fields.organizationName },
      store: {
        code: fields.storeCode,
        name: fields.storeName,
        address: fields.address,
        confirmedBy: fields.confirmedBy,
      },
      department: {
        code: fields.departmentCode,
        name: fields.departmentName,
        scope: fields.scope === 'store' ? 'store' : 'organization',
      },
      administrator: {
        username: fields.username,
        displayName: fields.displayName,
        contact: fields.contact,
      },
    }
    const fingerprint = JSON.stringify(body)
    let key = submissions.current.get(fingerprint)
    if (!key) {
      key = crypto.randomUUID()
      submissions.current.set(fingerprint, key)
    }

    submissionLock.current = true
    setBusy(true)
    try {
      const result = await tenantApi.onboard(body, key)
      onCreated(result.tenantId)
    } catch (failure) {
      handleTenantError(failure, onExpired, setError)
    } finally {
      submissionLock.current = false
      setBusy(false)
    }
  }

  return (
    <section className="panel tenant-onboarding" aria-labelledby="onboarding-title">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">租户入驻</p>
          <h2 id="onboarding-title">三步开通租户</h2>
        </div>
        <button type="button" className="quiet-button" disabled={busy} onClick={onCancel}>取消</button>
      </div>
      <ol className="tenant-steps" aria-label="开通进度">
        {steps.map((item, index) => (
          <li key={item} aria-current={index === step ? 'step' : undefined}>
            <span>{index + 1}</span>{item}
          </li>
        ))}
      </ol>
      <form className="auth-form" onSubmit={submit}>
        <div className="tenant-fields">
          {step === 0 && <>
            {field('code', '租户编码')}
            {field('name', '租户名称')}
            {(Object.keys(serviceLabels) as (keyof ServiceFields)[]).map((name) =>
              field(name, serviceLabels[name], name.startsWith('valid') ? 'date' : 'text'))}
          </>}
          {step === 1 && <>
            {field('organizationCode', '机构编码')}
            {field('organizationName', '机构名称')}
            {field('storeCode', '门店编码')}
            {field('storeName', '门店名称')}
            {field('address', '门店地址')}
            {field('confirmedBy', '资料确认人')}
            {field('departmentCode', '部门编码')}
            {field('departmentName', '部门名称')}
            <label htmlFor="onboarding-scope">部门归属
              <select id="onboarding-scope" value={fields.scope} disabled={busy}
                onChange={(event) => update('scope', event.target.value)}>
                <option value="organization">机构共用</option>
                <option value="store">归属门店</option>
              </select>
            </label>
          </>}
          {step === 2 && <>
            {field('username', '管理员账号')}
            {field('displayName', '管理员姓名')}
            {field('contact', '管理员联系方式', 'tel')}
            <p className="form-hint">提交后将生成待激活管理员和邀请记录。</p>
          </>}
        </div>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <div className="form-actions">
          {step > 0 && (
            <button type="button" className="quiet-button" disabled={busy} onClick={() => {
              setStep(step - 1)
              setError('')
            }}>上一步</button>
          )}
          <button className="primary-button" disabled={busy}>
            {step < 2 ? '下一步' : busy ? '正在开通' : '确认开通'}
          </button>
        </div>
      </form>
    </section>
  )
}