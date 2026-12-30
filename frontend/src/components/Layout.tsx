import { useQueryClient } from '@tanstack/react-query'
import { BookOpen, ClipboardList, FolderKanban, LogOut, ScrollText, Users } from 'lucide-react'
import { NavLink, Navigate, Outlet, useLocation, useNavigate } from 'react-router'
import { api } from '@/lib/api/client'
import { useMe } from '@/lib/auth'
import { ROLE } from '@/lib/labels'
import { cn } from '@/lib/utils'
import { Skeleton } from './ui'

const NAV = [
  { to: '/packages', label: 'Gói thầu', icon: FolderKanban },
  { to: '/kb', label: 'Kho tri thức', icon: BookOpen },
  { to: '/criteria-sets', label: 'Bộ tiêu chí', icon: ClipboardList },
]
const ADMIN_NAV = [
  { to: '/admin/users', label: 'Người dùng', icon: Users },
  { to: '/admin/audit', label: 'Nhật ký', icon: ScrollText },
]

function Item({ to, label, icon: Icon }: (typeof NAV)[number]) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        cn('flex items-center gap-2 rounded-md px-3 py-2 text-sm', isActive ? 'bg-blue-50 font-medium text-blue-800' : 'text-slate-700 hover:bg-slate-100')
      }
    >
      <Icon className="size-4" aria-hidden />
      {label}
    </NavLink>
  )
}

export function AppLayout() {
  const { data: me, isPending } = useMe()
  const loc = useLocation()
  const qc = useQueryClient()
  const nav = useNavigate()

  if (isPending)
    return (
      <div className="flex h-screen">
        <Skeleton className="m-3 w-52" />
        <div className="flex-1 space-y-3 p-6">
          <Skeleton className="h-8 w-64" />
          <Skeleton className="h-64" />
        </div>
      </div>
    )
  if (!me) return <Navigate to={`/login?next=${encodeURIComponent(loc.pathname + loc.search)}`} replace />

  async function logout() {
    await api.POST('/api/v1/auth/logout')
    qc.clear()
    nav('/login', { replace: true })
  }

  return (
    <div className="flex min-h-screen">
      <aside className="sticky top-0 flex h-screen w-56 shrink-0 flex-col border-r border-slate-200 bg-white p-3">
        <div className="mb-4 px-3 py-2">
          <p className="text-sm font-bold text-blue-800">Đánh giá E-HSDT</p>
          <p className="text-xs text-slate-500">Hệ thống nội bộ</p>
        </div>
        <nav className="space-y-1" aria-label="Điều hướng chính">
          {NAV.map((n) => (
            <Item key={n.to} {...n} />
          ))}
          {me.role === 'ADMIN' && (
            <>
              <p className="px-3 pt-4 pb-1 text-xs font-semibold text-slate-400 uppercase">Quản trị</p>
              {ADMIN_NAV.map((n) => (
                <Item key={n.to} {...n} />
              ))}
            </>
          )}
        </nav>
        <div className="mt-auto border-t border-slate-200 pt-3">
          <p className="truncate px-3 text-sm font-medium">{me.full_name}</p>
          <p className="truncate px-3 text-xs text-slate-500">{ROLE[me.role]}</p>
          <button onClick={logout} className="mt-2 flex w-full items-center gap-2 rounded-md px-3 py-2 text-sm text-slate-700 hover:bg-slate-100">
            <LogOut className="size-4" aria-hidden /> Đăng xuất
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 p-6">
        <Outlet />
      </main>
    </div>
  )
}

export function RequireRole({ roles, children }: { roles: string[]; children: React.ReactNode }) {
  const { data: me } = useMe()
  if (!me || !roles.includes(me.role)) return <Navigate to="/packages" replace />
  return <>{children}</>
}
