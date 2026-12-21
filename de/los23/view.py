"""Self-contained Vietnamese report; no web server or network calls."""
from html import escape


LABELS = {
    "PERMISSIVE_DELAY_METHOD_REQUIRED": "Có công suất F.12, thiếu cơ sở tính trễ cho xanh phải nhường",
    "DISRUPTED_RUN": "Kỳ bị chặn do dịch chuyển hoặc xe bị loại",
    "UNVERIFIED_COLLISION": "Chưa xác minh được tình trạng xe sau va chạm",
    "NO_DEMAND": "Không có nhu cầu ròng",
    "TANGENT_INSCRIBED_RADIUS_OUTSIDE_TCCS_FIG38_DOMAIN": "Bán kính chưa đủ căn cứ (Hình 38)",
    "TCCS_FIG38_DOES_NOT_COVER_UTURN_MOVEMENTS": "Thiếu dòng bão hòa quay đầu",
    "UTURN_METHOD": "Thiếu phương pháp quay đầu",
    "F32_OPPOSING_FLOW": "Cần tính dòng đối diện (F.3.2)",
    "UNRESOLVED_TRANSFER": "Chưa xác định làn cuối",
    "ASYMMETRIC_NON_CIRCULAR_TURN_EXCEEDS_SYMMETRY_GATE": "Hai tiếp tuyến lệch quá 0,50 m",
    "INSCRIBED_ARC_EXCEEDS_TRAJECTORY_AGREEMENT_GATE": "Cung tròn lệch quỹ đạo quá 0,60 m",
    "MISSING_PCU": "Thiếu hệ số quy đổi",
}
NAMES = {"s": "Thẳng", "l": "Trái", "r": "Phải", "t": "Quay đầu"}


def fmt(n):
    return "—" if n is None else f"{n:.2f}"


