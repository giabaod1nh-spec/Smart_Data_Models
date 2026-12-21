# Kế hoạch phân bổ tuyến cho 23 làn có đèn

Mục tiêu là có mẫu xe và phương pháp tính hợp lệ trên từng làn trong cùng kỳ. Đây là phương án thử nghiệm, chưa thay đổi nhu cầu vận hành.

## 1. Chốt mẫu số

Đếm theo làn vào vật lý ở vạch dừng. Đối chiếu incLanes của junction với connection có tl, linkIndex và chuỗi trạng thái đèn. Không đếm cạnh ra, làn nội bộ hay ô hướng trống trên giao diện. Mỗi làn được tính một lần dù có nhiều hướng rẽ.

| Nút | Nhánh vào và số làn | Làn | Kết nối có tín hiệu | Có xe qua | LOS mô hình sau kiểm tra |
|---|---|---:|---:|---:|---:|
| A | East 1, South 3, West 1 | 5 | 11 | 5 | 2 |
| B | East 3, North 1, South 1 | 5 | 11 | 4 | 1 |
| C | North, South, East, West mỗi nhánh 1 | 4 | 16 | 3 | 2 |
| D | North 3, East 1, West 1 | 5 | 11 | 4 | 1 |
| M | North, South, East, West mỗi nhánh 1 | 4 | 16 | 3 | 1 |
| Tổng | 17 nhánh | 23 | 65 | 19 | 7 |

Mốc đối chiếu là normal, FIXED 60 giây, seed 42, 420 giây, 551 xe vào mạng và 921 lượt qua vạch. Kiểm kê 108 tổ hợp có trọng số dương ở thời điểm 0 và tuyến thực tế. Bốn làn trống đều không có tuyến phù hợp. B/East làn giữa có 2 lượt, cần theo dõi độ ổn định. Không dùng 19 làm mẫu số thay cho 23.

## 2. Thử nghiệm phân bổ có kiểm soát

Tạo phiên bản riêng của cấu hình nguồn và OD cho thử nghiệm. Bảo toàn normal gốc, tỷ lệ loại xe, bản đồ, seed, đèn và hành vi. Không tăng tổng mục tiêu 4.800 xe/giờ. Lưu mã phiên bản và hash danh sách tuyến. Không chỉnh liên kết mạng hoặc ép làn. Các đường dưới đây là ứng viên theo đồ thị cạnh, chưa được xác nhận bởi SUMO theo loại xe.

| Đích | Nguồn đề xuất | Kiểm tra hành trình |
|---|---|---|
| B/South, -1179966753#0_0 | b_south_west | Đi tiếp từ -1179966753#4 qua #3, #2, #1 đến #0 rồi đi thẳng qua B. Kiểm tra ràng buộc turn_from_edge hiện tại. |
| D/West, 694973742#5_0 | a_west_local | Qua A, đi dọc 694973742#0 tới #5, tiếp tục qua D. Kiểm tra kết nối tại M và cạnh thoát. |
| M/North, 35113721#10_0 | c_main | Từ 1184372243 qua 658328100#0 đến C, tiếp tục qua 35113721#5, #6, -1532124585, #8, #9, #10 rồi qua M. |
| C/North, 35113721#4_0 | Xác minh nguồn phía bắc C | Không tìm thấy đường từ 9 nguồn hiện hữu khi loại quay đầu và loại các kết nối đi qua C trước đó. Kiểm tra biên mạng quanh 35113721#0 và -1451938778, quyền xe, hướng đường và khoảng tích xe. Nếu không có nguồn thực tế hợp lý, ghi nhận giới hạn và giữ nguyên nhánh trống. |

### Phân bổ thử ban đầu

- Đề xuất 60 xe/giờ cho mỗi hành trình mới, tương đương kỳ vọng 7 xe trong 420 giây ở trạng thái ổn định. Đây là giá trị thử, chưa hiệu chuẩn và chưa bảo đảm 7 lượt qua vạch.
- Trong b_south_west và a_west_local, chuyển 60 trong 300 xe/giờ mỗi nguồn. Trong c_main, chuyển 60 trong 900 cho M/North. Chỉ giảm các OD còn dư lưu lượng sau khi kiểm tra những làn ít xe. Duy trì tổng trọng số bằng 1 và kiểm tra cả luồng nền lẫn phần tăng thêm.
- Nếu xác minh được nguồn mới phía bắc C, tách thêm 60 từ c_main. Khi đó c_main còn 840 gồm 780 cho các OD cũ và 60 cho M/North. Nguồn mới có 60. Giữ nguyên tổng 4.800 và tuân thủ ngưỡng lưu lượng nền từng nguồn. Nếu chưa xác minh, giữ c_main ở 900.
- Không thể chỉ tăng trọng số của các tuyến hiện hữu. Kiểm tra bộ phân giải route_key, turn_edge, to_edge và turn_from_edge trong Visualize/actuators/demand.py cùng configuration/turn_routes.py. Nếu cần nhiều OD cùng hướng, tách ID tuyến khỏi mã hướng trong phiên bản thử. Kiểm tra cả ảnh hưởng của thứ tự nguồn lên lịch sinh xe.
- Khi thay đổi danh sách nguồn phải kiểm tra registry, hồ sơ nhu cầu khác, bộ quản lý luồng nền runtime_route_files và truy vết cấu hình. Không đưa nguồn mới mặc định vào các kịch bản cũ.

## 3. Nghiệm thu tuyến

1. Dùng SUMO riêng kiểm tra toàn bộ tổ hợp nguồn, hướng, loại xe. Loại tuyến vòng bất hợp lý, đứt kết nối, sai quyền xe hoặc phải quay đầu để đạt chỉ tiêu. Kiểm tra cả đường đi sau nút.
2. Chạy đối chứng với normal cùng cấu hình. So số yêu cầu, chấp nhận, xuất phát, xe tồn, lượt qua vạch, lỗi định tuyến, va chạm, teleport và quãng đường. Tách mục tiêu xe/giờ khỏi lưu lượng quan sát.
3. Kiểm tra đồng thời 23 làn trong từng kỳ trọn chu kỳ. Xem lại theo nhiều seed và kỳ dài hơn sau khi thử ngắn đạt. Không cộng gộp độ phủ từ các kỳ khác nhau. Nếu mất mẫu ở làn cũ, điều chỉnh lại OD và ghi rõ thay đổi.
4. Trước khi tích hợp, kiểm tra tương thích schema, hợp đồng AI, KPI và khả năng tái lập normal cũ. Đánh giá lại AI trên phân bố mới nếu dùng cho so sánh.

## 4. Điều kiện LOS riêng

- Kết quả hiện tại có 12 làn thiếu dòng bão hòa cho hướng rẽ. Trong đó D/East, M/East và M/West cần thêm F.3.2. Kiểm chứng bán kính, dòng đối diện, vùng chờ và thời gian xanh. Kiểm kê lại khi đổi OD.
- Cảnh báo collision chỉ được giữ dưới dạng cảnh báo khi chế độ warn, số sự kiện khớp log và các xe đến đích hoặc còn được theo dõi cuối kỳ. Vẫn kiểm tra cân bằng, khung dữ liệu, tín hiệu và các điều kiện kỹ thuật. Đánh dấu làn trực tiếp và làn vạch dừng đầu tiên quan sát được sau sự kiện. Không coi đây là giới hạn lan truyền ùn tắc.
- Không gán A cho làn không có nhu cầu. Không thay thế LOS mô hình bằng chỉ số tốc độ hoặc chờ xanh. Chỉ công bố toàn nút khi tất cả làn tại nút đủ điều kiện.
