import streamlit as st
import pandas as pd
from utils.constants import StatusBorder
from views.components.sidebar_menu_trans import *
from views.components.transaction_charts import TransactionCharts
from views.pages.base_streamlit_view import *
from models.transaction_prime_model import TransactionModel
from models.inventory_model import InventoryModel
from controllers.transaction_controller import TransactionController

from config.settings import AppConfig
from views.style.style_css import load_custom_css

class TransactionView(BaseStreamlitView):
    def __init__(self):
        inventory_model = InventoryModel()
        transaction_model = TransactionModel(inventory_model)
        self.transaction_controller = TransactionController(transaction_model)
        load_custom_css()
        

    def import_trans_prime_csv_controler(self):
        link_ton_kho_csv = import_trans_prime_csv()
        status_file_uploader_trans = self.transaction_controller.state.get(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
        if all([link_ton_kho_csv, status_file_uploader_trans]):
            with st.spinner("Đang đọc và làm sạch dữ liệu, vui lòng chờ..."):
                is_valid, message = self.transaction_controller.import_transactions(link_ton_kho_csv)
            if is_valid:
                self.show_success(message=message)
            else:
                self.show_error(message=message)
                st.stop()

    def render(self):
        tab_transation_prime = st.tabs(["Transaction Prime P&G"])

        with tab_transation_prime[0]:
            self.render_tab_transaction()

    def render_tab_transaction(self):
        btn_trans = sidebar_button_transaction()
        self.import_trans_prime_csv_controler()

        if btn_trans:
            self.transaction_controller.state["show_transaction_report"] = True

        if self.transaction_controller.state.get("show_transaction_report", False):
            dates, user_options = self.transaction_controller.get_filter_options()
            if not dates:
                self.show_error(message="Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước.")
                return

            # 1. THANH BỘ LỌC TƯƠNG TÁC
            with st.container(border=StatusBorder.BORDER.value):
                col_date, col_user = st.columns([1, 2])
                with col_date:
                    date_range = st.date_input(
                        "Chọn khoảng ngày ca (Shift Date):",
                        value=(min(dates), max(dates)),
                        min_value=min(dates),
                        max_value=max(dates)
                    )
                with col_user:
                    selected_users = st.multiselect(
                        "Lọc theo Nhân viên:",
                        options=user_options,
                        default=[],
                        placeholder="Tất cả nhân viên"
                    )

                self.transaction_controller.state["selected_date_range"] = date_range
                self.transaction_controller.state["selected_users"] = selected_users

            # Lấy dữ liệu 6 báo cáo & chỉ số tổng quan
            is_valid, reports, summary, msg = self.transaction_controller.get_filtered_wms_reports(
                date_range=date_range,
                selected_users=selected_users
            )

            if not is_valid:
                self.show_error(message=msg)
                return

            # 2. THẺ CHỈ SỐ TỔNG QUAN (KPI CARDS)
            #--- CSS TẠO MÀU & KHUNG VIỀN CHO THẺ METRIC ---
            st.markdown("""
                <style>
                /* 1. Căn giữa khung chứa tổng thể */
                div[data-testid="stMetric"] {
                    background-color: rgba(37, 99, 235, 0.1);
                    border: 1px solid #cbd5e1;
                    border-left: 5px solid #2563eb;
                    padding: 15px 18px;
                    border-radius: 8px;
                    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
                    
                    /* Thêm các dòng này để căn giữa */
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                    text-align: center;
                }

                /* 2. Căn giữa tiêu đề (Label) */
                div[data-testid="stMetricLabel"] {
                    font-weight: 600;
                    color: #475569;
                    justify-content: center;
                    width: 100%;
                }

                /* 3. Căn giữa giá trị chính (Value) */
                div[data-testid="stMetricValue"] {
                    color: inherit;
                    font-size: 1.7rem;
                    justify-content: center;
                    width: 100%;
                }

                /* 4. (Tùy chọn) Căn giữa phần chỉ số tăng/giảm (Delta) nếu có */
                div[data-testid="stMetricDelta"] {
                    justify-content: center;
                    width: 100%;
                }
                </style>
                """, unsafe_allow_html=True)
            col_m1, col_m2, col_m3, col_m4 = st.columns([1, 1, 1, 1])
            col_m1.metric("Tổng số chuyến xe", f"{summary['total_trips']:,}", border=True)
            col_m2.metric("Tổng số Pallet", f"{summary['total_pallets']:,}", border=True)
            col_m3.metric("Năng suất TB", f"{summary['avg_pallets_hr']} PL/giờ", border=True)
            col_m4.metric("Nhân sự tham gia", f"{summary['active_users']} người", border=True)

            # 3. KHU VỰC 6 TAB BÁO CÁO
            col_cfg = TransactionCharts.get_column_configs()
            tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8 = st.tabs([
                "📊 1. Tổng hợp theo Ca",
                "👷 2. KPI Nhân viên",
                "⏰ 3. Nhịp độ theo Giờ",
                "🔄 4. Luồng Khu vực",
                "⚠️ 5. Hàng lỗi (Problem)",
                "🚛 6. Chi tiết Chuyến xe",
                "🔍 7. Transaction Detail",
                "⚖️ 8. Phân tích OT & Hiệu suất"
            ])

            with tab1:
                st.plotly_chart(
                    TransactionCharts.plot_shift_performance(reports["1_Tong_Hop_Theo_Ca"]),
                    use_container_width=True
                )
                st.divider()
                st.dataframe(reports["1_Tong_Hop_Theo_Ca"], column_config=col_cfg, hide_index=True, height=400, use_container_width=True)
            with tab2:
                col_chart1, col_chart2 = st.columns(2)
                with col_chart1:
                    st.plotly_chart(
                        TransactionCharts.plot_top_staff(reports["2_KPI_Nhan_Vien"]),
                        use_container_width=True
                    )
                with col_chart2:
                    fig_disc = TransactionCharts.plot_staff_discipline(reports["2_KPI_Nhan_Vien"])
                    if fig_disc.data:
                        st.plotly_chart(fig_disc, use_container_width=True)
                    else:
                        st.info("Không ghi nhận nhân sự nào đi trễ, về sớm hoặc nghỉ chết >15 phút trong kỳ này.")
                st.divider()
                st.dataframe(reports["2_KPI_Nhan_Vien"], column_config=col_cfg, hide_index=True, height=450, use_container_width=True)
            with tab3:
                st.plotly_chart(
                    TransactionCharts.plot_hourly_workload(reports["3_Nhip_Do_Theo_Gio"]),
                    use_container_width=True
                )
                st.divider()
                st.dataframe(reports["3_Nhip_Do_Theo_Gio"], column_config=col_cfg, hide_index=True, height=400, use_container_width=True)
            with tab4:
                st.plotly_chart(
                    TransactionCharts.plot_area_flows(reports["4_Luong_Khu_Vuc"]),
                    use_container_width=True
                )
                st.divider()
                st.dataframe(reports["4_Luong_Khu_Vuc"], column_config=col_cfg, hide_index=True, height=400, use_container_width=True)
            with tab5:
                if not reports["5_Hang_Loi_Problem"].empty:
                    st.plotly_chart(
                        TransactionCharts.plot_problem_items(reports["5_Hang_Loi_Problem"]),
                        use_container_width=True
                    )
                st.divider()
                st.dataframe(reports["5_Hang_Loi_Problem"], column_config=col_cfg, hide_index=True, height=400, use_container_width=True)
            with tab6:
                df_trips_view = reports["6_Chi_Tiet_Chuyen_Xe"]
                st.caption(f"Tổng cộng {len(df_trips_view):,} chuyến xe (Hiển thị tối đa 5.000 dòng đầu tiên trên web)")
                st.dataframe(df_trips_view.head(5000), column_config=col_cfg, hide_index=True, height=550, use_container_width=True)
            with tab7:
                df_trans = reports["7_Chi_Tiet_Giao_Dich"]
                # 1. Ô tìm kiếm nhanh ngay trên đầu tab
                col_search, col_limit = st.columns([2, 1])
                with col_search:
                    search_kw = st.text_input(
                        "Tra cứu nhanh (nhập mã LPN, Item, Source Location hoặc Destination Location):",
                        placeholder="Nhập mã LPN, Item hoặc Location..."
                    )
                with col_limit:
                    max_rows = st.selectbox("Số dòng hiển thị tối đa:", options=[1000, 5000, 10000], index=0)

                if search_kw.strip():
                    kw = search_kw.strip().lower()
                    mask = (
                        df_trans["lpn"].str.lower().str.contains(kw, na=False) |
                        df_trans["item"].str.lower().str.contains(kw, na=False) |
                        df_trans["real_src_loc"].str.lower().str.contains(kw, na=False) |
                        df_trans["real_dest_loc"].str.lower().str.contains(kw, na=False)
                    )
                    df_trans = df_trans[mask]

                st.caption(f"Tìm thấy {len(df_trans):,} dòng giao dịch (Hiển thị tối đa {max_rows} dòng đầu tiên)")
                st.dataframe(df_trans.head(5000), column_config=col_cfg, hide_index=True, height=550, use_container_width=True)

            with tab8:
                df_eff = reports.get("8_Phan_Tich_OT_Hieu_Suat", pd.DataFrame())
                if df_eff.empty:
                    st.info("Chưa có dữ liệu phân tích hiệu suất và tăng ca.")
                else:
                    # 1. Hiển thị 2 biểu đồ phân tích tương quan OT & Sản lượng
                    st.plotly_chart(
                        TransactionCharts.plot_ot_vs_volume_trend(df_eff),
                        use_container_width=True
                    )
                    st.plotly_chart(
                        TransactionCharts.plot_same_volume_comparison(df_eff),
                        use_container_width=True
                    )

                    # 2. Công cụ đối chiếu trực tiếp 2 ngày bất kỳ (Ngày A vs Ngày B)
                    st.divider()
                    st.subheader("🔍 Đối chiếu trực tiếp 2 ngày làm việc (Cùng sản lượng - Khác nhân lực/OT)")
                    avail_dates = df_eff["shift_date"].tolist()
                    
                    if len(avail_dates) >= 2:
                        col_d1, col_d2 = st.columns(2)
                        with col_d1:
                            day_a = st.selectbox("Chọn Ngày chuẩn (Ngày A):", options=avail_dates, index=0)
                        with col_d2:
                            day_b = st.selectbox("Chọn Ngày cần so sánh (Ngày B):", options=avail_dates, index=len(avail_dates) - 1)

                        row_a = df_eff[df_eff["shift_date"] == day_a].iloc[0]
                        row_b = df_eff[df_eff["shift_date"] == day_b].iloc[0]

                        # Tính % chênh lệch sản lượng giữa Ngày B và Ngày A
                        pct_vol_change = (
                            (row_b["tong_pallet"] - row_a["tong_pallet"]) / row_a["tong_pallet"] * 100
                            if row_a["tong_pallet"] > 0 else 0
                        )

                        # Nếu sản lượng tăng > 10% -> Nguồn lực tăng là bình thường (xanh lá: "normal")
                        # Nếu sản lượng tương đương (<= 10%) hoặc giảm -> Nguồn lực/OT tăng là kém hiệu quả (cảnh báo đỏ: "inverse")
                        resource_delta_color = "normal" if pct_vol_change > 10 else "inverse"

                        c1, c2, c3, c4, c5 = st.columns(5)
                        c1.metric(
                            label=f"Sản lượng ({day_b})",
                            value=f"{int(row_b['tong_pallet']):,} PL",
                            # delta=f"{int(row_b['tong_pallet'] - row_a['tong_pallet']):+,} PL so với {day_a} ({pct_vol_change:+.1f}%)",
                            delta=f"{int(row_b['tong_pallet'] - row_a['tong_pallet']):+,} PL ({pct_vol_change:+.1f}%)",
                            help=f"So sánh ngày {day_b} với ngày chuẩn {day_a}"
                        )
                        c2.metric(
                            label="Số nhân sự tham gia",
                            value=f"{int(row_b['tong_nhan_su'])} người",
                            delta=f"{int(row_b['tong_nhan_su'] - row_a['tong_nhan_su']):+d} người",
                            delta_color=resource_delta_color
                        )
                        c3.metric(
                            label="Tổng giờ công",
                            value=f"{row_b['tong_gio_cong']:.1f} h",
                            delta=f"{row_b['tong_gio_cong'] - row_a['tong_gio_cong']:+.1f} h",
                            delta_color=resource_delta_color
                        )
                        c4.metric(
                            label="Giờ tăng ca (OT)",
                            value=f"{row_b['tong_gio_ot']:.1f} h ({row_b['ty_le_ot_pct']}%)",
                            delta=f"{row_b['tong_gio_ot'] - row_a['tong_gio_ot']:+.1f} h OT",
                            delta_color=resource_delta_color
                        )
                        c5.metric(
                            label="TB Pallet / Chuyến xe",
                            value=f"{row_b['tb_pallet_moi_chuyen']:.2f} PL",
                            delta=f"{row_b['tb_pallet_moi_chuyen'] - row_a['tb_pallet_moi_chuyen']:+.2f} PL"
                        )
                        # 3. Bảng/Khung chẩn đoán nguyên nhân tự động
                        analysis = self.transaction_controller.analyze_daily_variance(row_a, row_b)
                        insight_md = f"**{analysis['headline']}**\n\n" + "\n".join([f"- {r}" for r in analysis["reasons"]])

                        if analysis["status"] == "warning":
                            st.warning(insight_md)
                        elif analysis["status"] == "success":
                            st.success(insight_md)
                        else:
                            st.info(insight_md)

                    st.dataframe(df_eff, column_config=col_cfg, hide_index=True, height=400, use_container_width=True)

            # 4. KHU VỰC XUẤT EXCEL Ở GÓC PHẢI BÊN DƯỚI (Gọn gàng, không làm rối thẻ Metric)
            st.divider()
            _, col_export = st.columns([4, 1])
            with col_export:
                if st.button("⚙️ Export Excel (6 Sheet)", use_container_width=True):
                    with st.spinner("Đang đóng gói file Excel..."):
                        self.transaction_controller.state["excel_ready_bytes"] = self.transaction_controller.get_excel_download_bytes(reports)

                if self.transaction_controller.state.get("excel_ready_bytes"):
                    st.download_button(
                        label="📥 Tải file Excel về máy",
                        data=self.transaction_controller.state["excel_ready_bytes"],
                        file_name=f"Bao_Cao_WMS_{date_range[0]}_{date_range[-1]}.xlsx",
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        use_container_width=True
                    )
                    self.transaction_controller.state["excel_ready_bytes"] = None

'''
    Tab 1 (Biểu đồ cột + đường 2 trục): Nhìn lướt qua là thấy ngay ca nào gánh sản lượng cao nhất (cột xanh) nhưng năng suất trung bình trên đầu người lại đang sụt giảm (đường cam).
    Tab 2 (Biểu đồ thanh ngang tô màu theo tốc độ): Vừa xếp hạng tổng số pallet, vừa phân biệt được ai làm nhiều nhờ tăng ca lâu (màu nhạt) và ai làm nhiều nhờ thao tác nhanh (màu xanh đậm).
    Tab 3 (Biểu đồ cột chồng theo giờ): Chỉ rõ giờ cao điểm nhập hàng, cấp hàng sản xuất và xuất hàng trong ngày để điều phối nhân sự xe nâng hợp lý.
    Tab 4 & Tab 5: Làm nổi bật ngay các tuyến đường vận chuyển chính và những mã hàng lỗi cần ưu tiên xử lý
'''
#======================================================================================================================
# CODE CŨ V1 MỚI CÓ 2 TAB, CHƯA PHẢI 6 TAB
    # def render_tab_transaction(self):
    #     button_trans = sidebar_button_transaction()
    #     self.import_trans_prime_csv_controler()
    #     # load_custom_css()

    #     # Lưu trạng thái bấm nút vào session_state để không bị mất bảng khi tương tác bộ lọc
    #     if button_trans:
    #         self.transaction_controller.state.show_transaction_report = True

    #     if self.transaction_controller.state.get("show_transaction_report", False):
    #         dates, user_options = self.transaction_controller.get_filter_options()

    #         if not dates:
    #             self.show_error(message="Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước.")
    #             return

    #         # --- KHU VỰC BỘ LỌC TƯƠNG TÁC ---
    #         with st.container(border=StatusBorder.BORDER.value):
    #             col_date, col_user = st.columns([1, 2])
    #             with col_date:
    #                 date_range = st.date_input(
    #                     "Chọn khoảng ngày làm việc:",
    #                     value=(min(dates), max(dates)),
    #                     min_value=min(dates),
    #                     max_value=max(dates)
    #                 )
    #             with col_user:
    #                 selected_users = st.multiselect(
    #                     "Lọc theo Nhân viên (gõ mã BID hoặc tên để tìm):",
    #                     options=user_options,
    #                     default=[],
    #                     placeholder="Tất cả nhân viên"
    #                 )

    #             # LƯU VÀO STATE ĐỂ ĐỒNG BỘ SANG TAB TRANSACTION DETAIL
    #             self.transaction_controller.state["selected_date_range"] = date_range
    #             self.transaction_controller.state["selected_users"] = selected_users

    #         # Gọi Controller tính lại KPI dựa trên bộ lọc (chạy dưới 0.05 giây)
    #         summary = self.transaction_controller.get_kpi_summary(date_range, selected_users)
    #         is_valid_user, df_kpi_user, msg_user = self.transaction_controller.get_kpi_by_user(date_range, selected_users)
    #         is_valid_date, df_kpi_user_date, msg_date = self.transaction_controller.get_kpi_by_user_date(date_range, selected_users)

    #         if not is_valid_user:
    #             self.show_error(message=msg_user)
    #             return

    #         # --- KHU VỰC THẺ CHỈ SỐ TỔNG QUAN (KPI CARDS) ---
    #         with st.container(border=StatusBorder.BORDER.value):
    #             m1, m2, m3, m4 = st.columns(4)
    #             m1.metric(label="Tổng số lượt Pallet", value=f"{summary['total_pallets']:,}", border=True)
    #             m2.metric(label="Tổng sản lượng (Quantity)", value=f"{summary['total_quantity']:,.0f}", border=True)
    #             m3.metric(label="Thời gian xử lý TB / Pallet", value=f"{summary['avg_duration_sec']} giây", border=True)
    #             m4.metric(label="Nhân sự tham gia", value=f"{summary['active_users']} người", border=True)

    #         # --- CSS TẠO MÀU & KHUNG VIỀN CHO THẺ METRIC ---
    #         st.markdown("""
    #         <style>
    #         div[data-testid="stMetric"] {
    #             background-color: rgba(37, 99, 235, 0.1);
    #             border: 1px solid #cbd5e1;
    #             border-left: 5px solid #2563eb;
    #             padding: 15px 18px;
    #             border-radius: 8px;
    #             box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
    #         }
    #         div[data-testid="stMetricLabel"] {
    #             font-weight: 600;
    #             color: #475569;
    #         }
    #         div[data-testid="stMetricValue"] {
    #             color: inherit;
    #             font-size: 1.7rem;
    #         }
    #         </style>
    #         """, unsafe_allow_html=True)
    #          # --- KHU VỰC HIỂN THỊ 2 BẢNG CHI TIẾT ---
    #         cont_transaction = st.container(border=StatusBorder.BORDER.value)
    #         with cont_transaction:
    #             cont_kpi_user = st.container(border=StatusBorder.BORDER.value)
    #             cont_kpi_user_date = st.container(border=StatusBorder.BORDER.value)

    #             with cont_kpi_user:
    #                 st.subheader("Tổng hợp KPI theo Nhân viên")
    #                 st.dataframe(df_kpi_user, hide_index=True, height=300, use_container_width=True)

    #             with cont_kpi_user_date:
    #                 st.subheader("Chi tiết sản lượng theo Ngày")
    #                 if is_valid_date:
    #                     st.dataframe(df_kpi_user_date, hide_index=True, height=500, use_container_width=True)
    #                 else:
    #                     self.show_error(message=msg_date)
    #  def render_tab_transaction_detail(self):
    #     # 1. Ô tìm kiếm nhanh ngay trên đầu tab Detail
    #     col_search, col_limit = st.columns([3, 1])
    #     with col_search:
    #         search_kw = st.text_input(
    #             "Tra cứu nhanh (nhập mã LPN, Item, Source Location hoặc Destination Location):",
    #             placeholder="Ví dụ: 0010009772... hoặc F04041F"
    #         )
    #     with col_limit:
    #         max_rows = st.selectbox("Số dòng hiển thị tối đa:", options=[1000, 5000, 10000], index=0)

    #     # Lấy lại bộ lọc ngày và nhân viên đang chọn (nếu có)
    #     date_range = self.transaction_controller.state.get("selected_date_range", None)
    #     selected_users = self.transaction_controller.state.get("selected_users", [])

    #     # 2. Gọi Controller lấy dữ liệu đã lọc
    #     is_valid, df_detail, msg = self.transaction_controller.get_transaction_detail(
    #         date_range=date_range,
    #         selected_users=selected_users,
    #         search_keyword=search_kw
    #     )

    #     if not is_valid:
    #         st.info(msg)
    #         return

    #     # 3. Hiển thị thông báo số lượng dòng và render bảng
    #     st.caption(f"{msg} (Đang hiển thị {min(len(df_detail), max_rows):,} dòng đầu tiên)")
    #     st.dataframe(
    #         df_detail.head(max_rows),
    #         hide_index=True,
    #         height=600,
    #         use_container_width=True
    #     )
#===================================================================================================
            #CODE CŨ V1 KHI CHƯA THÊM BỘ LỌC
            # is_valid_user, df_kpi_user, msg_user = self.transaction_controller.get_kpi_by_user()
            # is_valid_date, df_kpi_user_date, msg_date = self.transaction_controller.get_kpi_by_user_date()

            # # Nếu chưa có dữ liệu hoặc có lỗi thì báo nhẹ nhàng thay vì crash app
            # # if not is_valid_user: và if is_valid_date Đặt 2 câu lệnh đó ở 2 vị trí khác nhau là để tránh vẽ ra 2 cái khung viền trống trơn trên màn hình khi chưa có dữ liệu,
            # # đồng thời vẫn cho phép hiển thị độc lập nếu một trong hai báo cáo gặp lỗi
            # if not is_valid_user:
            #     self.show_error(message=msg_user)
            #     return

            # cont_transaction = st.container(border=StatusBorder.BORDER.value)
            # with cont_transaction:
            #     cont_kpi_user = st.container(border=StatusBorder.BORDER.value)
            #     cont_kpi_user_date = st.container(border=StatusBorder.BORDER.value)

            #     with cont_kpi_user:
            #         st.subheader("Tổng hợp KPI theo Nhân viên")
            #         st.dataframe(df_kpi_user, hide_index=True, height=500, use_container_width=True)

            #     with cont_kpi_user_date:
            #         st.subheader("Chi tiết sản lượng theo Ngày")
            #         if is_valid_date:
            #             st.dataframe(df_kpi_user_date, hide_index=True, height=500, use_container_width=True)
            #         else:
            #             self.show_error(message=msg_date)