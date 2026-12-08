export class IdempotencyKeys {
  private readonly keys = new Map<string, string>()

  keyFor(body: unknown): string {
    const fingerprint = JSON.stringify(body)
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