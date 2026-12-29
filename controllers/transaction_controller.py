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
    
    def import_transactions(self, link_file)-> Tuple[bool, str]:
        result = self.transaction_model.read_files_transaction_csv(link_file)

        if result.status == ImportFileStatus.SUCCESS:
            #Trả status file_import về False. Để không chạy vào phương thức import trong view nữa
            self.state.set(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
            # Đưa transaction prime vào state
            self.state.transaction_prime = result.data
            # Chưa khai báo df_pallet_moves trong config
            self.state.df_pallet_moves = self.transaction_model.pallet_moves
            return True,  f"Successfully Imported Transaction Prime"
        elif result.status == ImportFileStatus.INVALID:
            return False, result.error_message
        elif result.status == ImportFileStatus.SYSTEM_ERROR:
            return False, result.error_message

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

    def get_filter_options(self) -> tuple[list, list]:
        """Lấy danh sách ngày và danh sách nhân viên duy nhất từ df_pallet_moves."""
        df_moves = self.state.get("df_pallet_moves")
        if df_moves is None or df_moves.empty:
            return [], []

        dates = sorted(df_moves['work_date'].dropna().unique().tolist())
        # Tạo nhãn hiển thị dạng "BID014 - TRANG, VU VAN" cho dễ tìm
        users_df = df_moves[['user', 'full_name']].dropna().drop_duplicates()
        user_options = sorted((users_df['user'] + " - " + users_df['full_name']).tolist())
        return dates, user_options

    def _filter_pallet_moves(self, date_range: tuple = None, selected_users: list = None) -> pd.DataFrame:
        """Hàm phụ trợ lọc df_pallet_moves theo điều kiện người dùng chọn."""
        df_moves = self.state.get("df_pallet_moves")
        if df_moves is None or df_moves.empty:
            return pd.DataFrame()

        df_filtered = df_moves

        # Lọc theo khoảng ngày (start_date, end_date)
        if date_range and len(date_range) == 2:
            start_date, end_date = date_range
            df_filtered = df_filtered[
                (df_filtered['work_date'] >= start_date) & 
                (df_filtered['work_date'] <= end_date)
            ]

        # Lọc theo danh sách nhân viên đã chọn (tách lấy mã user đứng trước dấu " - ")
        if selected_users:
            user_codes = [u.split(" - ")[0] for u in selected_users]
            df_filtered = df_filtered[df_filtered['user'].isin(user_codes)]

        return df_filtered
