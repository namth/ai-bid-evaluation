import { ChevronLeft, ChevronRight, ZoomIn, ZoomOut } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import 'react-pdf/dist/Page/TextLayer.css'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { escapeHtml, inQuote } from '@/lib/highlight'
import { Button, Skeleton } from './ui'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// CSP không cho eval (docs/10): tắt đường biên dịch font bằng eval
const OPTIONS = { isEvalSupported: false, withCredentials: true }

/** Chỉ render một trang tại một thời điểm (hồ sơ 500+ trang); pdf.js tải theo Range. */
export function PdfViewer({ documentId, page, quote, onPage }: { documentId: string; page: number; quote?: string; onPage: (p: number) => void }) {
  const [numPages, setNumPages] = useState(0)
  const [scale, setScale] = useState(1)
  const [width, setWidth] = useState(600)
  const box = useRef<HTMLDivElement>(null)
  const file = useMemo(() => `/api/v1/documents/${documentId}/pdf`, [documentId])

  useEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(300, e.contentRect.width - 24)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  const renderText = useCallback(
    ({ str }: { str: string }) => (quote && inQuote(str, quote) ? `<mark class="bg-yellow-300/70 text-transparent">${escapeHtml(str)}</mark>` : escapeHtml(str)),
    [quote],
  )

  // Cuộn tới vùng tô sáng đầu tiên sau khi lớp chữ vẽ xong
  const onText = useCallback(() => box.current?.querySelector('mark')?.scrollIntoView({ block: 'center', behavior: 'smooth' }), [])

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b border-slate-200 bg-white px-2 py-1.5">
        <Button size="sm" variant="ghost" aria-label="Trang trước" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <ChevronLeft className="size-4" aria-hidden />
        </Button>
        <label className="flex items-center gap-1 text-sm">
          Trang
          <input
            type="number"
            className="h-7 w-16 rounded border border-slate-300 px-1 text-center"
            min={1}
            max={numPages || undefined}
            value={page}
            onChange={(e) => {
              const n = Number(e.target.value)
              if (n >= 1 && (!numPages || n <= numPages)) onPage(n)
            }}
          />
          / {numPages || '…'}
        </label>
        <Button size="sm" variant="ghost" aria-label="Trang sau" disabled={!!numPages && page >= numPages} onClick={() => onPage(page + 1)}>
          <ChevronRight className="size-4" aria-hidden />
        </Button>
        <span className="mx-2 h-5 w-px bg-slate-200" />
        <Button size="sm" variant="ghost" aria-label="Thu nhỏ" onClick={() => setScale((s) => Math.max(0.5, s - 0.25))}>
          <ZoomOut className="size-4" aria-hidden />
        </Button>
        <span className="w-12 text-center text-sm tabular-nums">{Math.round(scale * 100)}%</span>
        <Button size="sm" variant="ghost" aria-label="Phóng to" onClick={() => setScale((s) => Math.min(3, s + 0.25))}>
          <ZoomIn className="size-4" aria-hidden />
        </Button>
      </div>
      <div ref={box} className="flex-1 overflow-auto bg-slate-200 p-3">
        <Document
          file={file}
          options={OPTIONS}
          // react-pdf 11 mặc định suspense → lỗi tải ném lên ErrorBoundary; tắt để hiện thông báo tại chỗ
          suspense={false}
          onLoadSuccess={(d) => setNumPages(d.numPages)}
          loading={<Skeleton className="mx-auto h-[800px] w-full max-w-[600px]" />}
          error={<p className="p-4 text-sm text-red-700">Không mở được PDF (tài liệu có thể chưa chuyển đổi xong).</p>}
        >
          <Page suspense={false} pageNumber={page} width={width * scale} renderAnnotationLayer={false} customTextRenderer={renderText} onRenderTextLayerSuccess={onText} className="mx-auto shadow" loading={<Skeleton className="mx-auto h-[800px] w-full" />} />
        </Document>
      </div>
    </div>
  )
}
