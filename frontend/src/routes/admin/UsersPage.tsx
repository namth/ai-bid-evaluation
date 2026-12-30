import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'
import { Badge, Button, Dialog, EmptyState, Field, Input, PageHeader, Select, TableSkeleton, td, th } from '@/components/ui'
import { api, unwrap, type S } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { applyApiErrors, toastError } from '@/lib/errors'
import { formatDateTime } from '@/lib/format'
import { ROLE } from '@/lib/labels'

type User = S['UserOut']

/** SCR-11a: tạo/khoá người dùng, đổi vai trò, đặt lại mật khẩu. Phân công gói làm ở chi tiết gói. */
export function UsersPage() {
  const me = useUser()
  const qc = useQueryClient()
  const [edit, setEdit] = useState<User | 'new' | null>(null)
  const q = useQuery({ queryKey: ['users'], queryFn: () => unwrap(api.GET('/api/v1/users')) })
  const toggle = useMutation({
    mutationFn: (u: User) => unwrap(api.PATCH('/api/v1/users/{user_id}', { params: { path: { user_id: u.id } }, body: { is_active: !u.is_active } })),
    onSuccess: (u) => {
      toast.success(u.is_active ? 'Đã mở khoá' : 'Đã khoá tài khoản')
      qc.invalidateQueries({ queryKey: ['users'] })
    },
    onError: toastError,
  })
  return (
    <>
      <PageHeader
        title="Người dùng"
        actions={
          <Button onClick={() => setEdit('new')}>
            <Plus className="size-4" aria-hidden /> Thêm người dùng
          </Button>
        }
      />
      {q.isPending ? (
        <TableSkeleton cols={5} />
      ) : q.isError ? (
        <EmptyState title="Không tải được người dùng" action={<Button variant="secondary" onClick={() => q.refetch()}>Thử lại</Button>} />
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full">
            <thead className="border-b border-slate-200 bg-slate-50">
              <tr>
                <th className={th}>Họ tên</th>
                <th className={th}>Email</th>
                <th className={th}>Vai trò</th>
                <th className={th}>Trạng thái</th>
                <th className={th}>Ngày tạo</th>
                <th className={th}><span className="sr-only">Thao tác</span></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((u) => (
                <tr key={u.id} className={u.is_active ? '' : 'text-slate-400'}>
                  <td className={td}>{u.full_name}</td>
                  <td className={td}>{u.email}</td>
                  <td className={td}>{ROLE[u.role]}</td>
                  <td className={td}>
                    {!u.is_active ? (
                      <Badge className="bg-slate-200 text-slate-600">Đã khoá</Badge>
                    ) : u.locked_until && new Date(u.locked_until) > new Date() ? (
                      <Badge className="bg-amber-100 text-amber-800">Tạm khoá đến {formatDateTime(u.locked_until)}</Badge>
                    ) : (
                      <Badge className="bg-green-100 text-green-800">Hoạt động</Badge>
                    )}
                  </td>
                  <td className={td}>{formatDateTime(u.created_at)}</td>
                  <td className={`${td} whitespace-nowrap`}>
                    <Button size="sm" variant="ghost" onClick={() => setEdit(u)}>
                      Sửa
                    </Button>
                    {u.id !== me.id && (
                      <Button size="sm" variant="ghost" loading={toggle.isPending && toggle.variables?.id === u.id} onClick={() => toggle.mutate(u)}>
                        {u.is_active ? 'Khoá' : 'Mở khoá'}
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {edit && <UserDialog user={edit === 'new' ? null : edit} self={edit !== 'new' && edit.id === me.id} onClose={() => setEdit(null)} />}
    </>
  )
}

const ROLES = ['ADMIN', 'CHUYEN_VIEN', 'LANH_DAO'] as const
const pwd = z.string().min(12, 'Mật khẩu ít nhất 12 ký tự').max(256)
const schema = z.object({
  email: z.string().trim().min(1, 'Bắt buộc').max(254).email('Email không hợp lệ'),
  full_name: z.string().trim().min(1, 'Bắt buộc').max(255),
  role: z.enum(ROLES),
  password: z.union([pwd, z.literal('')]),
})
type Form = z.infer<typeof schema>

function UserDialog({ user, self, onClose }: { user: User | null; self: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const { register, handleSubmit, setError, formState } = useForm<Form>({
    resolver: zodResolver(schema.refine((v) => user || v.password, { path: ['password'], message: 'Bắt buộc với người dùng mới' })),
    defaultValues: { email: user?.email ?? '', full_name: user?.full_name ?? '', role: user?.role ?? 'CHUYEN_VIEN', password: '' },
  })
  const e = formState.errors
  const m = useMutation({
    mutationFn: (v: Form) =>
      user
        ? unwrap(api.PATCH('/api/v1/users/{user_id}', { params: { path: { user_id: user.id } }, body: { full_name: v.full_name, role: self ? undefined : v.role, password: v.password || undefined } }))
        : unwrap(api.POST('/api/v1/users', { body: { email: v.email, full_name: v.full_name, role: v.role, password: v.password } })),
    onSuccess: () => {
      toast.success(user ? 'Đã cập nhật' : 'Đã tạo người dùng')
      qc.invalidateQueries({ queryKey: ['users'] })
      onClose()
    },
    onError: (x) => applyApiErrors(x, setError, ['email', 'full_name', 'role', 'password']),
  })
  return (
    <Dialog
      open
      onClose={onClose}
      title={user ? 'Sửa người dùng' : 'Thêm người dùng'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button type="submit" form="user-form" loading={m.isPending}>
            Lưu
          </Button>
        </>
      }
    >
      <form id="user-form" className="space-y-3" onSubmit={handleSubmit((v) => m.mutate(v))} noValidate>
        <Field label="Email" htmlFor="u_email" error={e.email?.message}>
          <Input id="u_email" type="email" autoComplete="off" disabled={!!user} {...register('email')} />
        </Field>
        <Field label="Họ tên" htmlFor="u_name" error={e.full_name?.message}>
          <Input id="u_name" {...register('full_name')} />
        </Field>
        <Field label="Vai trò" htmlFor="u_role" error={e.role?.message} hint={self ? 'Không tự đổi vai trò của chính mình' : undefined}>
          <Select id="u_role" disabled={self} {...register('role')}>
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {ROLE[r]}
              </option>
            ))}
          </Select>
        </Field>
        <Field label={user ? 'Mật khẩu mới (để trống nếu không đổi)' : 'Mật khẩu'} htmlFor="u_pwd" error={e.password?.message} hint="Ít nhất 12 ký tự">
          <Input id="u_pwd" type="password" autoComplete="new-password" {...register('password')} />
        </Field>
      </form>
    </Dialog>
  )
}
