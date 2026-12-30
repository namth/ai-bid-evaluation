import { useQuery } from '@tanstack/react-query'
import { Link, useParams } from 'react-router'
import { Badge, Button, Card, EmptyState, PageHeader, Skeleton } from '@/components/ui'
import { api, unwrap } from '@/lib/api/client'
import { formatDate, formatDateTime } from '@/lib/format'
import { DOC_STATUS, KB_TYPE } from '@/lib/labels'

/** SCR-08: metadata, chunk theo Điều/Khoản, trạng thái xử lý, các phiên bản. */
export function KbDetailPage() {
  const { id = '' } = useParams()
  const q = useQuery({
    queryKey: ['kb-doc', id],
    queryFn: () => unwrap(api.GET('/api/v1/kb/documents/{kb_id}', { params: { path: { kb_id: id } } })),
    refetchInterval: (x) => (x.state.data && !['READY', 'FAILED'].includes(x.state.data.processing_status) ? 5000 : false),
  })
  if (q.isPending) return <Skeleton className="h-96" />
  if (q.isError) return <EmptyState title="Không tìm thấy văn bản" action={<Link to="/kb"><Button variant="secondary">Về kho tri thức</Button></Link>} />
  const d = q.data
  return (
    <>
      <PageHeader title={d.title} actions={<a href={`/api/v1/documents/${d.document_id}/pdf`} target="_blank" rel="noreferrer"><Button variant="secondary">Mở PDF</Button></a>}>
        <p className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
          <span className="font-mono">{d.doc_key}</span> · {KB_TYPE[d.kb_type]} · v{d.version} · hiệu lực {d.effective_date ? formatDate(d.effective_date) : '—'} · {d.page_count ?? '?'} trang ·{' '}
          <Badge className={DOC_STATUS[d.processing_status]?.cls ?? 'bg-slate-100'}>{DOC_STATUS[d.processing_status]?.label ?? d.processing_status}</Badge>
        </p>
      </PageHeader>
      <div className="grid gap-6 lg:grid-cols-[1fr_280px]">
        <Card>
          <h2 className="mb-3 font-semibold">Các đoạn đã tách ({d.chunks.length})</h2>
          {d.chunks.length === 0 ? (
            <p className="text-sm text-slate-500">Chưa có đoạn nào — văn bản đang xử lý hoặc xử lý lỗi.</p>
          ) : (
            <ol className="space-y-3">
              {d.chunks.map((c, i) => {
                const m = c.meta as { article?: string; clause?: string; heading?: string }
                return (
                  <li key={i} className="rounded-md border border-slate-200 p-3 text-sm">
                    <p className="mb-1 text-xs text-slate-500">
                      {[m.heading, m.article && `Điều ${m.article}`, m.clause && `Khoản ${m.clause}`].filter(Boolean).join(' · ')} · tr. {c.page_start}
                      {c.page_end !== c.page_start && `–${c.page_end}`}
                    </p>
                    <p className="whitespace-pre-line">{c.text}</p>
                  </li>
                )
              })}
            </ol>
          )}
        </Card>
        <Card>
          <h2 className="mb-3 font-semibold">Phiên bản</h2>
          <ul className="space-y-2 text-sm">
            {d.versions.map((v) => (
              <li key={v.id} className="flex items-center justify-between gap-2">
                {v.id === d.id ? (
                  <span className="font-medium">v{v.version} (đang xem)</span>
                ) : (
                  <Link to={`/kb/${v.id}`} className="text-blue-700 hover:underline">
                    v{v.version}
                  </Link>
                )}
                <span className="text-xs text-slate-500">{v.status === 'ACTIVE' ? 'Đang dùng' : 'Đã thay thế'} · {formatDateTime(v.created_at)}</span>
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  )
}
