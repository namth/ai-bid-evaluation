import { toast } from 'sonner'
import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'
import { ApiError } from './api/client'

/** Lỗi hệ thống = toast đỏ kèm mã lỗi (docs/03). */
export function toastError(e: unknown) {
  if (e instanceof ApiError) toast.error(e.message, { description: `Mã lỗi: ${e.code}` })
  else toast.error('Không kết nối được máy chủ', { description: 'Mã lỗi: NETWORK_ERROR' })
}

/** Đưa error.details {field: [msg]} của API vào dưới từng trường; còn lại → toast. */
export function applyApiErrors<T extends FieldValues>(e: unknown, setError: UseFormSetError<T>, fields: readonly string[]) {
  if (e instanceof ApiError && e.details) {
    let matched = false
    for (const [k, v] of Object.entries(e.details)) {
      if (fields.includes(k)) {
        setError(k as Path<T>, { message: Array.isArray(v) ? String(v[0]) : String(v) })
        matched = true
      }
    }
    if (matched) return
  }
  toastError(e)
}
