import logging
import pandas as pd
from pathlib import Path
from typing import List, Tuple, Dict, Any, Optional
from utils.constants import ValidateFile, Pattern, Columns, VNL_CAT, ImportFileStatus
from models.transaction_prime_model import TransactionModel

from core.base_state_controller import BaseStateController
from config.settings import AppConfig

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TransactionController(BaseStateController):
    def __init__(self, transaction_model: TransactionModel):
        super().__init__()
        self.transaction_model = transaction_model

    def get_default_state(self) -> Dict:
        """Giá trị mặc định cho BinToBin state"""
        return {
            AppConfig.StateKeys.INV_BTB: None,
            AppConfig.StateKeys.DEMAND_DATA: {},
        }
    
    def import_transactions(self, uploadfiles)-> Tuple[bool, str]:
        """Đọc, làm sạch dữ liệu CSV và lưu kết quả chuẩn hóa vào state."""
        result = self.transaction_model.read_files_transaction_csv(uploadfiles)

        if result.status == ImportFileStatus.SUCCESS:
            #Trả status file_import về False. Để không chạy vào phương thức import trong view nữa
            self.state.set(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
            # Lưu cả dữ liệu chi tiết đã clean và bảng pallet_moves vào state
            self.state[AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME] = result.data
            self.state[AppConfig.StateKeys.DF_PALLET_MOVES_TRANS_PRIME] = self.transaction_model.pallet_moves

            # Tính sẵn bộ 6 báo cáo toàn bộ dữ liệu
            self.state["full_wms_reports"] = self.transaction_model.build_full_wms_reports(result.data)

            # Reset lại bộ lọc cũ khi nạp bộ file mới
            self.state["selected_date_range"] = None
            self.state["selected_users"] = []

            return True,  f"Import và phân tích thành công {len(result.data):,} giao dịch!"
        elif result.status == ImportFileStatus.INVALID:
            return False, result.error_message
        elif result.status == ImportFileStatus.SYSTEM_ERROR:
            return False, result.error_message

    def get_filter_options(self) -> tuple[list, list]:
        """Lấy danh sách ngày và danh sách nhân viên duy nhất từ df_pallet_moves."""
        """Lấy danh sách ngày ca và nhân sự cho bộ lọc."""
        df_moves = self.state.get(AppConfig.StateKeys.DF_PALLET_MOVES_TRANS_PRIME, pd.DataFrame())
        if df_moves is None or df_moves.empty:
            return [], []

        # Chuyển shift_date (chuỗi 'YYYY-MM-DD') sang kiểu date để tương thích st.date_input
        dates = sorted(pd.to_datetime(df_moves["shift_date"]).dt.date.unique().tolist())
        # Tạo nhãn hiển thị dạng "BID014 - TRANG, VU VAN" cho dễ tìm
        users_df = df_moves[["user_id", "user_name"]].dropna().drop_duplicates()
        user_options = sorted((users_df["user_id"] + " - " + users_df["user_name"]).tolist())
        return dates, user_options

    def _filter_direct_moves(self, date_range: tuple = None, selected_users: list = None) -> pd.DataFrame:
        """Hàm phụ trợ lọc lọc bảng dữ liệu sạch df_direct_moves theo ngày và nhân viên."""
        df_moves = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
        if df_moves is None or df_moves.empty:
            return pd.DataFrame()

        df_filtered = df_moves

        # Lọc theo khoảng ngày (start_date, end_date)
        if date_range and len(date_range) == 2:
            start_str = str(date_range[0])
            end_str = str(date_range[1])
            df_filtered = df_filtered[
                (df_filtered["shift_date"] >= start_str) &
                (df_filtered["shift_date"] <= end_str)
            ]

        # Lọc theo danh sách nhân viên đã chọn (tách lấy mã user đứng trước dấu " - ")
        if selected_users:
            user_codes = [u.split(" - ")[0] for u in selected_users]
            df_filtered = df_filtered[df_filtered["user_id"].isin(user_codes)]

        return df_filtered

    def get_filtered_wms_reports(
        self, 
        date_range: tuple = None, 
        selected_users: list = None
    ) -> tuple[bool, dict[str, pd.DataFrame], dict, str]:
        
        """Trả về bộ 6 báo cáo và 4 chỉ số tổng quan khớp với bộ lọc hiện tại."""
        df_raw_clean = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
        if df_raw_clean is None or df_raw_clean.empty:
            return False, {}, {}, "Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước."

        # Kiểm tra xem người dùng có đang lọc thu hẹp dữ liệu không
        dates, _ = self.get_filter_options()
        is_full_range = (
            not date_range or 
            (len(date_range) == 2 and date_range[0] == min(dates) and date_range[1] == max(dates))
        )
        is_all_users = not selected_users

        # Nếu đang chọn toàn bộ dữ liệu -> Lấy ngay kết quả đã cache sẵn lúc Import (0 giây)
        if is_full_range and is_all_users and "full_wms_reports" in self.state:
            reports = self.state["full_wms_reports"]
        else:
            df_filtered = self._filter_direct_moves(date_range, selected_users)
            if df_filtered.empty:
                return False, {}, {}, "Không có dữ liệu phù hợp với điều kiện lọc hiện tại."
            reports = self.transaction_model.build_full_wms_reports(df_filtered)

        # Tính 4 chỉ số tổng quan từ bảng 2_KPI_Nhan_Vien
        rpt_staff = reports.get("2_KPI_Nhan_Vien", pd.DataFrame())
        if rpt_staff.empty:
            summary = {"total_trips": 0, "total_pallets": 0, "avg_pallets_hr": 0.0, "active_users": 0}
        else:
            total_trips = int(rpt_staff["tong_so_chuyen_xe"].sum())
            total_pallets = int(rpt_staff["tong_so_pallet"].sum())
            total_hours = float(rpt_staff["tong_gio_hien_dien"].sum())
            avg_pallets_hr = round(total_pallets / total_hours, 1) if total_hours > 0 else 0.0
            summary = {
                "total_trips": total_trips,
                "total_pallets": total_pallets,
                "avg_pallets_hr": avg_pallets_hr,
                "active_users": int(rpt_staff["user_id"].nunique())
            }

        return True, reports, summary, "Tải báo cáo thành công."

    def get_excel_download_bytes(self, reports_dict: dict[str, pd.DataFrame]) -> bytes:
        """Tạo luồng file Excel 6 sheet để tải về."""
        if not reports_dict:
            return b""
        return self.transaction_model.export_reports_to_excel_bytes(reports_dict)

######################################################################################################################
# DÙNG CHO VERSION ĐẦU TIÊN CÓ 2 TAB. TRANSACTION VÀ TRANSACTION DETAIL
    def get_kpi_by_user(self, date_range: tuple = None, selected_users: list = None) -> tuple[bool, pd.DataFrame, str]:
        df_filtered = self._filter_pallet_moves(date_range, selected_users)
        if df_filtered.empty:
            return False, pd.DataFrame(), "Không có dữ liệu phù hợp với bộ lọc hiện tại."

        result = self.transaction_model.report_kpi_by_user(df_filtered)
        if result.status == ImportFileStatus.SUCCESS:
            return True, result.data, "Tải báo cáo thành công."
        return False, pd.DataFrame(), result.error_message

    def get_kpi_by_user_date(self, date_range: tuple = None, selected_users: list = None) -> tuple[bool, pd.DataFrame, str]:
        df_filtered = self._filter_pallet_moves(date_range, selected_users)
        if df_filtered.empty:
            return False, pd.DataFrame(), "Không có dữ liệu phù hợp với bộ lọc hiện tại."

        result = self.transaction_model.report_kpi_by_user_date(df_filtered)
        if result.status == ImportFileStatus.SUCCESS:
            return True, result.data, "Tải báo cáo thành công."
        return False, pd.DataFrame(), result.error_message

    def get_kpi_summary(self, date_range: tuple = None, selected_users: list = None) -> dict:
        """Tính các chỉ số tổng quan cho 4 thẻ st.metric."""
        df_filtered = self._filter_pallet_moves(date_range, selected_users)
        
        if df_filtered.empty:
            return {
                "total_pallets": 0,
                "total_quantity": 0.0,
                "avg_duration_sec": 0.0,
                "active_users": 0
            }

        return {
            "total_pallets": int(len(df_filtered)),
            "total_quantity": float(df_filtered["total_qty"].sum()),
            "avg_duration_sec": round(float(df_filtered["move_duration"].mean()), 1),
            "active_users": int(df_filtered["user_id"].nunique())
        }

    def get_transaction_detail(
        self, 
        date_range: tuple = None, 
        selected_users: list = None,
        search_keyword: str = ""
    ) -> tuple[bool, pd.DataFrame, str]:
        
        """Lấy bảng transaction_prime đã làm sạch, có hỗ trợ lọc ngày, nhân viên và tìm kiếm nhanh."""
        df_detail = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
        if df_detail is None or df_detail.empty:
            return False, pd.DataFrame(), "Chưa có dữ liệu chi tiết giao dịch."

        df_filtered = df_detail

        # 1. Lọc theo khoảng ngày
        if date_range and len(date_range) == 2:
            start_str = str(date_range[0])
            end_str = str(date_range[1])
            df_filtered = df_filtered[
                (df_filtered["shift_date"] >= start_str) &
                (df_filtered["shift_date"] <= end_str)
            ]

        # 2. Lọc theo nhân viên
        if selected_users:
            user_codes = [u.split(" - ")[0] for u in selected_users]
            df_filtered = df_filtered[df_filtered["user_id"].isin(user_codes)]

        # 3. Tìm kiếm nhanh theo LPN, Item hoặc Vị trí (nếu người dùng nhập từ khóa)
        if search_keyword and search_keyword.strip():
            kw = search_keyword.strip().lower()
            mask = (
                df_filtered["lpn"].astype(str).str.lower().str.contains(kw, na=False) |
                df_filtered["item"].astype(str).str.lower().str.contains(kw, na=False) |
                df_filtered["real_src_loc"].astype(str).str.lower().str.contains(kw, na=False) |
                df_filtered["real_dest_loc"].astype(str).str.lower().str.contains(kw, na=False)
            )
            df_filtered = df_filtered[mask]

        if df_filtered.empty:
            return False, pd.DataFrame(), "Không tìm thấy dòng giao dịch nào khớp với điều kiện lọc."

        return True, df_filtered, f"Tìm thấy {len(df_filtered):,} giao dịch."

   

###########################################################################################
    # def get_kpi_by_user(self) -> tuple[bool, pd.DataFrame, str]:
    #     df_moves = self.state.get("df_pallet_moves") # Hoặc getattr(self.state, "df_pallet_moves", None)
    #     if df_moves is None or df_moves.empty:
    #         return False, pd.DataFrame(), "Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước."

    #     result = self.transaction_model.report_kpi_by_user(df_moves)
    #     if result.status == ImportFileStatus.SUCCESS:
    #         return True, result.data, "Tải báo cáo thành công."
        
    #     return False, pd.DataFrame(), result.error_message

    # def get_kpi_by_user_date(self) -> tuple[bool, pd.DataFrame, str]:
    #     df_moves = self.state.get("df_pallet_moves")
    #     if df_moves is None or df_moves.empty:
    #         return False, pd.DataFrame(), "Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước."

    #     result = self.transaction_model.report_kpi_by_user_date(df_moves)
    #     if result.status == ImportFileStatus.SUCCESS:
    #         return True, result.data, "Tải báo cáo thành công."
        
    #     return False, pd.DataFrame(), result.error_message

#####################################################################################

