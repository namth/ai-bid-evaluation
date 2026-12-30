import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import { Badge, Button, EmptyState, Input, PageHeader, Select, Skeleton, Textarea } from '@/components/ui'
import { api, ApiError, unwrap, type S } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { toastError } from '@/lib/errors'
import { CRITERION_KIND, FORM_LABEL } from '@/lib/labels'
import { useCriteriaSet, usePackage } from '@/lib/queries'
import { cn } from '@/lib/utils'

type Item = S['CriterionIn'] & { _k: string }
const FORMS = ['MAU_01', 'MAU_02', 'MAU_02B'] as const
const FIELD_TYPES: S['FieldType'][] = ['money', 'number', 'percent', 'date', 'text', 'bool']
let seq = 0
const key = () => `n${++seq}`

/** SCR-10: soạn bộ tiêu chí theo 3 mẫu; lưu cả bộ bằng PUT (server kiểm mã, công thức, quan hệ cha). */
export function CriteriaSetEditorPage() {
  const { id = '' } = useParams()
  const cs = useCriteriaSet(id)
  if (cs.isPending) return <Skeleton className="h-96" />
  if (cs.isError) return <EmptyState title="Không tìm thấy bộ tiêu chí" />
  // key: dữ liệu server đổi (sau lưu) → dựng lại state soạn thảo
  return <Editor key={cs.dataUpdatedAt} set={cs.data} />
}

