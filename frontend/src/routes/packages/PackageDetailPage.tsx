import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ClipboardCheck, FileSpreadsheet, Pencil, Play, Plus, RotateCcw, Send, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import { StatusBadge } from '@/components/badges'
import { FileUpload } from '@/components/FileUpload'
import { Badge, Button, Card, Dialog, EmptyState, PageHeader, Skeleton, td, th } from '@/components/ui'
import { api, ApiError, unwrap, type S } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { formatBytes, formatDate, formatDateTime, formatVnd } from '@/lib/format'
import { DOC_STATUS, FORM_LABEL, STEP_STATUS, STEP_TYPE } from '@/lib/labels'
import { useCriteriaSet, useDocuments, usePackage } from '@/lib/queries'
import { BidderDialog } from './BidderDialog'

/** SCR-04: chi tiết gói — nhà thầu, tài liệu, tiến độ pipeline (polling 5s), chuyển trạng thái. */
export function PackageDetailPage() {
  const { id = '' } = useParams()
  const me = useUser()
  const qc = useQueryClient()
  const pkg = usePackage(id)
  const processing = pkg.data?.status === 'PROCESSING' || (pkg.data?.progress.pending ?? 0) + (pkg.data?.progress.running ?? 0) > 0
  const live = usePackage(id, processing) // cùng queryKey: bật polling khi còn bước chạy
  const docs = useDocuments(id, processing)
  const [bidderDlg, setBidderDlg] = useState<S['BidderOut'] | 'new' | null>(null)
  const [reeval, setReeval] = useState<S['BidderOut'] | null>(null)

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['package', id] })
    qc.invalidateQueries({ queryKey: ['documents', id] })
    qc.invalidateQueries({ queryKey: ['steps', id] })
  }

  const move = useMutation({
    mutationFn: (action: 'start' | 'submit') =>
      unwrap(api.POST(`/api/v1/packages/{package_id}/${action}`, { params: { path: { package_id: id } } })),
    onSuccess: (_, action) => {
      toast.success(action === 'start' ? 'Đã bắt đầu xử lý AI' : 'Đã gửi lãnh đạo duyệt')
      refresh()
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === 'REVIEW_INCOMPLETE') toast.error(e.message, { description: 'Hoàn tất KQ chuyên gia cho mọi tiêu chí trước khi gửi.' })
      else toastError(e)
    },
  })
  const delBidder = useMutation({
    mutationFn: (b: S['BidderOut']) => unwrap(api.DELETE('/api/v1/packages/{package_id}/bidders/{bidder_id}', { params: { path: { package_id: id, bidder_id: b.id } } })),
    onSuccess: () => {
      toast.success('Đã xoá nhà thầu')
      refresh()
    },
    onError: toastError,
  })
  const delDoc = useMutation({
    mutationFn: (docId: string) => unwrap(api.DELETE('/api/v1/documents/{document_id}', { params: { path: { document_id: docId } } })),
    onSuccess: () => {
      toast.success('Đã xoá tài liệu')
      refresh()
    },
    onError: toastError,
  })

  if (pkg.isPending)
    return (
      <div className="space-y-4">
        <Skeleton className="h-10 w-96" />
        <Skeleton className="h-40" />
        <Skeleton className="h-64" />
      </div>
    )
  if (pkg.isError) return <EmptyState title="Không tìm thấy gói thầu" hint="Gói không tồn tại hoặc bạn chưa được phân công." action={<Link className="text-blue-700 underline" to="/packages">Về danh sách</Link>} />

  const p = live.data ?? pkg.data
  const canWrite = me.role !== 'LANH_DAO'
  const draft = p.status === 'DRAFT'
  const review = p.status === 'EXPERT_REVIEW'
  const reviewable = p.status !== 'DRAFT' && p.status !== 'PROCESSING'
  const allDocs = docs.data?.items ?? []
  const hsmt = allDocs.filter((d) => d.kind === 'HSMT')
  const del = (d: S['DocumentOut']) => confirm(`Xoá tài liệu "${d.original_name}"?`) && delDoc.mutate(d.id)

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            {p.code} <StatusBadge status={p.status} />
          </span>
        }
        actions={
          <>
            {canWrite && draft && (
              <Link to={`/packages/${id}/edit`}>
                <Button variant="secondary">
                  <Pencil className="size-4" aria-hidden /> Sửa
                </Button>
              </Link>
            )}
            {p.criteria_set_id && (
              <Link to={`/criteria-sets/${p.criteria_set_id}`}>
                <Button variant="secondary">
                  <ClipboardCheck className="size-4" aria-hidden /> Bộ tiêu chí
                </Button>
              </Link>
            )}
            {reviewable && (
              <Link to={`/packages/${id}/summary`}>
                <Button variant="secondary">
                  <FileSpreadsheet className="size-4" aria-hidden /> Tổng hợp & xuất
                </Button>
              </Link>
            )}
            {canWrite && draft && (
              <Button
                onClick={() => move.mutate('start')}
                loading={move.isPending}
                disabled={hsmt.length === 0 || p.bidders.length === 0}
                title={hsmt.length === 0 ? 'Cần tải lên E-HSMT trước' : p.bidders.length === 0 ? 'Cần ít nhất một nhà thầu' : undefined}
              >
                <Play className="size-4" aria-hidden /> Bắt đầu xử lý AI
              </Button>
            )}
            {me.role === 'CHUYEN_VIEN' && review && (
              <Button onClick={() => confirm('Gửi gói cho lãnh đạo duyệt?') && move.mutate('submit')} loading={move.isPending}>
                <Send className="size-4" aria-hidden /> Gửi lãnh đạo
              </Button>
            )}
          </>
        }
      >
        <p className="text-slate-700">{p.name}</p>
        <p className="text-sm text-slate-500">Đóng thầu: {formatDate(p.closing_date)}</p>
      </PageHeader>

      {p.return_reason && review && (
        <p className="mb-4 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900" role="status">
          <strong>Lãnh đạo trả về:</strong> {p.return_reason}
        </p>
      )}

      <div className="grid gap-4 xl:grid-cols-3">
        <div className="space-y-4 xl:col-span-2">
          <Card>
            <div className="mb-3 flex items-center justify-between">
              <h2 className="font-semibold">Nhà thầu ({p.bidders.length})</h2>
              {canWrite && draft && (
                <Button size="sm" onClick={() => setBidderDlg('new')}>
                  <Plus className="size-4" aria-hidden /> Thêm nhà thầu
                </Button>
              )}
            </div>
            {p.bidders.length === 0 ? (
              <EmptyState title="Chưa có nhà thầu" hint="Thêm nhà thầu rồi tải lên E-HSDT của từng nhà thầu." action={canWrite && draft && <Button onClick={() => setBidderDlg('new')}>Thêm nhà thầu</Button>} />
            ) : (
              <div className="divide-y divide-slate-100">
                {p.bidders.map((b) => {
                  const bdocs = allDocs.filter((d) => d.bidder_id === b.id)
                  return (
                    <div key={b.id} className="py-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div>
                          <Link to={`/packages/${id}/bidders/${b.id}`} className="font-medium text-blue-700 hover:underline">
                            {b.name}
                          </Link>
                          <p className="text-sm text-slate-500">
                            MST: {b.tax_code || '—'} · Giá dự thầu: <span className="tabular-nums">{formatVnd(b.bid_price_vnd)}</span>
                          </p>
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {reviewable && (
                            <Link to={`/packages/${id}/bidders/${b.id}/review`}>
                              <Button size="sm">Duyệt tiêu chí</Button>
                            </Link>
                          )}
                          {canWrite && draft && (
                            <>
                              <FileUpload url={`/api/v1/packages/${id}/documents`} fields={{ kind: 'EHSDT', bidder_id: b.id }} label="Tải E-HSDT" onDone={refresh} />
                              <Button size="sm" variant="ghost" aria-label={`Sửa nhà thầu ${b.name}`} onClick={() => setBidderDlg(b)}>
                                <Pencil className="size-4" aria-hidden />
                              </Button>
                              <Button size="sm" variant="ghost" aria-label={`Xoá nhà thầu ${b.name}`} onClick={() => confirm(`Xoá nhà thầu "${b.name}" và tài liệu của họ?`) && delBidder.mutate(b)}>
                                <Trash2 className="size-4 text-red-600" aria-hidden />
                              </Button>
                            </>
                          )}
                          {me.role === 'CHUYEN_VIEN' && review && (
                            <>
                              <FileUpload url={`/api/v1/packages/${id}/documents`} fields={{ kind: 'EHSDT_CLARIFICATION', bidder_id: b.id }} label="Tải tài liệu làm rõ" onDone={refresh} />
                              <Button size="sm" variant="secondary" onClick={() => setReeval(b)}>
                                <RotateCcw className="size-4" aria-hidden /> Đánh giá lại
                              </Button>
                            </>
                          )}
                        </div>
                      </div>
                      <DocList docs={bdocs} onDelete={canWrite && draft ? del : undefined} />
                    </div>
                  )
                })}
              </div>
            )}
          </Card>
          <StepsCard packageId={id} poll={processing} canWrite={canWrite} progress={p.progress} />
        </div>

        <div className="space-y-4">
          <Card>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="font-semibold">E-HSMT</h2>
              {canWrite && draft && <FileUpload url={`/api/v1/packages/${id}/documents`} fields={{ kind: 'HSMT' }} label="Tải E-HSMT" onDone={refresh} />}
            </div>
            {docs.isPending ? <Skeleton className="h-10" /> : hsmt.length === 0 ? <p className="text-sm text-amber-700">Chưa có E-HSMT — bắt buộc trước khi xử lý AI.</p> : <DocList docs={hsmt} onDelete={canWrite && draft ? del : undefined} />}
          </Card>
          {me.role === 'ADMIN' && <AssignmentsCard packageId={id} assigned={p.assigned_user_ids} />}
        </div>
      </div>

      {bidderDlg && (
        <BidderDialog
          packageId={id}
          bidder={bidderDlg === 'new' ? null : bidderDlg}
          onClose={() => setBidderDlg(null)}
          onSaved={() => {
            setBidderDlg(null)
            refresh()
          }}
        />
      )}
      {reeval && <ReevaluateDialog packageId={id} setId={p.criteria_set_id} bidder={reeval} onClose={() => setReeval(null)} onDone={refresh} />}
    </>
  )
}

