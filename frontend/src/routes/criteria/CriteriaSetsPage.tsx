import { useMutation, useQuery } from '@tanstack/react-query'
import { Copy, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Button, Dialog, EmptyState, Field, Input, PageHeader, TableSkeleton, td, th } from '@/components/ui'
import { api, unwrap } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'

/** SCR-09: bộ tiêu chí mẫu; ADMIN tạo mới hoặc nhân bản; CV chỉ xem. */
export function CriteriaSetsPage() {
  const me = useUser()
  const nav = useNavigate()
  const [dlg, setDlg] = useState<{ source?: { id: string; name: string } } | null>(null)
  const q = useQuery({ queryKey: ['criteria-sets'], queryFn: () => unwrap(api.GET('/api/v1/criteria-sets')) })
  const admin = me.role === 'ADMIN'
  if (me.role === 'LANH_DAO') return <EmptyState title="Lãnh đạo xem bộ tiêu chí trong từng gói thầu" />
  return (
    <>
      <PageHeader
        title="Bộ tiêu chí mẫu"
        actions={
          admin && (
            <Button onClick={() => setDlg({})}>
              <Plus className="size-4" aria-hidden /> Tạo bộ mẫu
            </Button>
          )
        }
      />
      {q.isPending ? (
        <TableSkeleton cols={4} />
      ) : q.isError ? (
        <EmptyState title="Không tải được bộ tiêu chí" action={<Button variant="secondary" onClick={() => q.refetch()}>Thử lại</Button>} />
      ) : q.data.items.length === 0 ? (
        <EmptyState title="Chưa có bộ tiêu chí mẫu" hint="Tạo bộ mẫu để chuyên viên chọn khi lập gói thầu." />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full">
            <thead className="border-b border-slate-200 bg-slate-50">
              <tr>
                <th className={th}>Tên bộ</th>
                <th className={th}>Số tiêu chí</th>
                <th className={th}>Ngày tạo</th>
                {admin && <th className={th}><span className="sr-only">Thao tác</span></th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((s) => (
                <tr key={s.id}>
                  <td className={td}>
                    <Link to={`/criteria-sets/${s.id}`} className="font-medium text-blue-700 hover:underline">
                      {s.name}
                    </Link>
                  </td>
                  <td className={td}>{s.item_count}</td>
                  <td className={td}>{formatDateTime(s.created_at)}</td>
                  {admin && (
                    <td className={td}>
                      <Button size="sm" variant="ghost" onClick={() => setDlg({ source: { id: s.id, name: s.name } })}>
                        <Copy className="size-4" aria-hidden /> Nhân bản
                      </Button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {dlg && <CreateDialog source={dlg.source} onClose={() => setDlg(null)} onCreated={(id) => nav(`/criteria-sets/${id}`)} />}
    </>
  )
}

function CreateDialog({ source, onClose, onCreated }: { source?: { id: string; name: string }; onClose: () => void; onCreated: (id: string) => void }) {
  const [name, setName] = useState(source ? `${source.name} (bản sao)` : '')
  const [err, setErr] = useState<string>()
  const m = useMutation({
    mutationFn: () => unwrap(api.POST('/api/v1/criteria-sets', { body: { name: name.trim(), source_set_id: source?.id ?? null } })),
    onSuccess: (s) => {
      toast.success('Đã tạo bộ tiêu chí')
      onCreated(s.id)
    },
    onError: toastError,
  })
  return (
    <Dialog
      open
      onClose={onClose}
      title={source ? 'Nhân bản bộ tiêu chí' : 'Tạo bộ tiêu chí mẫu'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button loading={m.isPending} onClick={() => (name.trim() ? m.mutate() : setErr('Bắt buộc'))}>
            Tạo
          </Button>
        </>
      }
    >
      <Field label="Tên bộ" htmlFor="cs_name" error={err}>
        <Input id="cs_name" autoFocus maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
    </Dialog>
  )
}