def render(data, path):
    rows = []
    study = data.get("research")
    intro = ""
    extra = ""
    if study:
        actuator = data.get("actuator")
        source = "Dùng các flow XML cố định."
        if actuator:
            names = {"normal": "Normal", "mixed": "Hỗn hợp thử nghiệm · 4.800 xe/h",
                     "linked": "Tuyến liên nút · 4.800 xe/h · Chỉ đi thẳng tại 5 nút, rẽ tại nút phụ · Không đại diện giao thông rẽ hỗn hợp",
                     "corridors": "Thử nghiệm 11 nguồn, chỉ đi thẳng tại 5 nút · 4.800 xe/h · Không đại diện giao thông rẽ hỗn hợp",
                     "through": "Kiểm chứng đi thẳng · 4.800 xe/h · Không đại diện giao thông rẽ hỗn hợp"}
            source = (f"ScenarioDemandActuator · {names[actuator['profile']]} · seed {actuator['seed']} · "
                      f"{actuator['requested']} yêu cầu · {actuator['departed']} xe đã vào mạng · "
                      f"{actuator['route_failures']} lần lỗi định tuyến.")
        intro = f"""<h2>Đối chiếu tốc độ · {study['graded']}/23 làn có mẫu</h2>
        <p>Cột tham khảo áp dụng các ngưỡng Bảng 4 cho thời gian mất do tốc độ thấp
        trên vùng cảm biến. Tính trên lượt đã qua vạch, kể cả xe không dừng.
        Đây là chỉ số nghiên cứu riêng, không thay thế công thức F.5–F.6.
        Có {study['unfinished_corridor_visits']} lượt trong vùng chưa hoàn tất khi kết thúc.</p>
        <p>Mỗi bước cộng Δt × max(0, 1 − tốc độ xe / tốc độ tham chiếu).
        Tốc độ tham chiếu lấy giá trị thấp hơn giữa giới hạn làn và tốc độ tối đa của loại xe.
        Dừng khi tốc độ dưới 0,1 m/s. Mẫu ít có thể khiến mức tham khảo thay đổi mạnh.</p>"""
        intro += f"""<h2>Chờ đến đèn xanh · {study['signal_lanes']}/23 làn</h2>
        <p>Giả định xe đến ngẫu nhiên đều trong chu kỳ, không có hàng chờ. Tính cả xanh phải nhường
        là bắt đầu xanh. Chỉ số này bằng bình phương thời gian ngoài xanh chia hai lần chu kỳ.
        Không dùng để xếp LOS.</p>"""
        intro = f"<p><strong>{source}</strong></p>" + intro
        extra = "<th>Lượt qua</th><th>Dừng (s/xe)</th><th>Mất do tốc độ (s/xe)</th><th>Tham khảo</th><th>Chờ xanh (s)</th>"
    quality = data.get("collision_quality", {})
    if quality.get("count"):
        explanation = ("Đã đối chiếu xe đến đích hoặc còn trong mạng. Các làn liên quan được đánh dấu để xem xét."
                       if quality["status"] == "WARNING_RETAINED" else "Chưa đủ căn cứ giữ kết quả.")
        intro = f"<p><strong>{quality['count']} cảnh báo va chạm.</strong> {explanation}</p>" + intro
    mode = data.get("radius_mode", "STRICT_TCCS")
    if mode == "ESTIMATED_TCCS":
        intro = ("<p><strong>Ước tính ngoài miền Hình 38.</strong> <a href='strict.html'>Xem đối chứng nghiêm ngặt</a>. Dấu * chỉ làn có nhu cầu rẽ "
                 "dùng bán kính giả định 8 m. Mở mã làn để xem bán kính gốc. "
                 "Các mức LOS có dấu * chỉ dùng cho phân tích độ nhạy.</p>") + intro
    if mode in ("KASA_ESTIMATE", "EXTENDED_STUDY"):
        intro = ("<p><strong>LOS ước tính · Phân tích độ nhạy.</strong> Dấu * chỉ làn sử dụng "
                 "ngưỡng 8 m, khớp đường tròn hoặc tính trễ khi rẽ trái phải nhường. "
                 "Mở mã làn để xem căn cứ. Bán kính lấy từ tim làn SUMO, chưa đo thực địa.</p>") + intro
        if data.get("g14_enabled"):
            intro = ("<p>G.14 (tr. 118–119) dùng cùng khoảng xanh, tính trễ theo f × S. "
                     "Khả năng thông hành P tính riêng theo F-12 và F-17. "
                     "Hình 43 được nội suy gần đúng với lưu lượng quy đổi PCU/h.</p>") + intro
        stages = data.get("coverage_stages")
        if stages:
            intro = (f"<p><a href='strict.html'>Nghiêm ngặt {stages['strict']}/23</a> → "
                     f"<a href='floor.html'>Ngưỡng 8 m {stages['floor']}/23</a> → "
                     f"<a href='fit.html'>Khớp đường tròn {stages['fit']}/23</a> → "
                     f"<strong>Thêm G.14 {stages['report']}/23</strong></p>") + intro
    for r in data["rows"]:
        marked = any(r.get(k) for k in ("uses_radius_floor", "uses_fit", "uses_g14"))
        details = []
        for m in r["movements"]:
            c = m["counts"]
            details.append(f'{NAMES[m["dir"]]} · qua vạch {sum(c["served"].values())}'
                           f' · còn lại {sum(c["final"].values())} · q {fmt(m["q"])}')
            if m.get("f_r_method") == "ESTIMATED_FLOOR_8M" and m["q"]:
                details.append(f'<strong>* Bán kính mô hình {fmt(m["radius_m"])} m → tra ở 8 m · fᵣ = 1,18</strong>')
            if m.get("study_fit") and m["q"]:
                fit = m["study_fit"]
                details.append(f'Bán kính tiếp tuyến {fmt(m["radius_m"])} m · Kasa {fmt(fit["radius_m"])} m '
                               f'· sai số lớn nhất {fmt(fit["max_error_m"])} m · tra ở {fmt(m["lookup_radius_m"])} m')
            if m.get("f32") and m["q"]:
                calculation = m["f32"]
                details.append(f'F.3.2 · dòng đối diện {fmt(calculation["q0_pcu_h"])} · '
                               f'P rẽ trái {fmt(calculation["P"])} PCU/h (ước tính)')
        issues = list(dict.fromkeys(r["reasons"] + r.get("engineering_blockers", [])))
        reasons = " · ".join(LABELS.get(k, k) for k in issues)
        if r.get("uses_radius_floor"):
            reasons = "Ước tính với bán kính 8 m" + (f" · {reasons}" if reasons else "")
        if r.get("uses_fit"):
            reasons += " · Khớp đường tròn Kasa"
        if r.get("uses_g14"):
            reasons += " · G.14, rẽ trái phải nhường"
        reasons = reasons.removeprefix(" · ")
        if r.get("collision_warnings"):
            times = ", ".join(f"{t:.2f} s" for t in r["collision_warnings"])
            reasons = f"{reasons or 'Đủ điều kiện mô hình'} · Cảnh báo va chạm liên quan lúc {times}"
        status = "valid" if r["los"] else "empty" if "NO_DEMAND" in r["reasons"] else "missing"
        research = ""
        if study:
            v = r["research"]
            if "NO_DEMAND" in r["reasons"]:
                reasons += f""" · Cả nhánh có {r['approach_served']} lượt qua vạch"""
            wait = fmt(r["signal"]["uniform_wait_s"] if r["signal"] else None)
            research = f"""<td>{v['completed']}</td><td>{fmt(v['mean_stopped_s'])}</td>
            <td>{fmt(v['mean_speed_deficit_s'])}</td><td>{v['reference_band'] or '—'}</td><td>{wait}</td>"""
        rows.append(f"""<tr data-node="{escape(r['node'])}" data-status="{status}">
        <td><strong>{escape(r['node'])}</strong> / {escape(r['approach'])}</td>
        <td><details><summary>{escape(r['lane'])}</summary>{'<br>'.join(details)}</details></td>
        <td>{fmt(r['q'])}</td><td>{fmt(r['S'])}</td><td>{fmt(r['P'])}</td>
        <td>{fmt(r['delay_s'])}</td><td><b>{r['los'] or '—'}{' *' if marked else ''}</b></td>
        {research}<td>{escape(reasons) or 'Đủ điều kiện mô hình'}</td></tr>""")
    nodes = data["nodes"]
    cards = "".join(f"<span>Nút {k} · {v['valid']}/{v['total']} · LOS {v['los'] or '—'}</span>"
                    for k, v in nodes.items())
    diff = data["baseline_differences"]
    check = "Chưa so sánh" if diff is None else f"Sai khác {diff['vehicle']} bản ghi xe, {diff['step']} bước"
    path.write_text(f"""<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LOS | Báo cáo 23 làn</title>
<style>
body{{background:#f1f6f7;color:#143449;font:15px/1.55 system-ui;margin:4vw}}
header{{background:#103745;color:white;border-radius:16px;padding:24px}}
h1{{font-size:clamp(22px,3vw,38px);margin:4px 0 16px}}small{{color:#9ce7da}}
span,select{{display:inline-block;background:#e0f1ef;color:#103745;border:0;border-radius:8px;padding:9px;margin:4px}}
section{{overflow:auto;margin-top:12px}}table{{border-collapse:collapse;width:100%;background:white}}
td,th{{text-align:left;border-bottom:1px solid #dee8ea;padding:12px;vertical-align:top}}
th{{background:#d7e7eb}}summary,select{{cursor:pointer;font:inherit}}summary{{white-space:nowrap;color:#126178}}
details{{font-size:13px}}tr[data-status=valid] b{{color:#00664e}}tr[data-status=missing] td:last-child{{color:#914105}}
</style><header><small>SUMO · FIXED · NGHIÊN CỨU NGOẠI TUYẾN · {mode}</small>
<h1>Có xe qua {sum(any(sum(m["counts"]["served"].values()) for m in r["movements"]) for r in data["rows"])}/23 làn · LOS mô hình F.5–F.6 {data['valid']}/23</h1>
0–{data['seconds']:g} giây · {data['cycles']} chu kỳ · {check}<p>{cards}</p></header>
{intro}<p>Chọn mã làn để xem từng hướng. q là nhu cầu ròng, S là dòng bão hòa, P là khả năng thông hành (PCU/h).
Dấu — là chưa có kết quả. Chỉ xếp loại nút khi đủ tất cả làn.</p>
<select aria-label="Giao lộ" id="node"><option value="">Tất cả nút</option>
{''.join(f'<option>{k}</option>' for k in nodes)}</select>
<select aria-label="Trạng thái" id="grade"><option value="">Tất cả làn</option>
<option value="valid">Có LOS</option><option value="empty">Không có nhu cầu ròng</option>
<option value="missing">Thiếu điều kiện</option></select>
<section><table><thead><tr><th>Nút</th><th>Làn / hướng</th><th>q</th><th>S</th><th>P</th>
<th>Trễ (s/xe)</th><th>LOS</th>{extra}<th>Điều kiện F.5</th></tr></thead><tbody>{''.join(rows)}</tbody></table></section>
<p>Kết quả chẩn đoán từ lúc mạng trống, chỉ xét xe tới làn vạch dừng. Có thể bỏ sót nhu cầu bị chặn phía trước.
Dùng giả thiết của dự án về tốc độ thiết kế, độ dốc và phân nhóm xe buýt. Không dùng để kết luận toàn mạng.</p>
<script>
const nodeFilter=document.querySelector('#node'), gradeFilter=document.querySelector('#grade');
document.addEventListener('change',()=>{{
 for(const row of document.querySelectorAll('tbody tr')){{
 row.hidden=(nodeFilter.value && nodeFilter.value!==row.dataset.node) ||
 Boolean(gradeFilter.value && gradeFilter.value!==row.dataset.status);
 }}
}});
</script></html>""", encoding="utf-8")
