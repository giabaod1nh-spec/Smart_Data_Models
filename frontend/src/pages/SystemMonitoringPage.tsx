import { useQuery } from '@tanstack/react-query'
import { RefreshCw, ServerCog } from 'lucide-react'
import { getSystemHealth } from '@/api/realtimeApi'
import { DataNotice, PageHeader, Panel, PanelHeader, StatusPill, type StatusTone } from '@/components/operations/OperationalUI'

function healthTone(value: unknown): StatusTone {
  if (String(value).toUpperCase() === 'UP') return 'healthy'
  if (String(value).toUpperCase() === 'DOWN') return 'critical'
  return 'neutral'
}

export function SystemMonitoringPage() {
  const query = useQuery({ queryKey: ['system', 'health', 'details-page'], queryFn: getSystemHealth, refetchInterval: 15_000, retry: 1 })
  const health = query.data as Record<string, unknown> | undefined
  const components = [
    { name: 'API Spring', key: 'server', purpose: 'Xác thực và xử lý yêu cầu từ bảng điều khiển' },
    { name: 'FIWARE Orion-LD', key: 'orion', purpose: 'Cập nhật dữ liệu giao thông hiện tại của các giao lộ' },
    { name: 'Dịch vụ cung cấp ngữ cảnh', key: 'contextProvider', purpose: 'Cung cấp dữ liệu ngữ cảnh cho hệ thống' },
    { name: 'API điều khiển / TraCI', key: 'controlApi', purpose: 'Kết nối và gửi lệnh điều khiển đến SUMO' },
  ]
  const upCount = components.filter((component) => String(health?.[component.key]).toUpperCase() === 'UP').length

  return <div className="ops-page">
    <PageHeader title="Giám sát hệ thống" description="Theo dõi kết nối đến các dịch vụ cung cấp dữ liệu giao thông và điều khiển mô phỏng." actions={<button className="secondary-action" onClick={() => void query.refetch()} disabled={query.isFetching}><RefreshCw size={15} />{query.isFetching ? 'Đang cập nhật…' : 'Cập nhật trạng thái'}</button>} />
    {query.isLoading ? <DataNotice state="loading" title="Đang kiểm tra hệ thống" description="Spring đang kiểm tra kết nối đến từng dịch vụ." /> : query.isError ? <DataNotice state="error" title="Không thể kết nối đến API Spring" description="Không tải được trạng thái hệ thống. Hãy kiểm tra máy chủ Spring và cấu hình proxy của Vite." action={<button className="secondary-action" onClick={() => void query.refetch()}>Thử lại</button>} /> : (
      <>
        <div className="system-summary"><ServerCog size={22} /><div><strong>{upCount}/{components.length} dịch vụ đang hoạt động</strong><span>Kiểm tra lần cuối lúc {new Date(query.dataUpdatedAt).toLocaleTimeString('vi-VN')}</span></div><StatusPill tone={upCount === components.length ? 'healthy' : upCount === 0 ? 'critical' : 'warning'}>{upCount === components.length ? 'Hoạt động bình thường' : upCount === 0 ? 'Mất kết nối' : 'Gián đoạn một phần'}</StatusPill></div>
        <Panel>
          <PanelHeader title="Trạng thái dịch vụ" description="Kết quả kiểm tra kết nối do Spring cung cấp" />
          <div className="component-grid">{components.map((component) => {
            const value = health?.[component.key]
            return <div className="component-health" key={component.key}><div><strong>{component.name}</strong><p>{component.purpose}</p></div><StatusPill tone={healthTone(value)}>{String(value).toUpperCase() === 'UP' ? 'Đang hoạt động' : String(value).toUpperCase() === 'DOWN' ? 'Mất kết nối' : 'Chưa xác định'}</StatusPill></div>
          })}</div>
        </Panel>
        <div className="system-grid">
          <Panel><PanelHeader title="Thông tin ngoài phạm vi kiểm tra" description="Các mục này chưa được tính vào trạng thái chung ở trên" /><div className="evidence-list"><div><span>Máy chủ và chủ đề Kafka</span><strong>Chưa có thông tin</strong><small>API /api/system/health chưa cung cấp trạng thái máy chủ Kafka, tốc độ nhận bản tin hay số bản tin tồn đọng.</small></div><div><span>Tiến độ và độ trễ của bộ cập nhật dữ liệu</span><strong>Chưa có thông tin</strong><small>Dữ liệu thời gian thực chỉ cho biết độ mới của dữ liệu và trạng thái cập nhật tại từng giao lộ.</small></div><div><span>Dịch vụ phân tích Gold</span><strong>Tùy tính năng</strong><small>Lỗi phân tích được hiển thị tại màn hình sử dụng dữ liệu Gold.</small></div></div></Panel>
          <Panel><PanelHeader title="Hướng dẫn đọc trạng thái" description="Nơi kiểm tra từng loại thông tin" /><div className="evidence-list"><div><span>Ùn tắc giao thông</span><strong>Vận hành / Giao lộ</strong><small>Xem mật độ, vận tốc và hàng chờ tại từng giao lộ để đánh giá ùn tắc.</small></div><div><span>Trạng thái mô phỏng</span><strong>Trạng thái API điều khiển</strong><small>Máy chủ Spring có thể hoạt động ngay cả khi SUMO đã dừng.</small></div><div><span>Độ mới của dữ liệu</span><strong>Dữ liệu thời gian thực</strong><small>Thông tin về độ mới hiển thị cạnh số liệu giao thông tương ứng.</small></div></div></Panel>
        </div>
      </>
    )}
  </div>
}
