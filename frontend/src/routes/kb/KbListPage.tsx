import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Badge, Button, Dialog, EmptyState, Field, Input, PageHeader, Select, TableSkeleton, td, th } from '@/components/ui'
import { api, unwrap, upload, ApiError } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { formatDate } from '@/lib/format'
import { DOC_STATUS, KB_TYPE } from '@/lib/labels'
import { checkFile } from '@/lib/upload'

/** SCR-07: kho văn bản pháp lý; ADMIN tải lên / thay bản mới (cùng doc_key → phiên bản mới, bản cũ SUPERSEDED). */
export function KbListPage() {
  const me = useUser()
  const [old, setOld] = useState(false)
  const [up, setUp] = useState<{ doc_key?: string; title?: string; kb_type?: string } | null>(null)
  const q = useQuery({
    queryKey: ['kb', old],
    queryFn: () => unwrap(api.GET('/api/v1/kb/documents', { params: { query: { include_superseded: old } } })),
    refetchInterval: (x) => (x.state.data?.items.some((d) => d.processing_status !== 'READY' && d.processing_status !== 'FAILED') ? 5000 : false),
  })
  const admin = me.role === 'ADMIN'
  return (
    <>
      <PageHeader
        title="Kho tri thức"
        actions={
          admin && (
            <Button onClick={() => setUp({})}>
              <Plus className="size-4" aria-hidden /> Tải văn bản
            </Button>
          )
        }
      >
        <label className="flex items-center gap-2 text-sm text-slate-600">
          <input type="checkbox" checked={old} onChange={(e) => setOld(e.target.checked)} /> Hiện cả phiên bản cũ
        </label>
      </PageHeader>
      {q.isPending ? (
        <TableSkeleton cols={6} />
      ) : q.isError ? (
        <EmptyState title="Không tải được kho tri thức" action={<Button variant="secondary" onClick={() => q.refetch()}>Thử lại</Button>} />
      ) : q.data.items.length === 0 ? (
        <EmptyState title="Kho tri thức trống" hint={admin ? 'Tải lên Luật, Nghị định, Thông tư để AI dẫn căn cứ pháp lý.' : 'Quản trị viên chưa tải văn bản nào.'} />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full">
            <thead className="border-b border-slate-200 bg-slate-50">
              <tr>
                <th className={th}>Văn bản</th>
                <th className={th}>Loại</th>
                <th className={th}>Phiên bản</th>
                <th className={th}>Hiệu lực</th>
                <th className={th}>Trạng thái</th>
                <th className={th}>Xử lý</th>
                {admin && <th className={th}><span className="sr-only">Thao tác</span></th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((d) => (
                <tr key={d.id} className={d.status === 'SUPERSEDED' ? 'text-slate-400' : ''}>
                  <td className={td}>
                    <Link to={`/kb/${d.id}`} className="font-medium text-blue-700 hover:underline">
                      {d.title}
                    </Link>
                    <p className="font-mono text-xs text-slate-500">{d.doc_key}</p>
                  </td>
                  <td className={td}>{KB_TYPE[d.kb_type]}</td>
                  <td className={td}>v{d.version}</td>
                  <td className={td}>{d.effective_date ? formatDate(d.effective_date) : '—'}</td>
                  <td className={td}>{d.status === 'ACTIVE' ? <Badge className="bg-green-100 text-green-800">Đang dùng</Badge> : <Badge className="bg-slate-100 text-slate-500">Đã thay thế</Badge>}</td>
                  <td className={td}>{DOC_STATUS[d.processing_status]?.label ?? d.processing_status}</td>
                  {admin && (
                    <td className={td}>
                      {d.status === 'ACTIVE' && (
                        <Button size="sm" variant="ghost" onClick={() => setUp({ doc_key: d.doc_key, title: d.title, kb_type: d.kb_type })}>
                          Thay bản mới
                        </Button>
                      )}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {up && <KbUploadDialog init={up} onClose={() => setUp(null)} />}
    </>
  )
}

function KbUploadDialog({ init, onClose }: { init: { doc_key?: string; title?: string; kb_type?: string }; onClose: () => void }) {
  const qc = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [f, setF] = useState({ doc_key: init.doc_key ?? '', title: init.title ?? '', kb_type: init.kb_type ?? 'LAW', effective_date: '' })
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const replacing = !!init.doc_key

  async function submit() {
    const e: Record<string, string> = {}
    if (!f.doc_key.trim()) e.doc_key = 'Bắt buộc'
    if (!f.title.trim()) e.title = 'Bắt buộc'
    const fe = file ? checkFile(file) : 'Chọn tệp'
    if (fe) e.file = fe
    setErrs(e)
    if (Object.keys(e).length) return
    const fd = new FormData()
    fd.append('doc_key', f.doc_key.trim())
    fd.append('title', f.title.trim())
    fd.append('kb_type', f.kb_type)
    if (f.effective_date) fd.append('effective_date', f.effective_date)
    fd.append('file', file!)
    setBusy(true)
    try {
      await upload('/api/v1/kb/documents', fd)
      toast.success('Đã tải lên — đang xử lý và tạo embedding')
      qc.invalidateQueries({ queryKey: ['kb'] })
      onClose()
    } catch (x) {
      if (x instanceof ApiError && x.details) setErrs(Object.fromEntries(Object.entries(x.details).map(([k, v]) => [k, Array.isArray(v) ? String(v[0]) : String(v)])))
      toastError(x)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Dialog
      open
      onClose={onClose}
      title={replacing ? 'Thay bằng phiên bản mới' : 'Tải văn bản vào kho'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button loading={busy} onClick={submit}>
            Tải lên
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <Field label="Mã văn bản (doc_key)" htmlFor="doc_key" error={errs.doc_key} hint="Cùng mã với văn bản đang có → tạo phiên bản mới, bản cũ chuyển 'Đã thay thế'">
          <Input id="doc_key" value={f.doc_key} disabled={replacing} placeholder="vd 22/2024/TT-BKHĐT" onChange={(e) => setF({ ...f, doc_key: e.target.value })} />
        </Field>
        <Field label="Tên văn bản" htmlFor="kb_title" error={errs.title}>
          <Input id="kb_title" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Loại" htmlFor="kb_type" error={errs.kb_type}>
            <Select id="kb_type" value={f.kb_type} onChange={(e) => setF({ ...f, kb_type: e.target.value })}>
              {Object.entries(KB_TYPE).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Ngày hiệu lực" htmlFor="eff" error={errs.effective_date}>
            <Input id="eff" type="date" value={f.effective_date} onChange={(e) => setF({ ...f, effective_date: e.target.value })} />
          </Field>
        </div>
        <Field label="Tệp (.pdf, .docx, ≤ 200 MB)" htmlFor="kb_file" error={errs.file}>
          <input id="kb_file" type="file" accept=".pdf,.docx" className="block text-sm" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </Field>
      </div>
    </Dialog>
  )
}
