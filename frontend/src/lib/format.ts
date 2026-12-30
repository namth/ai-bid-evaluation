/** Tiền là số nguyên đồng (INV-3): API trả chuỗi hoặc số nguyên; chỉ định dạng, không tính toán. */
export function formatVnd(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === '') return '—'
  const s = String(v)
  if (!/^-?\d+$/.test(s)) return s
  const neg = s.startsWith('-')
  const digits = neg ? s.slice(1) : s
  return (neg ? '-' : '') + digits.replace(/\B(?=(\d{3})+(?!\d))/g, '.') + ' ₫'
}

/** "1.234.567" → 1234567; rỗng → null; sai định dạng → undefined. */
export function parseVnd(input: string): number | null | undefined {
  const t = input.trim()
  if (!t) return null
  if (!/^\d{1,3}(\.\d{3})*$|^\d+$/.test(t)) return undefined
  const n = Number(t.replaceAll('.', ''))
  return Number.isSafeInteger(n) ? n : undefined
}

export function formatDate(v: string | null | undefined): string {
  if (!v) return '—'
  const d = v.length === 10 ? new Date(v + 'T00:00:00') : new Date(v)
  return d.toLocaleDateString('vi-VN')
}

export function formatDateTime(v: string | null | undefined): string {
  if (!v) return '—'
  return new Date(v).toLocaleString('vi-VN', { dateStyle: 'short', timeStyle: 'short' })
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(0)} KB`
  return `${(n / 1024 ** 2).toFixed(1)} MB`
}
