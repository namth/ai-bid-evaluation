import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, Download, FileText, Send, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { ResultBadge } from '@/components/badges'
import { PdfViewer } from '@/components/PdfViewer'
import { Badge, Button, EmptyState, Skeleton, Textarea } from '@/components/ui'
import { api, unwrap, type S } from '@/lib/api/client'
import { toastError } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { DOC_STATUS, FORM_LABEL } from '@/lib/labels'
import { useDocuments, usePackage } from '@/lib/queries'
import { cn } from '@/lib/utils'

type Target = { documentId: string; page: number; quote?: string }
type Cite = { document_id?: string | null; file_name: string; page_number: number; exact_quote: string; quote_verified: boolean }

/** SCR-12 (DEC-080): sổ tay nhà thầu kiểu NotebookLM — tài liệu · hỏi đáp AI · kết quả & bản xuất. */
export function BidderNotebookPage() {
  const { id = '', bidderId = '' } = useParams()
  const pkg = usePackage(id)
  const docs = useDocuments(id)
  const [view, setView] = useState<Target | null>(null)

  if (pkg.isPending) return <Skeleton className="h-[80vh]" />
  if (pkg.isError) return <EmptyState title="Không tải được gói thầu" hint="Gói không tồn tại hoặc bạn chưa được phân công." />
  const bidder = pkg.data.bidders.find((b) => b.id === bidderId)
  if (!bidder) return <EmptyState title="Không tìm thấy nhà thầu" />
  const sources = (docs.data?.items ?? []).filter((d) => d.bidder_id === bidderId || d.kind === 'HSMT')
  const reviewable = pkg.data.status !== 'DRAFT' && pkg.data.status !== 'PROCESSING'

  return (
    <div className="-m-6 flex h-screen flex-col bg-slate-100">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-2">
        <Link to={`/packages/${id}`} className="text-slate-500 hover:text-slate-800" aria-label="Về chi tiết gói">
          <ArrowLeft className="size-5" />
        </Link>
        <h1 className="font-semibold">
          {pkg.data.code} · {bidder.name}
        </h1>
        {reviewable && (
          <Link to={`/packages/${id}/bidders/${bidderId}/review`} className="ml-auto">
            <Button size="sm" variant="secondary">
              Duyệt tiêu chí
            </Button>
          </Link>
        )}
      </header>
      <div className="flex min-h-0 flex-1 gap-3 p-3">
        <section aria-label="Nguồn tài liệu" className={cn('flex min-h-0 flex-col rounded-xl bg-white shadow-sm', view ? 'w-[40%] shrink-0' : 'w-52 shrink-0')}>
          {view ? (
            <>
              <div className="flex items-center gap-2 border-b border-slate-200 px-3 py-2 text-sm">
                <button className="text-slate-500 hover:text-slate-800" aria-label="Về danh sách nguồn" onClick={() => setView(null)}>
                  <ArrowLeft className="size-4" />
                </button>
                <span className="truncate font-medium">{sources.find((d) => d.id === view.documentId)?.original_name ?? 'Tài liệu'}</span>
              </div>
              <div className="min-h-0 flex-1">
                <PdfViewer documentId={view.documentId} page={view.page} quote={view.quote} onPage={(p) => setView({ ...view, page: p })} />
              </div>
            </>
          ) : (
            <>
              <h2 className="border-b border-slate-200 px-4 py-3 font-semibold">Nguồn ({sources.length})</h2>
              {docs.isPending ? (
                <Skeleton className="m-3 h-32" />
              ) : sources.length === 0 ? (
                <p className="p-4 text-sm text-slate-500">Nhà thầu chưa có tài liệu.</p>
              ) : (
                <ul className="min-h-0 flex-1 overflow-auto p-2">
                  {sources.map((d) => (
                    <li key={d.id}>
                      <button className="flex w-full items-start gap-2 rounded-md p-2 text-left text-sm hover:bg-slate-50" onClick={() => setView({ documentId: d.id, page: 1 })}>
                        <FileText className="mt-0.5 size-4 shrink-0 text-slate-400" aria-hidden />
                        <span className="min-w-0 flex-1">
                          <span className="block truncate font-medium">{d.original_name}</span>
                          <span className="text-xs text-slate-500">
                            {d.kind === 'HSMT' ? 'E-HSMT' : d.clarification_round ? `Làm rõ đợt ${d.clarification_round}` : 'E-HSDT'}
                            {d.page_count ? ` · ${d.page_count} trang` : ''}
                          </span>
                        </span>
                        {d.status !== 'READY' && <Badge className={DOC_STATUS[d.status].cls}>{DOC_STATUS[d.status].label}</Badge>}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </section>
        <Chat packageId={id} bidderId={bidderId} onCite={setView} />
        <Results packageId={id} bidderId={bidderId} onCite={setView} className={view ? 'hidden xl:flex' : 'flex'} />
      </div>
    </div>
  )
}

function Chat({ packageId, bidderId, onCite }: { packageId: string; bidderId: string; onCite: (t: Target) => void }) {
  const qc = useQueryClient()
  const key = ['chat', packageId, bidderId]
  const path = { params: { path: { package_id: packageId, bidder_id: bidderId } } }
  const thread = useQuery({ queryKey: key, queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/bidders/{bidder_id}/chat', path)) })
  const [q, setQ] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const ask = useMutation({
    mutationFn: (question: string) => unwrap(api.POST('/api/v1/packages/{package_id}/bidders/{bidder_id}/chat', { ...path, body: { question } })),
    onSuccess: (r) => {
      setQ('')
      qc.setQueryData(key, (old: S['ChatThread'] | undefined) => ({ items: [...(old?.items ?? []), ...r.items] }))
    },
    onError: toastError,
  })
  const clear = useMutation({
    mutationFn: () => unwrap(api.DELETE('/api/v1/packages/{package_id}/bidders/{bidder_id}/chat', path)),
    onSuccess: () => qc.setQueryData(key, { items: [] }),
    onError: toastError,
  })
  const items = thread.data?.items ?? []
  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [items.length, ask.isPending])

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (q.trim() && !ask.isPending) ask.mutate(q.trim())
  }

  return (
    <section aria-label="Hỏi đáp AI" className="flex min-w-[280px] flex-1 flex-col rounded-xl bg-white shadow-sm">
      <div className="flex items-center border-b border-slate-200 px-4 py-3">
        <h2 className="font-semibold">Hỏi đáp AI</h2>
        {items.length > 0 && (
          <Button size="sm" variant="ghost" className="ml-auto" loading={clear.isPending} onClick={() => confirm('Xoá toàn bộ lịch sử hỏi đáp của bạn với nhà thầu này?') && clear.mutate()}>
            <Trash2 className="size-4" aria-hidden /> Xoá lịch sử
          </Button>
        )}
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-auto p-4" aria-live="polite">
        {thread.isPending ? (
          <Skeleton className="h-24" />
        ) : thread.isError ? (
          <p className="text-sm text-red-700">Không tải được lịch sử hỏi đáp.</p>
        ) : items.length === 0 && !ask.isPending ? (
          <div className="mx-auto max-w-md pt-10 text-center text-sm text-slate-500">
            <p className="font-medium text-slate-700">Hỏi AI về hồ sơ của nhà thầu này</p>
            <p className="mt-1">AI trả lời dựa trên tài liệu đã tải, kèm trích dẫn trang. Câu trả lời chỉ để tham khảo, không thay đổi kết quả đánh giá.</p>
          </div>
        ) : (
          items.map((m) =>
            m.role === 'user' ? (
              <div key={m.id} className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-sm bg-blue-600 px-4 py-2 text-sm whitespace-pre-wrap text-white">
                {m.content}
              </div>
            ) : (
              <div key={m.id} className="max-w-[90%] space-y-2 text-sm">
                <p className="whitespace-pre-wrap">{m.content}</p>
                {m.citations.length > 0 && <Citations items={m.citations} onCite={onCite} />}
                <p className="text-xs text-slate-400">{formatDateTime(m.created_at)}</p>
              </div>
            ),
          )
        )}
        {ask.isPending && (
          <>
            <div className="ml-auto w-fit max-w-[80%] rounded-2xl rounded-br-sm bg-blue-600/70 px-4 py-2 text-sm whitespace-pre-wrap text-white">{ask.variables}</div>
            <p className="animate-pulse text-sm text-slate-500">AI đang đọc hồ sơ…</p>
          </>
        )}
        <div ref={end} />
      </div>
      <form onSubmit={submit} className="flex items-end gap-2 border-t border-slate-200 p-3">
        <Textarea
          aria-label="Câu hỏi"
          rows={2}
          maxLength={2000}
          placeholder="Vd: Doanh thu bình quân 3 năm gần nhất là bao nhiêu?"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) submit(e)
          }}
        />
        <Button type="submit" aria-label="Gửi câu hỏi" loading={ask.isPending} disabled={!q.trim()}>
          <Send className="size-4" aria-hidden />
        </Button>
      </form>
    </section>
  )
}

function Citations({ items, onCite }: { items: Cite[]; onCite: (t: Target) => void }) {
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((c, i) => (
        <li key={i}>
          <button
            disabled={!c.document_id}
            title={c.exact_quote}
            onClick={() => c.document_id && onCite({ documentId: c.document_id, page: c.page_number, quote: c.exact_quote })}
            className={cn('flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs', c.quote_verified ? 'border-green-300 bg-green-50 text-green-800 hover:bg-green-100' : 'border-amber-300 bg-amber-50 text-amber-800', !c.document_id && 'cursor-not-allowed opacity-60')}
          >
            {c.quote_verified ? <Check className="size-3" aria-label="đã xác minh" /> : <X className="size-3" aria-label="chưa xác minh" />}
            {c.file_name} · tr. {c.page_number}
          </button>
        </li>
      ))}
    </ul>
  )
}

function Results({ packageId, bidderId, onCite, className }: { packageId: string; bidderId: string; onCite: (t: Target) => void; className: string }) {
  const evs = useQuery({
    queryKey: ['evaluations', packageId, bidderId],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/bidders/{bidder_id}/evaluations', { params: { path: { package_id: packageId, bidder_id: bidderId } } })),
  })
  const exports = useQuery({
    queryKey: ['exports', packageId],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/exports', { params: { path: { package_id: packageId } } })),
  })
  const items = evs.data?.items ?? []
  const forms = (['MAU_01', 'MAU_02', 'MAU_02B'] as const).filter((f) => items.some((e) => e.criterion.form === f))
  const [tab, setTab] = useState<S['CriteriaForm'] | null>(null)
  const form = tab ?? forms[0]

  return (
    <section aria-label="Kết quả AI và bản xuất" className={cn(className, 'w-[32%] max-w-[520px] min-w-[260px] shrink-0 flex-col rounded-xl bg-white shadow-sm')}>
      <h2 className="border-b border-slate-200 px-4 py-3 font-semibold">Kết quả đánh giá</h2>
      {forms.length > 0 && (
        <div role="tablist" aria-label="Mẫu đánh giá" className="flex border-b border-slate-200">
          {forms.map((f) => (
            <button key={f} role="tab" aria-selected={f === form} className={cn('px-3 py-2 text-sm', f === form ? 'border-b-2 border-blue-700 font-medium text-blue-800' : 'text-slate-600 hover:text-slate-900')} onClick={() => setTab(f)}>
              {FORM_LABEL[f]}
            </button>
          ))}
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-auto">
        {evs.isPending ? (
          <Skeleton className="m-3 h-32" />
        ) : evs.isError ? (
          <p className="p-4 text-sm text-red-700">Không tải được kết quả.</p>
        ) : items.length === 0 ? (
          <p className="p-4 text-sm text-slate-500">Chưa có kết quả — pipeline AI chưa chạy xong cho nhà thầu này.</p>
        ) : (
          <ul className="divide-y divide-slate-100">
            {items
              .filter((e) => e.criterion.form === form)
              .map((e) => (
                <li key={e.id}>
                  <details className="group px-3 py-2 text-sm">
                    <summary className="flex cursor-pointer list-none items-start gap-2">
                      <span className="w-10 shrink-0 font-mono text-xs text-slate-500">{e.criterion.code}</span>
                      <span className="flex-1">{e.criterion.title}</span>
                      <span className="flex shrink-0 flex-col items-end gap-1">
                        <ResultBadge result={e.ai_result} />
                        {e.expert_result && <ResultBadge result={e.expert_result} />}
                      </span>
                    </summary>
                    <div className="mt-2 space-y-2 pl-12">
                      {e.ai_reason && <p className="whitespace-pre-line text-slate-700">{e.ai_reason}</p>}
                      {e.expert_comment && <p className="text-slate-600">Chuyên gia: {e.expert_comment}</p>}
                      {Object.keys(e.extracted_fields).length > 0 && (
                        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
                          {Object.entries(e.extracted_fields).map(([k, v]) => (
                            <div key={k} className="contents">
                              <dt className="text-slate-500">{k}</dt>
                              <dd className="font-medium break-words">{String((v as { value?: unknown })?.value ?? v)}</dd>
                            </div>
                          ))}
                        </dl>
                      )}
                      {e.citations.length > 0 && <Citations items={e.citations} onCite={onCite} />}
                    </div>
                  </details>
                </li>
              ))}
          </ul>
        )}
      </div>
      <div className="border-t border-slate-200 p-3">
        <h3 className="mb-1 text-sm font-semibold">Bản xuất Excel của gói</h3>
        {exports.isPending ? (
          <Skeleton className="h-8" />
        ) : !exports.data?.items.length ? (
          <p className="text-xs text-slate-500">Chưa có bản xuất (tạo ở màn Tổng hợp).</p>
        ) : (
          <ul className="max-h-32 space-y-1 overflow-auto text-sm">
            {exports.data.items.map((x) => (
              <li key={x.id} className="flex items-center gap-2">
                <span className="flex-1 text-slate-600">
                  {formatDateTime(x.created_at)} {x.is_draft && <Badge className="bg-slate-100 text-slate-600">Nháp</Badge>}
                </span>
                {x.status === 'READY' ? (
                  <a className="inline-flex items-center gap-1 text-blue-700 hover:underline" href={`/api/v1/exports/${x.id}/download`}>
                    <Download className="size-3.5" aria-hidden /> Tải zip
                  </a>
                ) : (
                  <span className="text-xs text-slate-500">{x.status === 'PROCESSING' ? 'Đang tạo…' : 'Lỗi'}</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
