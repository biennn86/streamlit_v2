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
    FORKLIFT_POSITIONS = {"Reach Truck", "Longfork", "Forklift"}
    def __init__(self, transaction_model: TransactionModel):
        super().__init__()
        self.transaction_model = transaction_model

    def get_default_state(self) -> Dict:
        """Giá trị mặc định cho BinToBin state"""
        return {
            AppConfig.StateKeys.INV_BTB: None,
            AppConfig.StateKeys.DEMAND_DATA: {},
        }

    # def get_warehouse_staff_data(self) -> tuple[pd.DataFrame, pd.DataFrame]:
    #     """Trả về (Danh mục nhân sự kho đã lưu, Danh sách user mới trong file CSV chưa có trong danh mục)."""
    #     df_saved = self.transaction_model.load_warehouse_staff()
    #     df_imported = getattr(self.transaction_model, "last_imported_users", pd.DataFrame(columns=["user_id", "user_name"]))

    #     if df_imported.empty:
    #         return df_saved, pd.DataFrame(columns=["user_id", "user_name"])

    #     saved_ids = set(df_saved["user_id"]) if not df_saved.empty else set()
    #     df_unmapped = df_imported[~df_imported["user_id"].isin(saved_ids)].copy()
    #     return df_saved, df_unmapped
    
    def get_warehouse_staff_data(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Trả về (Danh mục nhân sự kho đã lưu, Danh sách user mới trong file CSV chưa có trong danh mục)."""
        df_saved = self.transaction_model.load_warehouse_staff()
        
        df_imported = self.state.get("imported_users", pd.DataFrame(columns=["user_id", "user_name"]))

        if df_imported is None or df_imported.empty:
            return df_saved, pd.DataFrame(columns=["user_id", "user_name"])

        # Chuẩn hóa chữ hoa & xóa khoảng trắng ở user_id trước khi đối chiếu
        df_imported = df_imported.copy()
        df_imported["user_id"] = df_imported["user_id"].astype(str).str.strip().str.upper()

        saved_ids = set(df_saved["user_id"].str.strip().str.upper()) if not df_saved.empty else set()
        df_unmapped = df_imported[~df_imported["user_id"].isin(saved_ids)].drop_duplicates(subset=["user_id"]).reset_index(drop=True)
        return df_saved, df_unmapped

    # def update_warehouse_staff(self, df_edited: pd.DataFrame) -> tuple[bool, str]:
    #     """Lưu danh mục nhân sự mới và tự động lọc lại dữ liệu đang mở (nếu có)."""
    #     is_ok, msg = self.transaction_model.save_warehouse_staff(df_edited)
    #     if is_ok:
    #         # Nếu đang có dữ liệu giao dịch mở sẵn trong state -> lọc lại theo danh sách nhân sự mới
    #         df_current = self.state.get("df_direct_moves")
    #         if df_current is not None and not df_current.empty and not df_edited.empty:
    #             valid_ids = set(df_edited["user_id"].str.strip().str.upper())
    #             df_re_filtered = df_current[df_current["user_id"].isin(valid_ids)].copy()
    #             if not df_re_filtered.empty:
    #                 staff_map = df_edited.drop_duplicates("user_id").set_index("user_id")
    #                 df_re_filtered["user_name"] = df_re_filtered["user_id"].map(staff_map["user_name"]).fillna(df_re_filtered["user_name"])
    #                 df_re_filtered["work_position"] = df_re_filtered["user_id"].map(staff_map["work_position"]).fillna("Nhân viên Kho")
    #                 self.state["df_direct_moves"] = df_re_filtered
    #                 self.state["full_wms_reports"] = self.transaction_model.build_full_wms_reports(df_re_filtered)
    #     return is_ok, msg

    def update_warehouse_staff(self, df_edited: pd.DataFrame) -> tuple[bool, str]:
        """Lưu danh mục nhân sự mới (hỗ trợ thêm, sửa, xóa) và cập nhật lại báo cáo đang mở."""
        # Nếu bảng có cột checkbox 'xoa' -> lọc bỏ những dòng được đánh dấu xóa
        if "xoa" in df_edited.columns:
            df_edited = df_edited[df_edited["xoa"] != True].drop(columns=["xoa"])

        is_ok, msg = self.transaction_model.save_warehouse_staff(df_edited)
        if is_ok:
            # Đọc lại danh sách chuẩn từ file Parquet vừa lưu
            df_latest_staff = self.transaction_model.load_warehouse_staff()
            df_current = self.state.get("df_direct_moves")

            if df_current is not None and not df_current.empty:
                if not df_latest_staff.empty:
                    valid_ids = set(df_latest_staff["user_id"])
                    df_re_filtered = df_current[df_current["user_id"].isin(valid_ids)].copy()
                    
                    staff_map = df_latest_staff.set_index("user_id")
                    df_re_filtered["user_name"] = df_re_filtered["user_id"].map(staff_map["user_name"]).fillna(df_re_filtered["user_name"])
                    df_re_filtered["work_position"] = df_re_filtered["user_id"].map(staff_map["work_position"]).fillna("Nhân viên Kho")
                    
                    self.state["df_direct_moves"] = df_re_filtered
                    self.state["full_wms_reports"] = self.transaction_model.build_full_wms_reports(df_re_filtered)
                else:
                    # Nếu xóa sạch danh sách nhân sự -> reset bộ lọc
                    self.state["selected_users"] = []

            self.state["excel_ready_bytes"] = None
        return is_ok, msg
    
    def import_transactions(self, uploadfiles)-> Tuple[bool, str]:
        """Đọc, làm sạch dữ liệu CSV và lưu kết quả chuẩn hóa vào state."""
        result = self.transaction_model.read_files_transaction_csv(uploadfiles)

        if result.status == ImportFileStatus.SUCCESS:
            #Trả status file_import về False. Để không chạy vào phương thức import trong view nữa
            self.state.set(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
            # Lưu cả dữ liệu chi tiết đã clean và bảng pallet_moves vào state
            self.state[AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME] = result.data

            # LƯU DANH SÁCH USER VỪA ĐỌC VÀO STATE ĐỂ KHÔNG BỊ MẤT KHI STREAMLIT RERUN
            imported_users = getattr(self.transaction_model, "last_imported_users", pd.DataFrame())
            if imported_users.empty and not result.data.empty:
                imported_users = result.data[["user_id", "user_name"]].drop_duplicates().reset_index(drop=True)
            self.state["imported_users"] = imported_users

            # Tính sẵn bộ 6 báo cáo toàn bộ dữ liệu
            self.state["full_wms_reports"] = self.transaction_model.build_full_wms_reports(result.data)
            self.state["excel_ready_bytes"] = None

            # Reset lại bộ lọc cũ khi nạp bộ file mới
            self.state["selected_date_range"] = None
            self.state["selected_users"] = []

            return True,  f"Import và phân tích thành công {len(result.data):,} giao dịch!"
        elif result.status == ImportFileStatus.INVALID:
            return False, result.error_message
        elif result.status == ImportFileStatus.SYSTEM_ERROR:
            return False, result.error_message

    def get_filter_options(self) -> tuple[list, list]:
        """Trả về (Danh sách ngày, Danh sách nhân viên, Danh sách vị trí làm việc)."""
        df = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
        if df is None or df.empty or "shift_date" not in df.columns:
            return [], [], []

        dates = sorted(pd.to_datetime(df["shift_date"]).dt.date.unique().tolist())
        users_df = df[["user_id", "user_name"]].dropna().drop_duplicates()
        user_options = sorted((users_df["user_id"] + " - " + users_df["user_name"]).tolist())
        
        pos_options = sorted(df["work_position"].dropna().unique().tolist()) if "work_position" in df.columns else []
        return dates, user_options, pos_options

    def _filter_direct_moves(self, date_range: tuple = None, selected_users: list = None, selected_positions: list = None) -> pd.DataFrame:
        """Hàm phụ trợ lọc lọc bảng dữ liệu sạch df_direct_moves theo ngày và nhân viên."""

        df = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())

        if df is None or df.empty:
            return pd.DataFrame()

        df_filtered = df

        # Lọc theo khoảng ngày (start_date, end_date)
        if date_range and len(date_range) == 2:
            start_str, end_str = str(date_range[0]), str(date_range[1])
            df_filtered = df_filtered[
                (df_filtered["shift_date"] >= start_str) & (df_filtered["shift_date"] <= end_str)
            ]

        if selected_positions and "work_position" in df_filtered.columns:
            df_filtered = df_filtered[df_filtered["work_position"].isin(selected_positions)]

        if selected_users:
            user_codes = [u.split(" - ")[0] for u in selected_users]
            df_filtered = df_filtered[df_filtered["user_id"].isin(user_codes)]

        return df_filtered

    # def get_filtered_wms_reports(
    #     self, 
    #     date_range: tuple = None, 
    #     selected_users: list = None,
    #     selected_positions: list = None
    # ) -> tuple[bool, dict[str, pd.DataFrame], dict, str]:
        
    #     """Trả về bộ 6 báo cáo và 4 chỉ số tổng quan khớp với bộ lọc hiện tại."""
    #     # ransactionController lại gọi hàm build_full_wms_reports(df_filtered) để gom nhóm chuyến xe (df_trips) và
    #     # tính lại 11 bảng từ con số 0 trên hàng trăm nghìn dòng giao dịch gốc (df_direct_moves), thay vì lọc trực tiếp trên các bảng báo cáo đã tính sẵn
    #     df_raw_clean = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())

    #     if df_raw_clean is None or df_raw_clean.empty:
    #         return False, {}, {}, "Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước."

    #     # Kiểm tra xem người dùng có đang lọc thu hẹp dữ liệu không
    #     dates, _, _ = self.get_filter_options()
    #     is_full_range = not date_range or (len(date_range) == 2 and date_range[0] == min(dates) and date_range[1] == max(dates))
        
    #     if is_full_range and not selected_users and not selected_positions and "full_wms_reports" in self.state:
    #         reports = self.state["full_wms_reports"]
    #     else:
    #         df_filtered = self._filter_direct_moves(date_range, selected_users, selected_positions)
    #         if df_filtered.empty:
    #             return False, {}, {}, "Không có dữ liệu phù hợp với điều kiện lọc hiện tại."
    #         reports = self.transaction_model.build_full_wms_reports(df_filtered)

    #     rpt_staff = reports.get("2_KPI_Nhan_Vien", pd.DataFrame())
    #     if rpt_staff.empty:
    #         summary = {"total_trips": 0, "total_pallets": 0, "forklift_pl_hr": 0.0, "tally_pl_hr": 0.0, "active_users": 0}
    #     else:
    #         # Tách riêng tính năng suất Xe nâng vs Tally để không bị nhiễu
    #         df_fl = rpt_staff[rpt_staff["vi_tri"].isin(self.FORKLIFT_POSITIONS)]
    #         fl_hr = float(df_fl["tong_gio_hien_dien"].sum())
    #         forklift_pl_hr = round(df_fl["tong_so_pallet"].sum() / fl_hr, 1) if fl_hr > 0 else 0.0

    #         df_tally = rpt_staff[rpt_staff["vi_tri"].str.startswith("Tally", na=False)]
    #         tl_hr = float(df_tally["tong_gio_hien_dien"].sum())
    #         tally_pl_hr = round(df_tally["tong_so_pallet"].sum() / tl_hr, 1) if tl_hr > 0 else 0.0

    #         summary = {
    #             "total_trips": int(rpt_staff["tong_so_chuyen_xe"].sum()),
    #             "total_pallets": int(rpt_staff["tong_so_pallet"].sum()),
    #             "forklift_pl_hr": forklift_pl_hr,
    #             "tally_pl_hr": tally_pl_hr,
    #             "active_users": int(rpt_staff["user_id"].nunique())
    #         }

    #     return True, reports, summary, "Tải báo cáo thành công."

    def get_filtered_wms_reports(
        self, 
        date_range: tuple = None, 
        selected_users: list = None,
        selected_positions: list = None
    ) -> tuple[bool, dict[str, pd.DataFrame], dict, str]:
        
        df_raw_clean = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
        if df_raw_clean is None or df_raw_clean.empty:
            return False, {}, {}, "Chưa có dữ liệu giao dịch. Vui lòng tải lên file CSV trước."

        # 1. Luôn dùng bộ báo cáo đã cache sẵn từ lúc Import (tốc độ 0 giây)
        base_reports = self.state.get("full_wms_reports")
        if not base_reports:
            base_reports = self.transaction_model.build_full_wms_reports(df_raw_clean)
            self.state["full_wms_reports"] = base_reports

        dates, _, _ = self.get_filter_options()
        is_full_range = not date_range or (len(date_range) == 2 and date_range[0] == min(dates) and date_range[1] == max(dates))

        # Nếu chọn tất cả -> Trả về ngay không cần lọc
        if is_full_range and not selected_users and not selected_positions:
            reports = base_reports
        else:
            # 2. LỌC NHANH TRỰC TIẾP TRÊN BẢNG ĐÃ TÍNH SẴN (Không tính lại từ df_raw_clean!)
            start_str = str(date_range[0]) if (date_range and len(date_range) == 2) else None
            end_str = str(date_range[1]) if (date_range and len(date_range) == 2) else None
            user_codes = [u.split(" - ")[0] for u in selected_users] if selected_users else None

            def quick_filter(df_in: pd.DataFrame, pos_col: str = None) -> pd.DataFrame:
                if df_in is None or df_in.empty:
                    return pd.DataFrame()
                res = df_in
                if start_str and end_str and "shift_date" in res.columns:
                    res = res[(res["shift_date"] >= start_str) & (res["shift_date"] <= end_str)]
                if pos_col and selected_positions and pos_col in res.columns:
                    res = res[res[pos_col].isin(selected_positions)]
                if user_codes and "user_id" in res.columns:
                    res = res[res["user_id"].isin(user_codes)]
                return res

            rpt_staff_f = quick_filter(base_reports["2_KPI_Nhan_Vien"], pos_col="vi_tri")
            if rpt_staff_f.empty:
                return False, {}, {}, "Không có dữ liệu phù hợp với điều kiện lọc hiện tại."

            reports = {
                "1_Tong_Hop_Theo_Ca": quick_filter(base_reports["1_Tong_Hop_Theo_Ca"]),
                "2_KPI_Nhan_Vien": rpt_staff_f,
                "2A_KPI_Doi_Xe_Nang": quick_filter(base_reports["2A_KPI_Doi_Xe_Nang"], pos_col="vi_tri"),
                "2B_KPI_Tally_Van_Phong": quick_filter(base_reports["2B_KPI_Tally_Van_Phong"], pos_col="vi_tri"),
                "3_Nhip_Do_Theo_Gio": base_reports["3_Nhip_Do_Theo_Gio"],
                "4_Luong_Khu_Vuc": base_reports["4_Luong_Khu_Vuc"],
                "5_Hang_Loi_Problem": quick_filter(base_reports["5_Hang_Loi_Problem"]),
                "6_Chi_Tiet_Chuyen_Xe": quick_filter(base_reports["6_Chi_Tiet_Chuyen_Xe"]),
                "7_Chi_Tiet_Giao_Dich": quick_filter(base_reports["7_Chi_Tiet_Giao_Dich"]),
                "8_Phan_Tich_OT_Hieu_Suat": quick_filter(base_reports["8_Phan_Tich_OT_Hieu_Suat"]),
                "9_Tong_Hop_Theo_Vi_Tri": quick_filter(base_reports["9_Tong_Hop_Theo_Vi_Tri"], pos_col="vi_tri"),
            }

        # 3. Tính nhanh 5 thẻ metric từ bảng rpt_staff đã lọc
        rpt_staff = reports["2_KPI_Nhan_Vien"]
        df_fl = rpt_staff[rpt_staff["vi_tri"].isin(self.FORKLIFT_POSITIONS)] if "vi_tri" in rpt_staff.columns else pd.DataFrame()
        fl_hr = float(df_fl["tong_gio_hien_dien"].sum()) if not df_fl.empty else 0.0
        forklift_pl_hr = round(df_fl["tong_so_pallet"].sum() / fl_hr, 1) if fl_hr > 0 else 0.0

        df_tally = rpt_staff[rpt_staff["vi_tri"].str.startswith("Tally", na=False)] if "vi_tri" in rpt_staff.columns else pd.DataFrame()
        tl_hr = float(df_tally["tong_gio_hien_dien"].sum()) if not df_tally.empty else 0.0
        tally_pl_hr = round(df_tally["tong_so_pallet"].sum() / tl_hr, 1) if tl_hr > 0 else 0.0

        summary = {
            "total_trips": int(rpt_staff["tong_so_chuyen_xe"].sum()),
            "total_pallets": int(rpt_staff["tong_so_pallet"].sum()),
            "forklift_pl_hr": forklift_pl_hr,
            "tally_pl_hr": tally_pl_hr,
            "active_users": int(rpt_staff["user_id"].nunique())
        }

        return True, reports, summary, "Tải báo cáo thành công."

    def get_excel_download_bytes(self, reports_dict: dict[str, pd.DataFrame]) -> bytes:
        """Tạo luồng file Excel 6 sheet để tải về."""
        if not reports_dict:
            return b""
        return self.transaction_model.export_reports_to_excel_bytes(reports_dict)

    # Hàm phân tích tự động (Rule-based Insight) đối chiếu 4 yếu tố cốt lõi: Biến động sản lượng, Hệ số ghép pallet/chuyến, Thời gian chết (>15p) và Cơ cấu nhân sự / Giờ OT
    def analyze_daily_variance(self, row_a: pd.Series, row_b: pd.Series) -> dict:
        """Tự động phân tích nguyên nhân chênh lệch giờ công & OT giữa Ngày A và Ngày B."""
        day_a, day_b = row_a["shift_date"], row_b["shift_date"]
        
        vol_a, vol_b = row_a["tong_pallet"], row_b["tong_pallet"]
        pct_vol = ((vol_b - vol_a) / vol_a * 100) if vol_a > 0 else 0

        staff_diff = int(row_b["tong_nhan_su"] - row_a["tong_nhan_su"])
        hours_diff = row_b["tong_gio_cong"] - row_a["tong_gio_cong"]
        ot_diff = row_b["tong_gio_ot"] - row_a["tong_gio_ot"]
        eff_diff = row_b["gio_cong_tren_100_pl"] - row_a["gio_cong_tren_100_pl"]
        
        # Các chỉ số nguyên nhân
        pl_per_trip_diff = row_b["tb_pallet_moi_chuyen"] - row_a["tb_pallet_moi_chuyen"]
        dead_time_diff = row_b["tong_phut_loss_15p"] - row_a["tong_phut_loss_15p"]
        late_early_diff = row_b["tong_phut_tre_som"] - row_a["tong_phut_tre_som"]

        reasons = []

        # 1. Đánh giá tổng quan hiệu quả sử dụng giờ công
        if eff_diff > 0.2:
            status = "warning"
            headline = f"⚠️ Hiệu suất giảm: Ngày {day_b} tốn nhiều hơn {eff_diff:+.2f} giờ công để xử lý mỗi 100 Pallet (OT thay đổi {ot_diff:+.1f}h)."
        elif eff_diff < -0.2:
            status = "success"
            headline = f"✅ Hiệu suất cải thiện: Ngày {day_b} tiết kiệm được {abs(eff_diff):.2f} giờ công cho mỗi 100 Pallet."
        else:
            status = "info"
            headline = f"ℹ️ Hiệu suất ổn định: Định mức giờ công/100 Pallet giữa {day_b} và {day_a} tương đương nhau ({eff_diff:+.2f}h)."

        # 2. Bóc tách từng nguyên nhân cụ thể
        if abs(pct_vol) <= 10 and (ot_diff > 2 or hours_diff > 4):
            reasons.append(f"**Cùng mức sản lượng ({pct_vol:+.1f}%) nhưng tốn thêm nguồn lực**: Tổng giờ công tăng **{hours_diff:+.1f}h** (trong đó OT tăng **{ot_diff:+.1f}h**).")
        elif pct_vol > 10:
            reasons.append(f"**Sản lượng tăng mạnh ({pct_vol:+.1f}%, {int(vol_b - vol_a):+,} PL)**: Kéo theo nhu cầu huy động thêm **{staff_diff:+d} nhân sự** và **{ot_diff:+.1f}h OT**.")

        if pl_per_trip_diff <= -0.15:
            reasons.append(f"**Giảm khả năng ghép chuyến**: Trung bình mỗi chuyến xe chỉ chở **{row_b['tb_pallet_moi_chuyen']:.2f} PL** (giảm **{abs(pl_per_trip_diff):.2f} PL/chuyến** so với {day_a}), khiến xe phải chạy nhiều chuyến hơn.")
        elif pl_per_trip_diff >= 0.15:
            reasons.append(f"**Tối ưu ghép chuyến tốt**: Trung bình đạt **{row_b['tb_pallet_moi_chuyen']:.2f} PL/chuyến** (tăng **+{pl_per_trip_diff:.2f} PL/chuyến**), giúp giảm số lượt chạy xe.")

        if dead_time_diff >= 30:
            reasons.append(f"**Thời gian loss (>15p) tăng vọt**: Tổng thời gian chờ giữa các chuyến tăng **+{dead_time_diff:.0f} phút** (đạt {row_b['tong_phut_loss_15p']:.0f} phút) — dấu hiệu hàng dồn cục bộ đầu/cuối ca phải giải phóng bằng OT.")

        if staff_diff < 0 and ot_diff > 2:
            reasons.append(f"**Thiếu hụt quân số đầu ca**: Giảm **{abs(staff_diff)} người** so với {day_a}, buộc nhân sự đi làm phải tăng ca (**{ot_diff:+.1f}h OT**) để gánh sản lượng.")

        if late_early_diff >= 30:
            reasons.append(f"**Kỷ luật giờ giấc giảm**: Tổng thời gian vào trễ / nghỉ sớm tăng **+{late_early_diff:.0f} phút** so với ngày chuẩn.")

        if not reasons:
            reasons.append("Các chỉ số vận hành (ghép chuyến, thời gian loss, quân số) đều duy trì ở mức cân bằng so với ngày chuẩn.")

        return {
            "status": status,
            "headline": headline,
            "reasons": reasons
        }

######################################################################################################################
# DÙNG CHO VERSION ĐẦU TIÊN CÓ 2 TAB. TRANSACTION VÀ TRANSACTION DETAIL
    # def get_kpi_by_user(self, date_range: tuple = None, selected_users: list = None) -> tuple[bool, pd.DataFrame, str]:
    #     df_filtered = self._filter_pallet_moves(date_range, selected_users)
    #     if df_filtered.empty:
    #         return False, pd.DataFrame(), "Không có dữ liệu phù hợp với bộ lọc hiện tại."

    #     result = self.transaction_model.report_kpi_by_user(df_filtered)
    #     if result.status == ImportFileStatus.SUCCESS:
    #         return True, result.data, "Tải báo cáo thành công."
    #     return False, pd.DataFrame(), result.error_message

    # def get_kpi_by_user_date(self, date_range: tuple = None, selected_users: list = None) -> tuple[bool, pd.DataFrame, str]:
    #     df_filtered = self._filter_pallet_moves(date_range, selected_users)
    #     if df_filtered.empty:
    #         return False, pd.DataFrame(), "Không có dữ liệu phù hợp với bộ lọc hiện tại."

    #     result = self.transaction_model.report_kpi_by_user_date(df_filtered)
    #     if result.status == ImportFileStatus.SUCCESS:
    #         return True, result.data, "Tải báo cáo thành công."
    #     return False, pd.DataFrame(), result.error_message

    # def get_kpi_summary(self, date_range: tuple = None, selected_users: list = None) -> dict:
    #     """Tính các chỉ số tổng quan cho 4 thẻ st.metric."""
    #     df_filtered = self._filter_pallet_moves(date_range, selected_users)
        
    #     if df_filtered.empty:
    #         return {
    #             "total_pallets": 0,
    #             "total_quantity": 0.0,
    #             "avg_duration_sec": 0.0,
    #             "active_users": 0
    #         }

    #     return {
    #         "total_pallets": int(len(df_filtered)),
    #         "total_quantity": float(df_filtered["total_qty"].sum()),
    #         "avg_duration_sec": round(float(df_filtered["move_duration"].mean()), 1),
    #         "active_users": int(df_filtered["user_id"].nunique())
    #     }

    # def get_transaction_detail(
    #     self, 
    #     date_range: tuple = None, 
    #     selected_users: list = None,
    #     search_keyword: str = ""
    # ) -> tuple[bool, pd.DataFrame, str]:
        
    #     """Lấy bảng transaction_prime đã làm sạch, có hỗ trợ lọc ngày, nhân viên và tìm kiếm nhanh."""
    #     df_detail = self.state.get(AppConfig.StateKeys.DF_DITECT_MOVES_TRANS_PRIME, pd.DataFrame())
    #     if df_detail is None or df_detail.empty:
    #         return False, pd.DataFrame(), "Chưa có dữ liệu chi tiết giao dịch."

    #     df_filtered = df_detail

    #     # 1. Lọc theo khoảng ngày
    #     if date_range and len(date_range) == 2:
    #         start_str = str(date_range[0])
    #         end_str = str(date_range[1])
    #         df_filtered = df_filtered[
    #             (df_filtered["shift_date"] >= start_str) &
    #             (df_filtered["shift_date"] <= end_str)
    #         ]

    #     # 2. Lọc theo nhân viên
    #     if selected_users:
    #         user_codes = [u.split(" - ")[0] for u in selected_users]
    #         df_filtered = df_filtered[df_filtered["user_id"].isin(user_codes)]

    #     # 3. Tìm kiếm nhanh theo LPN, Item hoặc Vị trí (nếu người dùng nhập từ khóa)
    #     if search_keyword and search_keyword.strip():
    #         kw = search_keyword.strip().lower()
    #         mask = (
    #             df_filtered["lpn"].astype(str).str.lower().str.contains(kw, na=False) |
    #             df_filtered["item"].astype(str).str.lower().str.contains(kw, na=False) |
    #             df_filtered["real_src_loc"].astype(str).str.lower().str.contains(kw, na=False) |
    #             df_filtered["real_dest_loc"].astype(str).str.lower().str.contains(kw, na=False)
    #         )
    #         df_filtered = df_filtered[mask]

    #     if df_filtered.empty:
    #         return False, pd.DataFrame(), "Không tìm thấy dòng giao dịch nào khớp với điều kiện lọc."

    #     return True, df_filtered, f"Tìm thấy {len(df_filtered):,} giao dịch."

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

