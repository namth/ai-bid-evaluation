/** docs/03: .pdf, .docx, .xlsx; ≤ 200 MB/file — kiểm trước khi gửi, backend kiểm lại. */
export const ACCEPT = '.pdf,.docx,.xlsx'
export const MAX_UPLOAD_BYTES = 200 * 1024 * 1024

export function checkFile(f: File): string | null {
  if (!/\.(pdf|docx|xlsx)$/i.test(f.name)) return 'Chỉ nhận tệp .pdf, .docx, .xlsx'
  if (f.size > MAX_UPLOAD_BYTES) return 'Tệp vượt quá 200 MB'
  return null
}