function Editor({ set }: { set: S['CriteriaSetOut'] }) {
  const id = set.id
  const me = useUser()
  const qc = useQueryClient()
  const pkg = usePackage(set.package_id ?? '')
  const [name, setName] = useState(set.name)
  const [items, setItems] = useState<Item[]>(() => set.items.map((c) => ({ ...c, _k: c.id })))
  const [form, setForm] = useState<(typeof FORMS)[number]>('MAU_01')
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [dirty, setDirty] = useState(false)

  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.PUT('/api/v1/criteria-sets/{set_id}', {
          params: { path: { set_id: id } },
          body: { name: name.trim() || null, items: items.map(({ _k, ...i }) => ({ ...i, parent_code: i.parent_code || null, params: i.kind === 'QUANTITATIVE' ? i.params : null })) },
        }),
      ),
    onSuccess: (d) => {
      setErrs({})
      qc.setQueryData(['criteria-set', id], d)
      toast.success('Đã lưu bộ tiêu chí')
    },
    onError: (e) => {
      if (e instanceof ApiError && e.details) setErrs(Object.fromEntries(Object.entries(e.details).map(([k, v]) => [k, Array.isArray(v) ? v.join('; ') : String(v)])))
      toastError(e)
    },
  })

  const editable = !set.locked_at && (set.is_template ? me.role === 'ADMIN' : me.role !== 'LANH_DAO' && (!pkg.data || pkg.data.status === 'DRAFT'))

  const upd = (k: string, patch: Partial<Item>) => {
    setItems((xs) => xs.map((x) => (x._k === k ? { ...x, ...patch } : x)))
    setDirty(true)
  }
  const move = (k: string, d: -1 | 1) => {
    setItems((xs) => {
      const same = xs.filter((x) => x.form === form)
      const i = same.findIndex((x) => x._k === k)
      const j = i + d
      if (j < 0 || j >= same.length) return xs
      ;[same[i], same[j]] = [same[j], same[i]]
      return [...xs.filter((x) => x.form !== form), ...same]
    })
    setDirty(true)
  }
  const add = () => {
    setItems((xs) => [...xs, { _k: key(), form, code: '', title: '', requirement: '', kind: 'QUALITATIVE', requires_visual: false, mandatory: true, parent_code: null, params: null }])
    setDirty(true)
  }
  const rows = items.map((it, idx) => ({ it, idx })).filter((r) => r.it.form === form)
  const groups = items.filter((x) => x.form === form && x.kind === 'GROUP' && x.code)
  const rowErr = (idx: number) => Object.entries(errs).filter(([k]) => k.startsWith(`items.${idx}.`) || k === `items.${idx}`)

  return (
    <>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {set.is_template ? 'Bộ tiêu chí mẫu' : 'Bộ tiêu chí của gói'}
            {set.locked_at && <Badge className="bg-slate-200 text-slate-700">Đã khoá</Badge>}
          </span>
        }
        actions={
          <>
            {set.package_id && (
              <Link to={`/packages/${set.package_id}`}>
                <Button variant="secondary">Về gói thầu</Button>
              </Link>
            )}
            {editable && (
              <Button loading={save.isPending} disabled={!dirty} onClick={() => save.mutate()}>
                Lưu thay đổi
              </Button>
            )}
          </>
        }
      >
        {editable ? (
          <Input aria-label="Tên bộ tiêu chí" className="max-w-xl" value={name} maxLength={255} onChange={(e) => (setName(e.target.value), setDirty(true))} />
        ) : (
          <p className="text-slate-700">{set.name}</p>
        )}
        {errs.items && <p className="mt-2 text-sm text-red-600" role="alert">{errs.items}</p>}
      </PageHeader>

      <div role="tablist" aria-label="Mẫu" className="mb-3 flex gap-1 border-b border-slate-200">
        {FORMS.map((f) => (
          <button key={f} role="tab" aria-selected={f === form} onClick={() => setForm(f)} className={cn('px-4 py-2 text-sm', f === form ? 'border-b-2 border-blue-700 font-medium text-blue-800' : 'text-slate-600')}>
            {FORM_LABEL[f]} ({items.filter((x) => x.form === f).length})
          </button>
        ))}
      </div>

      {rows.length === 0 && <EmptyState title={`${FORM_LABEL[form]} chưa có tiêu chí`} />}
      <ol className="space-y-3">
        {rows.map(({ it, idx }, pos) => {
          const depth = it.code ? it.code.split('.').length - 1 : 0
          const re = rowErr(idx)
          return (
            <li key={it._k} className={cn('rounded-lg border bg-white p-3', re.length ? 'border-red-300' : 'border-slate-200', it.kind === 'GROUP' && 'bg-slate-50')} style={{ marginLeft: Math.min(depth, 4) * 24 }}>
              <fieldset disabled={!editable} className="grid gap-2 md:grid-cols-[90px_1fr_150px_160px_auto]">
                <legend className="sr-only">Tiêu chí {it.code}</legend>
                <Input aria-label="Mã STT" placeholder="1.2" value={it.code} onChange={(e) => upd(it._k, { code: e.target.value })} />
                <Input aria-label="Tiêu đề" placeholder="Tiêu đề" value={it.title} onChange={(e) => upd(it._k, { title: e.target.value })} />
                <Select aria-label="Loại" value={it.kind} onChange={(e) => upd(it._k, { kind: e.target.value as S['CriterionKind'], params: e.target.value === 'QUANTITATIVE' ? (it.params ?? { fields: [], formula: null }) : null })}>
                  {Object.entries(CRITERION_KIND).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </Select>
                <Select aria-label="Thuộc nhóm" value={it.parent_code ?? ''} onChange={(e) => upd(it._k, { parent_code: e.target.value || null })}>
                  <option value="">— không thuộc nhóm —</option>
                  {groups.filter((g) => g._k !== it._k).map((g) => (
                    <option key={g._k} value={g.code}>
                      {g.code} {g.title.slice(0, 30)}
                    </option>
                  ))}
                </Select>
                {editable && (
                  <span className="flex gap-1">
                    <Button size="sm" variant="ghost" aria-label="Lên" disabled={pos === 0} onClick={() => move(it._k, -1)}>
                      <ArrowUp className="size-4" />
                    </Button>
                    <Button size="sm" variant="ghost" aria-label="Xuống" disabled={pos === rows.length - 1} onClick={() => move(it._k, 1)}>
                      <ArrowDown className="size-4" />
                    </Button>
                    <Button size="sm" variant="ghost" aria-label="Xoá tiêu chí" onClick={() => (setItems((xs) => xs.filter((x) => x._k !== it._k)), setDirty(true))}>
                      <Trash2 className="size-4 text-red-600" />
                    </Button>
                  </span>
                )}
                {it.kind !== 'GROUP' && (
                  <>
                    <Textarea aria-label="Yêu cầu" className="md:col-span-5" rows={2} placeholder="Yêu cầu bằng ngôn ngữ tự nhiên (≥ 10 ký tự)" value={it.requirement ?? ''} onChange={(e) => upd(it._k, { requirement: e.target.value })} />
                    <div className="flex flex-wrap gap-4 text-sm md:col-span-5">
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={it.mandatory ?? true} onChange={(e) => upd(it._k, { mandatory: e.target.checked })} /> Bắt buộc
                      </label>
                      <label className="flex items-center gap-1.5">
                        <input type="checkbox" checked={it.requires_visual ?? false} onChange={(e) => upd(it._k, { requires_visual: e.target.checked })} /> Cần kiểm bằng mắt
                      </label>
                    </div>
                  </>
                )}
                {it.kind === 'QUANTITATIVE' && <ParamsEditor value={it.params ?? { fields: [], formula: null }} onChange={(p) => upd(it._k, { params: p })} />}
              </fieldset>
              {re.length > 0 && (
                <ul className="mt-2 text-sm text-red-600" role="alert">
                  {re.map(([k, v]) => (
                    <li key={k}>
                      {k.replace(`items.${idx}.`, '')}: {v}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ol>
      {editable && (
        <Button variant="secondary" className="mt-3" onClick={add}>
          <Plus className="size-4" aria-hidden /> Thêm tiêu chí vào {FORM_LABEL[form]}
        </Button>
      )}
    </>
  )
}

function ParamsEditor({ value, onChange }: { value: S['CriterionParams']; onChange: (p: S['CriterionParams']) => void }) {
  const fields = value.fields ?? []
  const setField = (i: number, patch: Partial<S['ParamField']>) => onChange({ ...value, fields: fields.map((f, j) => (j === i ? { ...f, ...patch } : f)) })
  return (
    <div className="space-y-2 rounded-md border border-dashed border-slate-300 p-2 md:col-span-5">
      <p className="text-xs font-semibold text-slate-600 uppercase">Trường dữ liệu cần trích (params)</p>
      {fields.map((f, i) => (
        <div key={i} className="grid grid-cols-[1fr_1.5fr_120px_auto_auto] items-center gap-2">
          <Input aria-label="Khoá" placeholder="khoa_truong" className="font-mono" value={f.key} onChange={(e) => setField(i, { key: e.target.value })} />
          <Input aria-label="Nhãn" placeholder="Nhãn hiển thị" value={f.label} onChange={(e) => setField(i, { label: e.target.value })} />
          <Select aria-label="Kiểu" value={f.type} onChange={(e) => setField(i, { type: e.target.value as S['FieldType'] })}>
            {FIELD_TYPES.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </Select>
          <label className="flex items-center gap-1 text-sm">
            <input type="checkbox" checked={f.required ?? true} onChange={(e) => setField(i, { required: e.target.checked })} /> bắt buộc
          </label>
          <Button size="sm" variant="ghost" aria-label="Xoá trường" onClick={() => onChange({ ...value, fields: fields.filter((_, j) => j !== i) })}>
            <Trash2 className="size-4" />
          </Button>
        </div>
      ))}
      <Button size="sm" variant="ghost" onClick={() => onChange({ ...value, fields: [...fields, { key: '', label: '', type: 'number', required: true }] })}>
        <Plus className="size-4" aria-hidden /> Thêm trường
      </Button>
      <Input aria-label="Công thức" className="font-mono" placeholder="Công thức tuỳ chọn, vd doanh_thu_tb >= 2 * gia_goi" value={value.formula ?? ''} onChange={(e) => onChange({ ...value, formula: e.target.value || null })} />
    </div>
  )
}
