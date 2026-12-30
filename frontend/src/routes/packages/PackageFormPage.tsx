import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'
import { z } from 'zod'
import { Button, Card, EmptyState, Field, Input, PageHeader, Select, Skeleton } from '@/components/ui'
import { api, unwrap } from '@/lib/api/client'
import { applyApiErrors } from '@/lib/errors'

const schema = z.object({
  code: z.string().trim().min(1, 'Nhập mã gói thầu').max(50, 'Tối đa 50 ký tự').regex(/^[A-Za-z0-9._/-]+$/, 'Chỉ gồm chữ, số và . _ / -'),
  name: z.string().trim().min(1, 'Nhập tên gói thầu').max(500, 'Tối đa 500 ký tự'),
  closing_date: z.string().min(1, 'Chọn ngày đóng thầu'),
  template_set_id: z.string().optional(),
})
type Form = z.infer<typeof schema>
const FIELDS = ['code', 'name', 'closing_date', 'template_set_id'] as const

/** SCR-03: tạo / sửa gói (chỉ khi Nháp). Upload E-HSMT nằm ở trang chi tiết sau khi tạo. */
export function PackageFormPage() {
  const { id } = useParams()
  const editing = !!id
  const nav = useNavigate()
  const qc = useQueryClient()
  const pkg = useQuery({
    queryKey: ['package', id],
    queryFn: () => unwrap(api.GET('/api/v1/packages/{package_id}', { params: { path: { package_id: id! } } })),
    enabled: editing,
  })
  const sets = useQuery({
    queryKey: ['criteria-sets'],
    queryFn: () => unwrap(api.GET('/api/v1/criteria-sets')),
    enabled: !editing,
  })
  const { register, handleSubmit, formState, setError, reset } = useForm<Form>({ resolver: zodResolver(schema) })

  useEffect(() => {
    if (pkg.data) reset({ code: pkg.data.code, name: pkg.data.name, closing_date: pkg.data.closing_date ?? '' })
  }, [pkg.data, reset])
  useEffect(() => {
    const only = sets.data?.items.length === 1 ? sets.data.items[0].id : undefined
    if (!editing && only) reset((v) => ({ ...v, template_set_id: only }))
  }, [editing, sets.data, reset])

  async function onSubmit(v: Form) {
    try {
      if (editing) {
        await unwrap(api.PATCH('/api/v1/packages/{package_id}', { params: { path: { package_id: id } }, body: { code: v.code, name: v.name, closing_date: v.closing_date } }))
        toast.success('Đã lưu gói thầu')
        qc.invalidateQueries({ queryKey: ['package', id] })
        nav(`/packages/${id}`)
      } else {
        const p = await unwrap(api.POST('/api/v1/packages', { body: { code: v.code, name: v.name, closing_date: v.closing_date, template_set_id: v.template_set_id || null } }))
        toast.success('Đã tạo gói thầu — tải lên E-HSMT để bắt đầu')
        qc.invalidateQueries({ queryKey: ['packages'] })
        nav(`/packages/${p.id}`)
      }
    } catch (e) {
      applyApiErrors(e, setError, FIELDS)
    }
  }

  if (editing && pkg.isPending) return <Skeleton className="h-72 max-w-2xl" />
  if (editing && pkg.isError) return <EmptyState title="Không tìm thấy gói thầu" />
  if (editing && pkg.data && pkg.data.status !== 'DRAFT')
    return <EmptyState title="Chỉ sửa được gói ở trạng thái Nháp" action={<Link className="text-blue-700 underline" to={`/packages/${id}`}>Về chi tiết gói</Link>} />

  const e = formState.errors
  return (
    <>
      <PageHeader title={editing ? 'Sửa gói thầu' : 'Tạo gói thầu'} />
      <Card className="max-w-2xl">
        <form className="space-y-4" onSubmit={handleSubmit(onSubmit)} noValidate>
          <Field label="Mã gói thầu" htmlFor="code" error={e.code?.message}>
            <Input id="code" aria-invalid={!!e.code} {...register('code')} />
          </Field>
          <Field label="Tên gói thầu" htmlFor="name" error={e.name?.message}>
            <Input id="name" aria-invalid={!!e.name} {...register('name')} />
          </Field>
          <Field label="Ngày đóng thầu" htmlFor="closing_date" error={e.closing_date?.message}>
            <Input id="closing_date" type="date" className="w-48" aria-invalid={!!e.closing_date} {...register('closing_date')} />
          </Field>
          {!editing && (
            <Field label="Bộ tiêu chí mẫu để nhân bản" htmlFor="template_set_id" error={e.template_set_id?.message} hint="Gói nhận một bản sao riêng, sửa được khi còn Nháp.">
              {sets.isPending ? (
                <Skeleton className="h-9" />
              ) : (
                <Select id="template_set_id" {...register('template_set_id')}>
                  <option value="">— Không dùng bộ mẫu —</option>
                  {sets.data?.items.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name} ({s.item_count} tiêu chí)
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          )}
          <div className="flex gap-2 pt-2">
            <Button type="submit" loading={formState.isSubmitting}>
              {editing ? 'Lưu' : 'Tạo gói thầu'}
            </Button>
            <Button variant="ghost" onClick={() => nav(-1)}>
              Huỷ
            </Button>
          </div>
        </form>
      </Card>
    </>
  )
}
