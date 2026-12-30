import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { StatusBadge } from '@/components/badges'
import { Button, EmptyState, Input, PageHeader, Select, TableSkeleton, td, th } from '@/components/ui'
import { api, unwrap, type S } from '@/lib/api/client'
import { useUser } from '@/lib/auth'
import { formatDate } from '@/lib/format'
import { PACKAGE_STATUS } from '@/lib/labels'

export function PackagesPage() {
  const me = useUser()
  const [params, setParams] = useSearchParams()
  const status = (params.get('status') || undefined) as S['PackageStatus'] | undefined
  const q = params.get('q') || undefined
  const page = Number(params.get('page') || 1)
  const [search, setSearch] = useState(q ?? '')

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['packages', { status, q, page }],
    queryFn: () => unwrap(api.GET('/api/v1/packages', { params: { query: { status, q, page } } })),
    placeholderData: keepPreviousData,
  })

  function set(next: Record<string, string | undefined>) {
    const p = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v) p.set(k, v)
      else p.delete(k)
    }
    if (!('page' in next)) p.delete('page')
    setParams(p)
  }

  const canCreate = me.role !== 'LANH_DAO'
  const createBtn = canCreate && (
    <Link to="/packages/new">
      <Button>
        <Plus className="size-4" aria-hidden /> Tạo gói thầu
      </Button>
    </Link>
  )
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  return (
    <>
      <PageHeader title="Gói thầu" actions={createBtn} />
      <form
        className="mb-4 flex flex-wrap gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          set({ q: search.trim() || undefined })
        }}
        role="search"
      >
        <div className="relative w-72">
          <Search className="absolute top-2.5 left-2.5 size-4 text-slate-400" aria-hidden />
          <Input className="pl-8" placeholder="Tìm theo mã hoặc tên gói" aria-label="Tìm theo mã hoặc tên gói" value={search} onChange={(e) => setSearch(e.target.value)} />
        </div>
        <Select className="w-56" aria-label="Lọc theo trạng thái" value={status ?? ''} onChange={(e) => set({ status: e.target.value || undefined })}>
          <option value="">Tất cả trạng thái</option>
          {Object.entries(PACKAGE_STATUS).map(([k, v]) => (
            <option key={k} value={k}>
              {v.label}
            </option>
          ))}
        </Select>
        <Button type="submit" variant="secondary">
          Tìm
        </Button>
      </form>

      {isPending ? (
        <TableSkeleton cols={5} />
      ) : isError ? (
        <EmptyState title="Không tải được danh sách" action={<Button variant="secondary" onClick={() => refetch()}>Thử lại</Button>} />
      ) : data.items.length === 0 ? (
        q || status ? (
          <EmptyState title="Không có gói thầu khớp bộ lọc" action={<Button variant="secondary" onClick={() => { setSearch(''); setParams({}) }}>Xoá bộ lọc</Button>} />
        ) : (
          <EmptyState title="Chưa có gói thầu" hint={canCreate ? 'Tạo gói thầu đầu tiên để bắt đầu đánh giá.' : 'Bạn chưa được phân công gói thầu nào.'} action={createBtn} />
        )
      ) : (
        <>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full">
              <thead className="border-b border-slate-200 bg-slate-50">
                <tr>
                  <th className={th}>Mã gói</th>
                  <th className={th}>Tên gói thầu</th>
                  <th className={th}>Ngày đóng thầu</th>
                  <th className={th}>Nhà thầu</th>
                  <th className={th}>Trạng thái</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.items.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50">
                    <td className={td}>
                      <Link to={`/packages/${p.id}`} className="font-medium text-blue-700 hover:underline">
                        {p.code}
                      </Link>
                    </td>
                    <td className={td}>{p.name}</td>
                    <td className={td}>{formatDate(p.closing_date)}</td>
                    <td className={td}>{p.bidder_count}</td>
                    <td className={td}>
                      <StatusBadge status={p.status} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <nav className="mt-3 flex items-center justify-between text-sm text-slate-600" aria-label="Phân trang">
            <span>
              {data.total} gói · trang {data.page}/{pages}
            </span>
            <div className="flex gap-2">
              <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => set({ page: String(page - 1) })}>
                Trước
              </Button>
              <Button size="sm" variant="secondary" disabled={page >= pages} onClick={() => set({ page: String(page + 1) })}>
                Sau
              </Button>
            </div>
          </nav>
        </>
      )}
    </>
  )
}
