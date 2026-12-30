import { Link } from 'react-router'
import { EmptyState } from '@/components/ui'

export function NotFoundPage() {
  return <EmptyState title="Không tìm thấy trang" hint="Trang không tồn tại hoặc bạn không có quyền xem." action={<Link className="text-blue-700 underline" to="/packages">Về danh sách gói thầu</Link>} />
}

/** Lỗi render bất ngờ: thông báo tiếng Việt thay màn lỗi mặc định của React Router (không lộ stack). */
export function ErrorPage() {
  return (
    <div className="p-6">
      <EmptyState title="Đã có lỗi khi hiển thị trang" hint="Tải lại trang; nếu vẫn lỗi, báo quản trị viên kèm thời điểm xảy ra." action={<a className="text-blue-700 underline" href="/packages">Về danh sách gói thầu</a>} />
    </div>
  )
}
