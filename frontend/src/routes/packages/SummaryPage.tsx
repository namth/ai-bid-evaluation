import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, Download, FileSpreadsheet, Undo2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import { StatusBadge } from '@/components/badges'
import { Badge, Button, Dialog, EmptyState, Field, PageHeader, TableSkeleton, Textarea, td, th } from '@/components/ui'
import { api, unwrap } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { formatVnd } from '@/lib/format'
import { FORM_LABEL } from '@/lib/labels'
import { usePackage } from '@/lib/queries'

const CONCLUSION_CLS: Record<string, string> = {
  'ĐẠT': 'bg-green-100 text-green-800',
  'KHÔNG ĐẠT': 'bg-red-100 text-red-800',
}

/** SCR-06: bảng so sánh nhà thầu, Lãnh đạo duyệt/trả về, xuất Excel (zip). */
export function SummaryPage() {
  const { id = '' } = useParams()
  const me = useUser()
  const qc = useQueryClient()
  const pkg = usePackage(id)
  const sum = useQuery({
    queryKey: ['summary', id],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}/summary', { params: { path: { package_id: id } } })),
  })
  const [returning, setReturning] = useState(false)
  const [exportId, setExportId] = useState<string | null>(null)

  const approve = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/packages/{package_id}/approve', { params: { path: { package_id: id } } })),
    onSuccess: () => {
      toast.success('Đã duyệt — gói chuyển sang Hoàn thành')
      qc.invalidateQueries({ queryKey: ['package', id] })
      qc.invalidateQueries({ queryKey: ['summary', id] })
    },
    onError: toastError,
  })
  const startExport = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/packages/{package_id}/exports', { params: { path: { package_id: id } } })),
    onSuccess: (e) => setExportId(e.id),
    onError: toastError,
  })
  const exp = useQuery({
    queryKey: ['export', exportId],
    queryFn: () => unwrap(api.GET('/api/v1/exports/{export_id}', { params: { path: { export_id: exportId! } } })),
    enabled: !!exportId,
    refetchInterval: (q) => (q.state.data?.status === 'PROCESSING' || !q.state.data ? 2000 : false),
  })

  if (pkg.isError) return <EmptyState title="Không tìm thấy gói thầu" />
  const p = pkg.data
  const leaderTurn = me.role === 'LANH_DAO' && p?.status === 'LEADER_REVIEW'

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            Tổng hợp {p?.code} {p && <StatusBadge status={p.status} />}
          </span>
        }
        actions={
          <>
            <Link to={`/packages/${id}`}>
              <Button variant="secondary">Về chi tiết gói</Button>
            </Link>
            <Button variant="secondary" loading={startExport.isPending || exp.data?.status === 'PROCESSING'} onClick={() => startExport.mutate()}>
              <FileSpreadsheet className="size-4" aria-hidden /> Xuất Excel
            </Button>
            {leaderTurn && (
              <>
                <Button variant="danger" onClick={() => setReturning(true)}>
                  <Undo2 className="size-4" aria-hidden /> Trả về
                </Button>
                <Button variant="success" loading={approve.isPending} onClick={() => confirm('Duyệt kết quả đánh giá? Gói sẽ khoá, không sửa được nữa.') && approve.mutate()}>
                  <CheckCircle2 className="size-4" aria-hidden /> Duyệt
                </Button>
              </>
            )}
          </>
        }
      >
        {p && <p className="text-slate-700">{p.name}</p>}
      </PageHeader>

      {exp.data && (
        <p className="mb-4 rounded-md border border-slate-200 bg-white px-3 py-2 text-sm" role="status">
          {exp.data.status === 'PROCESSING' && 'Đang tạo file Excel…'}
          {exp.data.status === 'FAILED' && <span className="text-red-700">Xuất lỗi: {exp.data.error ?? 'không rõ nguyên nhân'}</span>}
          {exp.data.status === 'READY' && (
            <a className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline" href={`/api/v1/exports/${exp.data.id}/download`}>
              <Download className="size-4" aria-hidden /> Tải file zip{exp.data.is_draft ? ' (bản nháp — chưa được lãnh đạo duyệt)' : ''}
            </a>
          )}
        </p>
      )}

      {sum.isPending ? (
        <TableSkeleton cols={7} />
      ) : sum.isError ? (
        <EmptyState title="Không tải được bảng tổng hợp" action={<Button variant="secondary" onClick={() => sum.refetch()}>Thử lại</Button>} />
      ) : sum.data.items.length === 0 ? (
        <EmptyState title="Chưa có nhà thầu để tổng hợp" />
      ) : (
        <>
          {sum.data.is_draft && <Badge className="mb-2 bg-amber-100 text-amber-900">Bản nháp — kết luận có thể còn thay đổi</Badge>}
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th className={th}>STT</th>
                  <th className={th}>Nhà thầu</th>
                  <th className={`${th} text-right`}>Giá dự thầu</th>
                  {sum.data.forms.map((f) => (
                    <th key={f} className={th}>
                      KẾT LUẬN {FORM_LABEL[f as keyof typeof FORM_LABEL] ?? f}
                    </th>
                  ))}
                  <th className={th}>Không đạt</th>
                  <th className={th}>Cần làm rõ</th>
                  <th className={th}>Xếp hạng giá</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sum.data.items.map((b) => (
                  <tr key={b.index} className={b.responsive ? '' : 'bg-red-50/40'}>
                    <td className={td}>{b.index}</td>
                    <td className={td}>
                      <p className="font-medium">{b.name}</p>
                      {b.tax_code && <p className="text-xs text-slate-500">MST {b.tax_code}</p>}
                    </td>
                    <td className={`${td} text-right tabular-nums`}>{formatVnd(b.bid_price_vnd)}</td>
                    {sum.data.forms.map((f) => {
                      const c = b.conclusions[f]
                      return (
                        <td key={f} className={td}>
                          {c ? <Badge className={CONCLUSION_CLS[c] ?? 'bg-slate-100 text-slate-600'}>{c}</Badge> : <span className="text-slate-400">—</span>}
                        </td>
                      )
                    })}
                    <td className={`${td} ${b.fail_count ? 'font-medium text-red-700' : ''}`}>{b.fail_count}</td>
                    <td className={`${td} ${b.unclear_count ? 'font-medium text-amber-700' : ''}`}>{b.unclear_count}</td>
                    <td className={td}>{b.price_rank ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-sm text-slate-600">
            Giá thấp nhất: <span className="tabular-nums">{formatVnd(sum.data.min_price_vnd)}</span> · Giá trung bình: <span className="tabular-nums">{formatVnd(sum.data.avg_price_vnd)}</span>
          </p>
        </>
      )}
      {returning && <ReturnDialog packageId={id} onClose={() => setReturning(false)} />}
    </>
  )
}

function ReturnDialog({ packageId, onClose }: { packageId: string; onClose: () => void }) {
  const qc = useQueryClient()
  const [reason, setReason] = useState('')
  const [touched, setTouched] = useState(false)
  const invalid = reason.trim().length < 10
  const ret = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/packages/{package_id}/return', { params: { path: { package_id: packageId } }, body: { reason: reason.trim() } })),
    onSuccess: () => {
      toast.success('Đã trả về chuyên viên')
      qc.invalidateQueries({ queryKey: ['package', packageId] })
      onClose()
    },
    onError: toastError,
  })
  return (
    <Dialog
      open
      onClose={onClose}
      title="Trả về chuyên viên"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button variant="danger" loading={ret.isPending} onClick={() => (setTouched(true), !invalid && ret.mutate())}>
            Trả về
          </Button>
        </>
      }
    >
      <Field label="Lý do trả về" htmlFor="reason" error={touched && invalid ? 'Lý do bắt buộc, ít nhất 10 ký tự' : undefined}>
        <Textarea id="reason" autoFocus value={reason} aria-invalid={touched && invalid} onChange={(e) => setReason(e.target.value)} />
      </Field>
    </Dialog>
  )
}
