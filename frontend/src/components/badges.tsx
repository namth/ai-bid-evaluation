import { Badge } from './ui'
import { PACKAGE_STATUS, RESULT } from '@/lib/labels'
import type { S } from '@/lib/api/client'

export function StatusBadge({ status }: { status: S['PackageStatus'] }) {
  const s = PACKAGE_STATUS[status]
  return <Badge className={s.cls}>{s.label}</Badge>
}

export function ResultBadge({ result }: { result: string | null | undefined }) {
  const r = RESULT[result ?? 'PENDING'] ?? RESULT.PENDING
  return <Badge className={r.cls}>{r.label}</Badge>
}
