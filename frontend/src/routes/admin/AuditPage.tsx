import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { Button, EmptyState, Field, Input, PageHeader, Select, TableSkeleton, td, th } from '@/components/ui'
import { api, unwrap } from '@/lib/api/client'
import { formatDateTime } from '@/lib/format'

const ENTITIES = ['packages', 'bidders', 'documents', 'criteria_sets', 'evaluations', 'pipeline_steps', 'report_exports', 'kb_documents', 'users']

/** SCR-11b: nhật ký thao tác chỉ đọc, lọc theo người/thực thể/ngày (giờ VN). */
export function AuditPage() {
  const [p, setP] = useSearchParams()
  const filters = { actor_id: p.get('actor_id') || undefined, entity: p.get('entity') || undefined, from: p.get('from') || undefined, to: p.get('to') || undefined, page: Number(p.get('page') || 1) }
  const users = useQuery({ queryKey: ['users'], queryFn: () => unwrap(api.GET('/api/v1/users')) })
  const q = useQuery({ queryKey: ['audit', filters], queryFn: () => unwrap(api.GET('/api/v1/audit-logs', { params: { query: filters } })) })
  const set = (k: string, v: string) =>
    setP((x) => {
      if (v) x.set(k, v)
      else x.delete(k)
      if (k !== 'page') x.delete('page')
      return x
    })
  const pages = q.data ? Math.max(1, Math.ceil(q.data.total / q.data.page_size)) : 1
  return (
    <>
      <PageHeader title="Nhật ký thao tác" />
      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        <Field label="Người thực hiện" htmlFor="f_actor">
          <Select id="f_actor" value={filters.actor_id ?? ''} onChange={(e) => set('actor_id', e.target.value)}>
            <option value="">Tất cả</option>
            {users.data?.items.map((u) => (
              <option key={u.id} value={u.id}>
                {u.full_name} ({u.email})
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Thực thể" htmlFor="f_entity">
          <Select id="f_entity" value={filters.entity ?? ''} onChange={(e) => set('entity', e.target.value)}>
            <option value="">Tất cả</option>
            {ENTITIES.map((x) => (
              <option key={x}>{x}</option>
            ))}
          </Select>
        </Field>
        <Field label="Từ ngày" htmlFor="f_from">
          <Input id="f_from" type="date" value={filters.from ?? ''} onChange={(e) => set('from', e.target.value)} />
        </Field>
        <Field label="Đến ngày" htmlFor="f_to">
          <Input id="f_to" type="date" value={filters.to ?? ''} onChange={(e) => set('to', e.target.value)} />
        </Field>
      </div>
      {q.isPending ? (
        <TableSkeleton cols={5} />
      ) : q.isError ? (
        <EmptyState title="Không tải được nhật ký" action={<Button variant="secondary" onClick={() => q.refetch()}>Thử lại</Button>} />
      ) : q.data.items.length === 0 ? (
        <EmptyState title="Không có bản ghi phù hợp bộ lọc" />
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th className={th}>Thời điểm</th>
                  <th className={th}>Người</th>
                  <th className={th}>Hành động</th>
                  <th className={th}>Thực thể</th>
                  <th className={th}>Chi tiết</th>
                  <th className={th}>IP</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {q.data.items.map((l) => (
                  <tr key={l.id}>
                    <td className={`${td} whitespace-nowrap`}>{formatDateTime(l.created_at)}</td>
                    <td className={td}>{l.actor_email ?? 'Hệ thống'}</td>
                    <td className={`${td} font-mono text-xs`}>{l.action}</td>
                    <td className={`${td} text-xs`}>
                      {l.entity}
                      {l.entity_id && <span className="block font-mono text-slate-400">{l.entity_id.slice(0, 8)}</span>}
                    </td>
                    <td className={td}>
                      {(l.before || l.after) && (
                        <details>
                          <summary className="cursor-pointer text-xs text-blue-700">Xem</summary>
                          <pre className="mt-1 max-w-md overflow-auto text-xs whitespace-pre-wrap">{JSON.stringify({ before: l.before, after: l.after }, null, 1)}</pre>
                        </details>
                      )}
                    </td>
                    <td className={`${td} font-mono text-xs`}>{l.ip ?? ''}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="mt-3 flex items-center justify-end gap-2 text-sm" aria-label="Phân trang">
            <Button size="sm" variant="secondary" disabled={filters.page <= 1} onClick={() => set('page', String(filters.page - 1))}>
              Trước
            </Button>
            <span>
              Trang {filters.page}/{pages} · {q.data.total} bản ghi
            </span>
            <Button size="sm" variant="secondary" disabled={filters.page >= pages} onClick={() => set('page', String(filters.page + 1))}>
              Sau
            </Button>
          </nav>
        </>
      )}
    </>
  )
}
