import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'
import { Button, Dialog, Field, Input } from '@/components/ui'
import { api, unwrap, type S } from '@/lib/api/client'
import { applyApiErrors } from '@/lib/errors'
import { formatVnd, parseVnd } from '@/lib/format'

const schema = z.object({
  name: z.string().trim().min(1, 'Nhập tên nhà thầu').max(500, 'Tối đa 500 ký tự'),
  tax_code: z.string().trim().regex(/^(\d{10}|\d{13})?$/, 'MST gồm 10 hoặc 13 chữ số'),
  bid_price: z.string().refine((v) => parseVnd(v) !== undefined, 'Số nguyên đồng ≥ 0, dạng 1.234.567'),
})
type Form = z.infer<typeof schema>

export function BidderDialog({ packageId, bidder, onClose, onSaved }: { packageId: string; bidder: S['BidderOut'] | null; onClose: () => void; onSaved: () => void }) {
  const { register, handleSubmit, formState, setError } = useForm<Form>({
    resolver: zodResolver(schema),
    values: {
      name: bidder?.name ?? '',
      tax_code: bidder?.tax_code ?? '',
      bid_price: bidder?.bid_price_vnd ? formatVnd(bidder.bid_price_vnd).replace(' ₫', '') : '',
    },
  })

  async function onSubmit(v: Form) {
    const body = { name: v.name, tax_code: v.tax_code || null, bid_price_vnd: parseVnd(v.bid_price) ?? null }
    try {
      if (bidder)
        await unwrap(api.PATCH('/api/v1/packages/{package_id}/bidders/{bidder_id}', { params: { path: { package_id: packageId, bidder_id: bidder.id } }, body }))
      else await unwrap(api.POST('/api/v1/packages/{package_id}/bidders', { params: { path: { package_id: packageId } }, body }))
      toast.success(bidder ? 'Đã lưu nhà thầu' : 'Đã thêm nhà thầu')
      onSaved()
    } catch (e) {
      // API dùng bid_price_vnd, form dùng bid_price
      applyApiErrors(e, (k, err) => setError(String(k) === 'bid_price_vnd' ? 'bid_price' : (k as keyof Form), err), ['name', 'tax_code', 'bid_price_vnd'])
    }
  }

  const e = formState.errors
  return (
    <Dialog
      open
      onClose={onClose}
      title={bidder ? 'Sửa nhà thầu' : 'Thêm nhà thầu'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Huỷ
          </Button>
          <Button type="submit" form="bidder-form" loading={formState.isSubmitting}>
            Lưu
          </Button>
        </>
      }
    >
      <form id="bidder-form" className="space-y-3" onSubmit={handleSubmit(onSubmit)} noValidate>
        <Field label="Tên nhà thầu" htmlFor="b-name" error={e.name?.message}>
          <Input id="b-name" autoFocus aria-invalid={!!e.name} {...register('name')} />
        </Field>
        <Field label="Mã số thuế (tuỳ chọn)" htmlFor="b-tax" error={e.tax_code?.message}>
          <Input id="b-tax" inputMode="numeric" aria-invalid={!!e.tax_code} {...register('tax_code')} />
        </Field>
        <Field label="Giá dự thầu (đồng, tuỳ chọn)" htmlFor="b-price" error={e.bid_price?.message} hint="Nhập dạng 1.234.567">
          <Input id="b-price" inputMode="numeric" aria-invalid={!!e.bid_price} {...register('bid_price')} />
        </Field>
      </form>
    </Dialog>
  )
}
