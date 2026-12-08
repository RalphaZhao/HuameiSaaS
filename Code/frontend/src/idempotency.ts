export interface IdempotencyIdentity {
  operation: string
  memberId?: string | null
  grantId?: string | null
  resourceId?: string | null
}

export class IdempotencyKeys {
  private readonly keys = new Map<string, string>()

  keyFor(identity: IdempotencyIdentity, body: unknown): string {
    const fingerprint = JSON.stringify({
      operation: identity.operation,
      memberId: identity.memberId ?? null,
      grantId: identity.grantId ?? null,
      resourceId: identity.resourceId ?? null,
      body,
    })
    const existing = this.keys.get(fingerprint)
    if (existing) return existing
    const key = crypto.randomUUID()
    this.keys.set(fingerprint, key)
    return key
  }

  clear(): void {
    this.keys.clear()
  }
}