import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, Check, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { ResultBadge } from '@/components/badges'
import { PdfViewer } from '@/components/PdfViewer'
import { Badge, EmptyState, Select, Skeleton, Textarea } from '@/components/ui'
import { api, ApiError, unwrap, type S } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { splitByQuote } from '@/lib/highlight'
import { FORM_LABEL, RESULT } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { useDocuments, usePackage } from '@/lib/queries'

type Ev = S['EvaluationOut']
type Target = { documentId: string; page: number; quote?: string; ocr?: boolean }

/** SCR-05: duyệt chia đôi — trái PDF, phải tiêu chí theo mẫu; click citation → nhảy trang + tô sáng. */
export function ReviewPage() {
  const { id = '', bidderId = '' } = useParams()
  const me = useUser()
  const [params, setParams] = useSearchParams()
  const pkg = usePackage(id)
  const docs = useDocuments(id)
  const evs = useQuery({
    queryKey: ['evaluations', id, bidderId],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/bidders/{bidder_id}/evaluations', { params: { path: { package_id: id, bidder_id: bidderId } } })),
  })
  const [target, setTarget] = useState<Target | null>(null)

  const items = useMemo(() => evs.data?.items ?? [], [evs.data])
  const forms = useMemo(() => (['MAU_01', 'MAU_02', 'MAU_02B'] as const).filter((f) => items.some((e) => formOf(e) === f)), [items])
  const form = (params.get('form') as S['CriteriaForm'] | null) ?? forms[0] ?? 'MAU_01'
  const selectedId = params.get('ev') ?? items.find((e) => formOf(e) === form)?.id
  const selected = items.find((e) => e.id === selectedId)
  const bidderDocs = (docs.data?.items ?? []).filter((d) => d.bidder_id === bidderId && d.kind !== 'HSMT')

  // Mặc định mở tài liệu đầu tiên của nhà thầu
  const view: Target | null = target ?? (bidderDocs[0] ? { documentId: bidderDocs[0].id, page: 1 } : null)

  const select = (ev: Ev) => {
    setParams((p) => {
      p.set('ev', ev.id)
      return p
    }, { replace: true })
    const c = ev.citations[0]
    if (c) setTarget({ documentId: c.document_id, page: c.page_number, quote: c.exact_quote, ocr: c.text_source === 'OCR' })
  }

  if (pkg.isPending || evs.isPending) return <Skeleton className="h-[80vh]" />
  if (pkg.isError || evs.isError) return <EmptyState title="Không tải được dữ liệu duyệt" hint="Gói hoặc nhà thầu không tồn tại, hoặc bạn chưa được phân công." />
  const bidder = pkg.data.bidders.find((b) => b.id === bidderId)
  const canWrite = me.role === 'CHUYEN_VIEN' && pkg.data.status === 'EXPERT_REVIEW' // backend: chỉ CV ghi KQ chuyên gia
  const done = items.filter((e) => e.expert_result).length

  return (
    <div className="-m-6 flex h-screen flex-col">
      <header className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-2">
        <Link to={`/packages/${id}`} className="text-slate-500 hover:text-slate-800" aria-label="Về chi tiết gói">
          <ArrowLeft className="size-5" />
        </Link>
        <h1 className="font-semibold">
          {pkg.data.code} · {bidder?.name ?? 'Nhà thầu'}
        </h1>
        <span className="text-sm text-slate-500">
          Đã duyệt {done}/{items.length} tiêu chí
        </span>
        {!canWrite && <Badge className="bg-slate-100 text-slate-600">Chỉ xem</Badge>}
        {bidderDocs.length > 0 && view && (
          <Select className="ml-auto w-72" aria-label="Chọn tài liệu" value={view.documentId} onChange={(e) => setTarget({ documentId: e.target.value, page: 1 })}>
            {bidderDocs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.original_name}
                {d.clarification_round ? ` (làm rõ đợt ${d.clarification_round})` : ''}
              </option>
            ))}
          </Select>
        )}
      </header>
      <div className="flex min-h-0 flex-1">
        <section className="flex min-w-0 flex-1 flex-col border-r border-slate-200" aria-label="Xem tài liệu">
          {view ? (
            <>
              <div className="min-h-0 flex-1">
                <PdfViewer documentId={view.documentId} page={view.page} quote={view.quote} onPage={(p) => setTarget({ ...view, page: p })} />
              </div>
              {view.ocr && view.quote && <OcrPanel documentId={view.documentId} page={view.page} quote={view.quote} />}
            </>
          ) : (
            <EmptyState title="Nhà thầu chưa có tài liệu" />
          )}
        </section>
        <section className="flex w-[44%] max-w-[760px] min-w-[420px] flex-col bg-white" aria-label="Tiêu chí">
          <div role="tablist" aria-label="Mẫu đánh giá" className="flex border-b border-slate-200">
            {(forms.length ? forms : (['MAU_01'] as const)).map((f) => (
              <button
                key={f}
                role="tab"
                aria-selected={f === form}
                className={cn('px-4 py-2 text-sm', f === form ? 'border-b-2 border-blue-700 font-medium text-blue-800' : 'text-slate-600 hover:text-slate-900')}
                onClick={() => setParams({ form: f }, { replace: true })}
              >
                {FORM_LABEL[f]}
              </button>
            ))}
          </div>
          {items.length === 0 ? (
            <div className="p-4">
              <EmptyState title="Chưa có kết quả đánh giá" hint="Pipeline AI chưa chạy xong cho nhà thầu này." />
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 flex-col">
              <CriteriaList items={items.filter((e) => formOf(e) === form)} selectedId={selectedId} onSelect={select} />
              {selected && <EvaluationDetail key={selected.id} ev={selected} canWrite={canWrite} packageId={id} bidderId={bidderId} onCite={setTarget} />}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}

const formOf = (e: Ev) => e.criterion.form

function CriteriaList({ items, selectedId, onSelect }: { items: Ev[]; selectedId?: string; onSelect: (e: Ev) => void }) {
  const refs = useRef(new Map<string, HTMLButtonElement>())
  function onKey(e: React.KeyboardEvent, idx: number) {
    const next = e.key === 'ArrowDown' ? idx + 1 : e.key === 'ArrowUp' ? idx - 1 : -1
    if (next < 0 || next >= items.length) return
    e.preventDefault()
    onSelect(items[next])
    refs.current.get(items[next].id)?.focus()
  }
  return (
    <ul className="max-h-[40%] shrink-0 overflow-auto border-b border-slate-200" role="listbox" aria-label="Danh sách tiêu chí (dùng phím mũi tên)">
      {items.map((e, i) => (
        <li key={e.id}>
          <button
            ref={(el) => {
              if (el) refs.current.set(e.id, el)
            }}
            role="option"
            aria-selected={e.id === selectedId}
            tabIndex={e.id === selectedId || (!selectedId && i === 0) ? 0 : -1}
            onKeyDown={(k) => onKey(k, i)}
            onClick={() => onSelect(e)}
            className={cn('flex w-full items-start gap-2 px-3 py-2 text-left text-sm hover:bg-slate-50', e.id === selectedId && 'bg-blue-50')}
          >
            <span className="w-12 shrink-0 font-mono text-xs text-slate-500">{e.criterion.code}</span>
            <span className="flex-1">{e.criterion.title}</span>
            <span className="flex shrink-0 flex-col items-end gap-1">
              <ResultBadge result={e.ai_result} />
              {e.expert_result ? <ResultBadge result={e.expert_result} /> : <span className="text-xs text-slate-400">chưa duyệt</span>}
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}

function EvaluationDetail({ ev, canWrite, packageId, bidderId, onCite }: { ev: Ev; canWrite: boolean; packageId: string; bidderId: string; onCite: (t: Target) => void }) {
  const qc = useQueryClient()
  const [result, setResult] = useState<S['ExpertResult'] | ''>(ev.expert_result ?? '')
  const [comment, setComment] = useState(ev.expert_comment ?? '')
  const [err, setErr] = useState<string | null>(null)
  const differs = !!result && result !== ev.ai_result
  // DEC-040: khác KQ AI thì bắt buộc nhận xét ≥ 10 ký tự (server kiểm lại)
  const localErr = differs && comment.trim().length < 10 ? 'Cần nhận xét ít nhất 10 ký tự khi KQ chuyên gia khác KQ AI' : null
  const save = useMutation({
    mutationFn: (body: S['ExpertIn']) => unwrap(api.PUT('/api/v1/evaluations/{evaluation_id}/expert', { params: { path: { evaluation_id: ev.id } }, body })),
    onSuccess: (saved) => {
      setErr(null)
      qc.setQueryData(['evaluations', packageId, bidderId], (old: S['EvaluationList'] | undefined) => old && { items: old.items.map((x) => (x.id === saved.id ? saved : x)) })
    },
    onError: (e) => (e instanceof ApiError && e.code === 'COMMENT_REQUIRED' ? setErr(e.message) : toastError(e)),
  })

  // Lưu tự động: đổi KQ lưu ngay; nhận xét lưu sau 800ms ngừng gõ (DEC-040: khác KQ AI thì bắt buộc nhận xét)
  useEffect(() => {
    if (!canWrite || !result) return
    if (result === ev.expert_result && (comment || null) === (ev.expert_comment || null)) return
    if (localErr) return
    const t = setTimeout(() => save.mutate({ expert_result: result, expert_comment: comment.trim() || null }), 800)
    return () => clearTimeout(t)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [result, comment])

  return (
    <div className="flex-1 space-y-4 overflow-auto p-4 text-sm">
      <div>
        <p className="font-mono text-xs text-slate-500">{ev.criterion.code}</p>
        <h2 className="font-semibold">{ev.criterion.title}</h2>
        {ev.criterion.requirement && <p className="mt-1 text-slate-600">{ev.criterion.requirement}</p>}
      </div>

      <div className="space-y-2 rounded-md border border-slate-200 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">KQ AI:</span> <ResultBadge result={ev.ai_result} />
          {ev.ai_changed && <Badge className="bg-orange-100 text-orange-800">KQ AI đã thay đổi</Badge>}
          {ev.replay_ok === false && <Badge className="bg-red-100 text-red-800">Phát lại tính toán lệch</Badge>}
          {ev.criterion.requires_visual && <Badge className="bg-violet-100 text-violet-800">Cần kiểm bằng mắt</Badge>}
        </div>
        {ev.ai_reason && <p className="whitespace-pre-line">{ev.ai_reason}</p>}
        {ev.uncertain_reasons.length > 0 && (
          <ul className="space-y-0.5 text-amber-800">
            {ev.uncertain_reasons.map((r) => (
              <li key={r} className="flex gap-1">
                <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden /> {r}
              </li>
            ))}
          </ul>
        )}
      </div>

      {Object.keys(ev.extracted_fields).length > 0 && (
        <div>
          <h3 className="mb-1 font-medium">Dữ liệu trích xuất</h3>
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            {Object.entries(ev.extracted_fields).map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="text-slate-500">{k}</dt>
                <dd className="font-medium break-words">{String((v as { value?: unknown })?.value ?? v)}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}

      <div>
        <h3 className="mb-1 font-medium">Trích dẫn ({ev.citations.length})</h3>
        {ev.citations.length === 0 ? (
          <p className="text-slate-400">Không có trích dẫn</p>
        ) : (
          <ul className="space-y-2">
            {ev.citations.map((c, i) => (
              <li key={i}>
                <button
                  className="w-full rounded-md border border-slate-200 p-2 text-left hover:border-blue-400 hover:bg-blue-50"
                  onClick={() => onCite({ documentId: c.document_id, page: c.page_number, quote: c.exact_quote, ocr: c.text_source === 'OCR' })}
                >
                  <span className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                    {c.file_name} · tr. {c.page_number}
                    {c.field_path && <span className="font-mono">{c.field_path}</span>}
                    {c.text_source === 'OCR' && <Badge className="bg-sky-100 text-sky-800">từ OCR</Badge>}
                    {c.quote_verified ? (
                      <span className="flex items-center text-green-700">
                        <Check className="size-3" aria-hidden /> đã xác minh
                      </span>
                    ) : (
                      <span className="flex items-center text-red-700">
                        <X className="size-3" aria-hidden /> chưa xác minh
                      </span>
                    )}
                  </span>
                  <q className="mt-1 block text-slate-800">{c.exact_quote}</q>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {(ev.calculation_steps.length > 0 || ev.tool_calls.length > 0) && (
        <div>
          <h3 className="mb-1 font-medium">Tính toán (phát lại bằng code — INV-1)</h3>
          {ev.calculation_steps.length > 0 && (
            <ol className="mb-2 list-decimal space-y-0.5 pl-5">
              {ev.calculation_steps.map((s, i) => {
                const st = s as { description?: string; result?: string }
                return (
                  <li key={i}>
                    {st.description} → <span className="font-mono">{st.result}</span>
                  </li>
                )
              })}
            </ol>
          )}
          {ev.tool_calls.length > 0 && (
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th className="py-1">Biểu thức</th>
                  <th>Kết quả</th>
                  <th>Phát lại</th>
                </tr>
              </thead>
              <tbody>
                {ev.tool_calls.map((t) => (
                  <tr key={t.seq} className="border-t border-slate-100 align-top">
                    <td className="py-1 font-mono break-all">{t.expression}</td>
                    <td className="font-mono">{t.result}</td>
                    <td className={cn('font-mono', t.replay_match === false && 'text-red-700', t.replay_match && 'text-green-700')}>
                      {t.replay_result ?? '—'} {t.replay_match === false ? '✗' : t.replay_match ? '✓' : ''}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      )}

      {ev.legal_refs.length > 0 && (
        <div>
          <h3 className="mb-1 font-medium">Căn cứ pháp lý</h3>
          <ul className="list-disc pl-5">
            {ev.legal_refs.map((r, i) => (
              <li key={i}>{String(r)}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2 rounded-md border border-slate-300 bg-slate-50 p-3">
        <h3 className="font-medium">Kết quả chuyên gia</h3>
        <div className="flex gap-2" role="radiogroup" aria-label="Kết quả chuyên gia">
          {(['DAT', 'KHONG_DAT'] as const).map((r) => (
            <label key={r} className={cn('flex cursor-pointer items-center gap-1.5 rounded-md border px-3 py-1.5', result === r ? RESULT[r].cls : 'border-slate-300 bg-white', !canWrite && 'cursor-not-allowed opacity-60')}>
              <input type="radio" name="expert" value={r} checked={result === r} disabled={!canWrite} onChange={() => setResult(r)} />
              {RESULT[r].label}
            </label>
          ))}
        </div>
        <label htmlFor="expert-comment" className="block text-sm text-slate-700">
          Nhận xét {differs && <span className="text-red-600">(bắt buộc vì khác KQ AI)</span>}
        </label>
        <Textarea id="expert-comment" value={comment} disabled={!canWrite} onChange={(e) => setComment(e.target.value)} aria-invalid={!!(localErr ?? err)} aria-describedby={localErr ?? err ? 'expert-err' : undefined} />
        <p className="h-4 text-xs" aria-live="polite">
          {(localErr ?? err) ? (
            <span id="expert-err" className="text-red-600">
              {localErr ?? err}
            </span>
          ) : save.isPending ? (
            <span className="text-slate-500">Đang lưu…</span>
          ) : save.isSuccess ? (
            <span className="text-green-700">Đã lưu</span>
          ) : null}
        </p>
      </div>
    </div>
  )
}

function OcrPanel({ documentId, page, quote }: { documentId: string; page: number; quote: string }) {
  const q = useQuery({
    queryKey: ['page', documentId, page],
    queryFn: () => unwrap(api.GET('/api/v1/documents/{document_id}/pages/{page_number}', { params: { path: { document_id: documentId, page_number: page } } })),
  })
  const parts = q.data ? splitByQuote(q.data.text, quote) : null
  return (
    <aside className="h-48 shrink-0 overflow-auto border-t border-slate-300 bg-white p-3 text-sm" aria-label="Text OCR của trang">
      <p className="mb-1 text-xs font-semibold text-sky-800 uppercase">Text OCR — trang {page}</p>
      {q.isPending ? (
        <Skeleton className="h-24" />
      ) : q.isError ? (
        <p className="text-slate-500">Chưa có text OCR cho trang này.</p>
      ) : (
        <p className="whitespace-pre-wrap">
          {parts ? (
            <>
              {parts[0]}
              <mark className="bg-yellow-200">{parts[1]}</mark>
              {parts[2]}
            </>
          ) : (
            q.data.text
          )}
        </p>
      )}
    </aside>
  )
}
