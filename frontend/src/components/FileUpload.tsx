import { Upload } from 'lucide-react'
import { useId, useRef, useState } from 'react'
import { toast } from 'sonner'
import { upload } from '@/lib/api/client'
import { toastError } from '@/lib/errors'
import { ACCEPT, checkFile } from '@/lib/upload'
import { Button } from './ui'

/** Nút chọn tệp → POST multipart; fields thêm vào FormData (kind, bidder_id…). */
export function FileUpload({ url, fields, label, onDone, accept = ACCEPT, check = checkFile, disabled, multiple = true }: {
  url: string
  fields: Record<string, string>
  label: string
  onDone: () => void
  accept?: string
  check?: (f: File) => string | null
  disabled?: boolean
  multiple?: boolean
}) {
  const ref = useRef<HTMLInputElement>(null)
  const id = useId()
  const [busy, setBusy] = useState(false)

  async function onChange(files: FileList | null) {
    if (!files?.length) return
    setBusy(true)
    try {
      for (const f of Array.from(files)) {
        const err = check(f)
        if (err) {
          toast.error(`${f.name}: ${err}`)
          continue
        }
        const fd = new FormData()
        for (const [k, v] of Object.entries(fields)) fd.append(k, v)
        fd.append('file', f)
        try {
          await upload(url, fd)
          toast.success(`Đã tải lên ${f.name}`)
        } catch (e) {
          toastError(e)
        }
      }
    } finally {
      setBusy(false)
      if (ref.current) ref.current.value = ''
      onDone()
    }
  }

  return (
    <>
      <input ref={ref} id={id} type="file" accept={accept} multiple={multiple} className="hidden" onChange={(e) => onChange(e.target.files)} />
      <Button size="sm" variant="secondary" loading={busy} disabled={disabled} onClick={() => ref.current?.click()}>
        <Upload className="size-4" aria-hidden /> {label}
      </Button>
    </>
  )
}
