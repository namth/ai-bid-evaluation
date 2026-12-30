import type { S } from './api/client'

export const PACKAGE_STATUS: Record<S['PackageStatus'], { label: string; cls: string }> = {
  DRAFT: { label: 'Nháp', cls: 'bg-slate-100 text-slate-700' },
  PROCESSING: { label: 'Đang xử lý AI', cls: 'bg-blue-100 text-blue-800' },
  EXPERT_REVIEW: { label: 'Chờ chuyên viên duyệt', cls: 'bg-amber-100 text-amber-800' },
  LEADER_REVIEW: { label: 'Chờ lãnh đạo duyệt', cls: 'bg-violet-100 text-violet-800' },
  COMPLETED: { label: 'Hoàn thành', cls: 'bg-green-100 text-green-800' },
}

/** Màu kết quả đồng bộ Excel (docs/03, BR-14). */
export const RESULT: Record<string, { label: string; cls: string }> = {
  DAT: { label: 'Đạt', cls: 'bg-green-100 text-green-800 border-green-300' },
  KHONG_DAT: { label: 'Không đạt', cls: 'bg-red-100 text-red-800 border-red-300' },
  CAN_LAM_RO: { label: 'Cần làm rõ', cls: 'bg-amber-100 text-amber-900 border-amber-300' },
  PENDING: { label: 'Chưa đánh giá', cls: 'bg-slate-100 text-slate-600 border-slate-300' },
}

export const ROLE: Record<S['UserRole'], string> = {
  ADMIN: 'Quản trị',
  CHUYEN_VIEN: 'Chuyên viên',
  LANH_DAO: 'Lãnh đạo',
}

export const FORM_LABEL: Record<S['CriteriaForm'], string> = {
  MAU_01: 'Mẫu 01',
  MAU_02: 'Mẫu 02',
  MAU_02B: 'Mẫu 02B',
}

export const STEP_STATUS: Record<S['StepStatus'], { label: string; cls: string }> = {
  PENDING: { label: 'Chờ', cls: 'bg-slate-100 text-slate-700' },
  RUNNING: { label: 'Đang chạy', cls: 'bg-blue-100 text-blue-800' },
  DONE: { label: 'Xong', cls: 'bg-green-100 text-green-800' },
  LOI: { label: 'Lỗi', cls: 'bg-red-100 text-red-800' },
}

export const STEP_TYPE: Record<S['StepType'], string> = {
  CONVERT: 'Chuyển đổi PDF',
  READ_BATCH: 'Đọc trang',
  OCR_PAGE: 'OCR trang scan',
  EMBED_BATCH: 'Tạo embedding',
  EVALUATE: 'Đánh giá tiêu chí',
  EXPORT: 'Xuất Excel',
}

export const DOC_STATUS: Record<S['DocumentStatus'], { label: string; cls: string }> = {
  UPLOADED: { label: 'Đã tải lên', cls: 'bg-slate-100 text-slate-700' },
  PROCESSING: { label: 'Đang xử lý', cls: 'bg-blue-100 text-blue-800' },
  READY: { label: 'Sẵn sàng', cls: 'bg-green-100 text-green-800' },
  FAILED: { label: 'Lỗi', cls: 'bg-red-100 text-red-800' },
}

export const KB_TYPE: Record<S['KbType'], string> = {
  LAW: 'Luật',
  DECREE: 'Nghị định',
  CIRCULAR: 'Thông tư',
  INTERNAL: 'Quy định nội bộ',
}

export const CRITERION_KIND: Record<S['CriterionKind'], string> = {
  QUALITATIVE: 'Định tính',
  QUANTITATIVE: 'Định lượng',
  GROUP: 'Nhóm',
}