function DocList({ docs, onDelete }: { docs: S['DocumentOut'][]; onDelete?: (d: S['DocumentOut']) => void }) {
  if (docs.length === 0) return <p className="mt-1 text-sm text-slate-400">Chưa có tài liệu</p>
  return (
    <ul className="mt-2 space-y-1">
      {docs.map((d) => (
        <li key={d.id} className="flex flex-wrap items-center gap-2 text-sm">
          <a href={`/api/v1/documents/${d.id}/pdf`} target="_blank" rel="noreferrer" className="text-blue-700 hover:underline">
            {d.original_name}
          </a>
          <span className="text-slate-400">
            {formatBytes(d.size_bytes)}
            {d.page_count ? ` · ${d.page_count} trang` : ''}
            {d.clarification_round ? ` · làm rõ đợt ${d.clarification_round}` : ''}
          </span>
          <Badge className={DOC_STATUS[d.status].cls}>{DOC_STATUS[d.status].label}</Badge>
          {onDelete && (
            <button className="text-slate-400 hover:text-red-600" aria-label={`Xoá ${d.original_name}`} onClick={() => onDelete(d)}>
              <Trash2 className="size-3.5" aria-hidden />
            </button>
          )}
        </li>
      ))}
    </ul>
  )
}

function StepsCard({ packageId, poll, canWrite, progress }: { packageId: string; poll: boolean; canWrite: boolean; progress: S['StepProgress'] }) {
  const qc = useQueryClient()
  const [all, setAll] = useState(false)
  const steps = useQuery({
    queryKey: ['steps', packageId],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/steps', { params: { path: { package_id: packageId } } })),
    refetchInterval: poll ? 5000 : false,
  })
  const retry = useMutation({
    mutationFn: (stepId: string) => unwrap(api.POST('/api/v1/packages/{package_id}/steps/{step_id}/retry', { params: { path: { package_id: packageId, step_id: stepId } } })),
    onSuccess: () => {
      toast.success('Đã xếp lại bước vào hàng đợi')
      qc.invalidateQueries({ queryKey: ['steps', packageId] })
      qc.invalidateQueries({ queryKey: ['package', packageId] })
    },
    onError: toastError,
  })
  const total = progress.total ?? 0
  const done = progress.done ?? 0
  const pct = total ? Math.round((done / total) * 100) : 0
  const items = steps.data?.items ?? []
  const shown = all ? items : items.filter((s) => s.status === 'LOI' || s.status === 'RUNNING')

  return (
    <Card>
      <div className="mb-2 flex items-center justify-between">
        <h2 className="font-semibold">Tiến độ xử lý</h2>
        {items.length > 0 && (
          <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>
            {all ? 'Chỉ bước lỗi/đang chạy' : `Hiện tất cả (${items.length})`}
          </Button>
        )}
      </div>
      {total === 0 ? (
        <p className="text-sm text-slate-500">Chưa chạy pipeline.</p>
      ) : (
        <>
          <div className="mb-1 h-2 overflow-hidden rounded-full bg-slate-200" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Tiến độ xử lý">
            <div className="h-full bg-blue-600 transition-all" style={{ width: `${pct}%` }} />
          </div>
          <p className="mb-3 text-sm text-slate-600">
            {done}/{total} bước xong · {progress.running ?? 0} đang chạy · {progress.pending ?? 0} chờ · <span className={progress.loi ? 'font-medium text-red-700' : ''}>{progress.loi ?? 0} lỗi</span>
            {poll && <span className="ml-2 text-xs text-slate-400">(tự cập nhật mỗi 5 giây)</span>}
          </p>
        </>
      )}
      {steps.isPending ? (
        <Skeleton className="h-20" />
      ) : shown.length > 0 ? (
        <div className="max-h-96 overflow-auto">
          <table className="w-full">
            <thead className="sticky top-0 bg-white">
              <tr>
                <th className={th}>Bước</th>
                <th className={th}>Khoá</th>
                <th className={th}>Trạng thái</th>
                <th className={th}>Lần thử</th>
                <th className={th}>Kết thúc</th>
                <th className={th}></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {shown.map((s) => (
                <tr key={s.id}>
                  <td className={td}>{STEP_TYPE[s.step_type]}</td>
                  <td className={`${td} max-w-48 truncate font-mono text-xs`} title={s.step_key}>
                    {s.step_key}
                  </td>
                  <td className={td}>
                    <Badge className={STEP_STATUS[s.status].cls}>{STEP_STATUS[s.status].label}</Badge>
                    {s.last_error && <p className="mt-1 max-w-64 text-xs text-red-700">{s.last_error}</p>}
                  </td>
                  <td className={td}>{s.attempts}</td>
                  <td className={td}>{formatDateTime(s.finished_at)}</td>
                  <td className={td}>
                    {canWrite && s.status === 'LOI' && (
                      <Button size="sm" variant="secondary" loading={retry.isPending && retry.variables === s.id} onClick={() => retry.mutate(s.id)}>
                        Chạy lại
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </Card>
  )
}

function AssignmentsCard({ packageId, assigned }: { packageId: string; assigned: string[] }) {
  const qc = useQueryClient()
  const users = useQuery({ queryKey: ['users'], queryFn: () => unwrap(api.GET('/api/v1/users')) })
  const save = useMutation({
    mutationFn: (user_ids: string[]) => unwrap(api.PUT('/api/v1/packages/{package_id}/assignments', { params: { path: { package_id: packageId } }, body: { user_ids } })),
    onSuccess: () => {
      toast.success('Đã cập nhật phân công')
      qc.invalidateQueries({ queryKey: ['package', packageId] })
    },
    onError: toastError,
  })
  const cvs = (users.data?.items ?? []).filter((u) => u.role === 'CHUYEN_VIEN' && u.is_active)
  const toggle = (uid: string) => save.mutate(assigned.includes(uid) ? assigned.filter((x) => x !== uid) : [...assigned, uid])

  return (
    <Card>
      <h2 className="mb-2 font-semibold">Phân công chuyên viên</h2>
      {users.isPending ? (
        <Skeleton className="h-16" />
      ) : cvs.length === 0 ? (
        <p className="text-sm text-slate-500">
          Chưa có chuyên viên. <Link className="text-blue-700 underline" to="/admin/users">Tạo người dùng</Link>
        </p>
      ) : (
        <ul className="space-y-1">
          {cvs.map((u) => (
            <li key={u.id}>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={assigned.includes(u.id)} disabled={save.isPending} onChange={() => toggle(u.id)} />
                {u.full_name} <span className="text-slate-400">({u.email})</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}

function ReevaluateDialog({ packageId, setId, bidder, onClose, onDone }: { packageId: string; setId: string | null; bidder: S['BidderOut']; onClose: () => void; onDone: () => void }) {
  const cs = useCriteriaSet(setId)
  const [picked, setPicked] = useState<string[]>([])
  const run = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/packages/{package_id}/bidders/{bidder_id}/reevaluate', { params: { path: { package_id: packageId, bidder_id: bidder.id } }, body: { criterion_ids: picked } })),
    onSuccess: (r) => {
      toast.success(`Đã xếp ${r.criterion_ids.length} tiêu chí để đánh giá lại`)
      onDone()
      onClose()
    },
    onError: toastError,
  })
  const items = (cs.data?.items ?? []).filter((c) => c.kind !== 'GROUP')
  return (
    <Dialog
      open
      wide
      onClose={onClose}
      title={`Đánh giá lại — ${bidder.name}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button disabled={picked.length === 0} loading={run.isPending} onClick={() => run.mutate()}>
            Đánh giá lại {picked.length || ''} tiêu chí
          </Button>
        </>
      }
    >
      <p className="mb-3 text-sm text-slate-600">Chọn tiêu chí cần đánh giá lại sau khi đã tải tài liệu làm rõ (BR-19). KQ chuyên gia cũ được giữ, tiêu chí có KQ AI thay đổi sẽ được đánh dấu.</p>
      {cs.isPending ? (
        <Skeleton className="h-40" />
      ) : (
        <div className="max-h-96 space-y-1 overflow-auto">
          {items.map((c) => (
            <label key={c.id} className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={picked.includes(c.id)} onChange={(e) => setPicked(e.target.checked ? [...picked, c.id] : picked.filter((x) => x !== c.id))} />
              <span>
                <span className="text-slate-400">{FORM_LABEL[c.form]}</span> <span className="font-mono">{c.code}</span> {c.title}
              </span>
            </label>
          ))}
        </div>
      )}
    </Dialog>
  )
}
