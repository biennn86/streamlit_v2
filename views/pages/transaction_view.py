import streamlit as st
import pandas as pd
from utils.constants import StatusBorder
from views.components.sidebar_menu_trans import *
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
        tab_transation, tab_transation_detail = st.tabs(["Transaction", "Transaction Detail"])

        with tab_transation:
            self.render_tab_transaction()

        with tab_transation_detail:
            self.render_tab_transaction_detail()

    def render_tab_transaction_detail(self):
        # 1. Ô tìm kiếm nhanh ngay trên đầu tab Detail
        col_search, col_limit = st.columns([3, 1])
        with col_search:
            search_kw = st.text_input(
                "Tra cứu nhanh (nhập mã LPN, Item, Source Location hoặc Destination Location):",
                placeholder="Ví dụ: 0010009772... hoặc F04041F"
            )
        with col_limit:
            max_rows = st.selectbox("Số dòng hiển thị tối đa:", options=[1000, 5000, 10000], index=0)

        # Lấy lại bộ lọc ngày và nhân viên đang chọn (nếu có)
        date_range = self.transaction_controller.state.get("selected_date_range", None)
        selected_users = self.transaction_controller.state.get("selected_users", [])

        # 2. Gọi Controller lấy dữ liệu đã lọc
        is_valid, df_detail, msg = self.transaction_controller.get_transaction_detail(
            date_range=date_range,
            selected_users=selected_users,
            search_keyword=search_kw
        )

        if not is_valid:
            st.info(msg)
            return

        # 3. Hiển thị thông báo số lượng dòng và render bảng
        st.caption(f"{msg} (Đang hiển thị {min(len(df_detail), max_rows):,} dòng đầu tiên)")
        st.dataframe(
            df_detail.head(max_rows),
            hide_index=True,
            height=600,
            use_container_width=True
        )
    
    def render_tab_transaction(self):
        button_trans = sidebar_button_transaction()
        self.import_trans_prime_csv_controler()
        # load_custom_css()

        # Lưu trạng thái bấm nút vào session_state để không bị mất bảng khi tương tác bộ lọc
        if button_trans:
            self.transaction_controller.state.show_transaction_report = True

        if self.transaction_controller.state.get("show_transaction_report", False):
            dates, user_options = self.transaction_controller.get_filter_options()

            if not dates:
                self.show_error(message="Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước.")
                return

            # --- KHU VỰC BỘ LỌC TƯƠNG TÁC ---
            with st.container(border=StatusBorder.BORDER.value):
                col_date, col_user = st.columns([1, 2])
                with col_date:
                    date_range = st.date_input(
                        "Chọn khoảng ngày làm việc:",
                        value=(min(dates), max(dates)),
                        min_value=min(dates),
                        max_value=max(dates)
                    )
                with col_user:
                    selected_users = st.multiselect(
                        "Lọc theo Nhân viên (gõ mã BID hoặc tên để tìm):",
                        options=user_options,
                        default=[],
                        placeholder="Tất cả nhân viên"
                    )

                # LƯU VÀO STATE ĐỂ ĐỒNG BỘ SANG TAB TRANSACTION DETAIL
                self.transaction_controller.state["selected_date_range"] = date_range
                self.transaction_controller.state["selected_users"] = selected_users

            # Gọi Controller tính lại KPI dựa trên bộ lọc (chạy dưới 0.05 giây)
            summary = self.transaction_controller.get_kpi_summary(date_range, selected_users)
            is_valid_user, df_kpi_user, msg_user = self.transaction_controller.get_kpi_by_user(date_range, selected_users)
            is_valid_date, df_kpi_user_date, msg_date = self.transaction_controller.get_kpi_by_user_date(date_range, selected_users)

            if not is_valid_user:
                self.show_error(message=msg_user)
                return

            # --- KHU VỰC THẺ CHỈ SỐ TỔNG QUAN (KPI CARDS) ---
            with st.container(border=StatusBorder.BORDER.value):
                m1, m2, m3, m4 = st.columns(4)
                m1.metric(label="Tổng số lượt Pallet", value=f"{summary['total_pallets']:,}", border=True)
                m2.metric(label="Tổng sản lượng (Quantity)", value=f"{summary['total_quantity']:,.0f}", border=True)
                m3.metric(label="Thời gian xử lý TB / Pallet", value=f"{summary['avg_duration_sec']} giây", border=True)
                m4.metric(label="Nhân sự tham gia", value=f"{summary['active_users']} người", border=True)

            # --- CSS TẠO MÀU & KHUNG VIỀN CHO THẺ METRIC ---
            st.markdown("""
            <style>
            div[data-testid="stMetric"] {
                background-color: rgba(37, 99, 235, 0.1);
                border: 1px solid #cbd5e1;
                border-left: 5px solid #2563eb;
                padding: 15px 18px;
                border-radius: 8px;
                box-shadow: 0 1px 3px rgba(0, 0, 0, 0.05);
            }
            div[data-testid="stMetricLabel"] {
                font-weight: 600;
                color: #475569;
            }
            div[data-testid="stMetricValue"] {
                color: inherit;
                font-size: 1.7rem;
            }
            </style>
            """, unsafe_allow_html=True)
             # --- KHU VỰC HIỂN THỊ 2 BẢNG CHI TIẾT ---
            cont_transaction = st.container(border=StatusBorder.BORDER.value)
            with cont_transaction:
                cont_kpi_user = st.container(border=StatusBorder.BORDER.value)
                cont_kpi_user_date = st.container(border=StatusBorder.BORDER.value)

                with cont_kpi_user:
                    st.subheader("Tổng hợp KPI theo Nhân viên")
                    st.dataframe(df_kpi_user, hide_index=True, height=300, use_container_width=True)

                with cont_kpi_user_date:
                    st.subheader("Chi tiết sản lượng theo Ngày")
                    if is_valid_date:
                        st.dataframe(df_kpi_user_date, hide_index=True, height=500, use_container_width=True)
                    else:
                        self.show_error(message=msg_date)

            #CODE KHI CHƯA THÊM BỘ LỌC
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