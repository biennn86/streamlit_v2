import logging
from typing import List, Tuple, Dict, Any, Optional, ClassVar
import csv
import io
import os
import re
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pv

from config.settings import AppConfig
from utils.constants import ValidateFile, Pattern, Columns, VNL_CAT, ImportFileStatus
from models.inventory_model import InventoryModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TransactionResult:
    # Class trả về kết quả xử lý của Model cho Controller sử dụng
    def __init__(self, status: ImportFileStatus, data = None, error_message=None):
        self.status = status  
        self.data = data                
        self.error_message = error_message

class TransactionModel:
    STAFF_PARQUET_PATH_ON_DISK: ClassVar[str] = "D:/P&G/dashboard/my_database/warehouse_staff.parquet"  # Đường dẫn lưu danh mục nhân sự kho
    STAFF_PARQUET_PATH_ON_SOURCE: ClassVar[str] = "database/warehouse_staff.parquet"
    STAFF_PARQUET_PATH: ClassVar[str] = "database/warehouse_staff.parquet"
    SHIFTS_CONFIG = [
        ("Ca 1 (6h-14h)",      6.0, 14.0),
        ("Ca 1.12 (6h-18h)",   6.0, 18.0),
        ("Ca 1.16 (6h-22h)",   6.0, 22.0),
        ("Ca Mid (10h-18h)",  10.0, 18.0), # ("Ca HC1 (7h-16h30)",  7.0, 16.5),
        ("Ca HC (8h-17h)",    8.0, 17.0),
        ("Ca 2 (14h-22h)",    14.0, 22.0),
        ("Ca 2.16 (14h-6h)",  14.0, 30.0),
        ("Ca 2.12 (18h-6h)",  18.0, 30.0),
        ("Ca 3 (22h-6h)",     22.0, 30.0),
    ]
    # Định mức năng suất chuẩn (Pallet/giờ) cho từng vị trí (bạn có thể tùy chỉnh con số thực tế tại kho)
    POSITION_KPI_TARGETS = {
        "Reach Truck": 25.0,
        "Longfork": 30.0,
        "Forklift": 12.0,
        "Tally Inbound": 30.0,
        "Tally Outbound": 25.0,
        "Data Inbound": 15.0,
        "Data Outbound": 15.0,
        "Leader": 10.0,
        "Supervisor": 5.0,
        "Nhân viên Kho": 20.0
    }
    FORKLIFT_GROUP = {"Reach Truck", "Longfork", "Forklift"}
    def __init__(self, inventory: InventoryModel):
        self.inventory_model = inventory
        self.pallet_moves = None

    def get_master_location(self) -> pd.DataFrame:
        location = self.inventory_model.get_location()
        return location

    def load_warehouse_staff(self) -> pd.DataFrame:
        """Đọc danh sách nhân sự kho từ file Parquet (tạo bảng rỗng chuẩn cột nếu chưa có)."""
        cols = ["user_id", "user_name", "work_position"]
        try:
            #Lấy path trên máy nếu chạy local, lấy trong file nguồn nếu chạy streamlit could
            if os.path.exists(self.STAFF_PARQUET_PATH_ON_DISK):
                self.PATH_PARQUET_STAFF = self.STAFF_PARQUET_PATH_ON_DISK
            else:
                self.PATH_PARQUET_STAFF = self.STAFF_PARQUET_PATH_ON_SOURCE
            
            df_staff = pd.read_parquet(self.PATH_PARQUET_STAFF, engine="pyarrow")
            for c in cols:
                if c not in df_staff.columns:
                    df_staff[c] = ""
            return df_staff[cols].astype(str)
        except Exception:
            return pd.DataFrame(columns=cols)

    def save_warehouse_staff(self, df_staff: pd.DataFrame) -> tuple[bool, str]:
        """Chuẩn hóa và lưu danh sách nhân sự kho xuống file Parquet."""
        try:
            os.makedirs(os.path.dirname(self.STAFF_PARQUET_PATH), exist_ok=True)
            df_clean = df_staff[["user_id", "user_name", "work_position"]].copy()
            
            # Dọn khoảng trắng, viết hoa mã user_id và loại bỏ dòng trống / trùng mã
            df_clean["user_id"] = df_clean["user_id"].fillna("").str.strip().str.upper()
            df_clean["user_name"] = df_clean["user_name"].fillna("").str.strip()
            df_clean["work_position"] = df_clean["work_position"].fillna("Nhân viên Kho").str.strip()
            
            df_clean = df_clean[df_clean["user_id"] != ""].drop_duplicates(subset=["user_id"], keep="last").reset_index(drop=True)
            df_clean.to_parquet(self.STAFF_PARQUET_PATH, engine="pyarrow", index=False)
            return True, f"Đã lưu thành công {len(df_clean)} nhân sự kho vào {self.STAFF_PARQUET_PATH}!"
        except Exception as e:
            return False, f"Lỗi khi lưu file nhân sự: {str(e)}"
    
    @staticmethod
    def _split_two_lines(series: pd.Series) -> tuple[pd.Series, pd.Series]:
        parts = series.fillna("").str.partition("\n")
        return parts[0].str.strip(), parts[2].str.strip()

    def read_file_transaction_csv(self, linkfile_trans_csv) -> pd.DataFrame:
        try:
            if hasattr(linkfile_trans_csv, "seek"):
                linkfile_trans_csv.seek(0)

            if isinstance(linkfile_trans_csv, bytes):
                raw_bytes = linkfile_trans_csv
            elif hasattr(linkfile_trans_csv, "getvalue"):
                raw_bytes = linkfile_trans_csv.getvalue()
            elif hasattr(linkfile_trans_csv, "read"):
                raw_bytes = linkfile_trans_csv.read()
            else:
                with open(linkfile_trans_csv, "rb") as f:
                    raw_bytes = f.read()

            if not raw_bytes or not raw_bytes.strip():
                raise ValueError("File CSV bị rỗng (0 dữ liệu).")

            if raw_bytes.count(b'"') % 2 != 0:
                last_newline = raw_bytes.rfind(b'\n')
                while last_newline > 0 and raw_bytes[:last_newline].count(b'"') % 2 != 0:
                    last_newline = raw_bytes.rfind(b'\n', 0, last_newline)
                if last_newline > 0:
                    raw_bytes = raw_bytes[:last_newline]

            text_stream = io.TextIOWrapper(io.BytesIO(raw_bytes), encoding='utf-8-sig', errors='replace', newline='')
            try:
                raw_header = next(csv.reader(text_stream))
            except StopIteration:
                raise ValueError("File không có dòng tiêu đề (header) hợp lệ.")
            finally:
                text_stream.detach()

            col_map = {re.sub(r'\s+', '_', c.strip().lower()): c for c in raw_header}

            needed = [
                'transaction_date_user', 'item', 'quantity', 'move_uom',
                'lpn_destination_lpn', 'activity_operation',
                'source_location_destination_location', 'warehouse', 'move_reference',
                'device', 'source_area_destination_area'
            ]

            missing = [c for c in needed if c not in col_map]
            if missing:
                raise ValueError(f"Thiếu các cột bắt buộc: {', '.join(missing)}")

            explicit_types = {
                col_map['transaction_date_user']: pa.string(),
                col_map['item']: pa.string(),
                col_map['quantity']: pa.float64(),
                col_map['move_uom']: pa.string(),
                col_map['lpn_destination_lpn']: pa.string(),
                col_map['activity_operation']: pa.string(),
                col_map['source_location_destination_location']: pa.string(),
                col_map['warehouse']: pa.string(),
                col_map['move_reference']: pa.string(),
                col_map['device']: pa.string(),
                col_map['source_area_destination_area']: pa.string(),
            }

            parse_options = pv.ParseOptions(newlines_in_values=True)
            convert_options = pv.ConvertOptions(
                include_columns=[col_map[c] for c in needed],
                column_types=explicit_types,
                strings_can_be_null=True
            )

            arrow_table = pv.read_csv(
                io.BytesIO(raw_bytes),
                parse_options=parse_options,
                convert_options=convert_options
            )
            df_raw = arrow_table.to_pandas()
            df_raw.columns = [re.sub(r'\s+', '_', c.strip().lower()) for c in df_raw.columns]
            return df_raw

        except Exception as e:
            raise ValueError(f"Lỗi đọc file transaction: {str(e)}")

    def read_files_transaction_csv(self, uploadfiles) -> TransactionResult:
        if not uploadfiles:
            return TransactionResult(status=ImportFileStatus.INVALID, error_message="Không có file nào được tải lên.")

        if not isinstance(uploadfiles, (list, tuple)):
            uploadfiles = [uploadfiles]

        list_result = []
        try:
            for file in uploadfiles:
                df_one_file = self.read_file_transaction_csv(file)
                list_result.append(df_one_file)

            df_raw_final = pd.concat(list_result, ignore_index=True)
            list_result.clear()

            df_final = self.clean_transaction_prime(df_raw_final)
            # self.build_pallet_moves(df_final, force_recompute=True)

            return TransactionResult(
                status=ImportFileStatus.SUCCESS,
                data=df_final
            )
        except (ValueError, pd.errors.ParserError) as val_error:
            return TransactionResult(
                status=ImportFileStatus.INVALID,
                error_message=f"Xử lý thất bại! Lý do: {str(val_error)}"
            )
        except Exception as e:
            return TransactionResult(
                status=ImportFileStatus.SYSTEM_ERROR,
                error_message=f"Lỗi hệ thống chưa xác định: {str(e)}"
            )

    def clean_transaction_prime(self, df_raw: pd.DataFrame) -> pd.DataFrame:
        df = pd.DataFrame()
        df["timestamp_str"], df["user_full"] = self._split_two_lines(df_raw["transaction_date_user"])
        df["activity"], df["operation"]      = self._split_two_lines(df_raw["activity_operation"])
        df["lpn"], _                         = self._split_two_lines(df_raw["lpn_destination_lpn"])
        df["src_loc"], df["dest_loc"]        = self._split_two_lines(df_raw["source_location_destination_location"])
        df["src_area"], df["dest_area"]      = self._split_two_lines(df_raw["source_area_destination_area"])

        df["item"]      = df_raw["item"].fillna("").str.strip()
        df["quantity"]  = pd.to_numeric(df_raw["quantity"], errors="coerce").fillna(0)
        df["uom"]       = df_raw["move_uom"].fillna("").str.strip()
        df["warehouse"] = df_raw["warehouse"].fillna("").str.strip()
        df["device"]    = df_raw["device"].fillna("").str.strip()
        df["move_reference"] = df_raw["move_reference"].fillna("").str.strip()
        del df_raw  # Giải phóng ngay RAM của bảng thô

        # Chuẩn hóa chữ thường + dấu _
        df["activity"]  = df["activity"].str.lower().str.strip().str.replace(r"[\s-]+", "_", regex=True)
        df["operation"] = df["operation"].str.lower().str.strip().str.replace(r"[\s-]+", "_", regex=True)

        df["timestamp"] = pd.to_datetime(df["timestamp_str"], format="%m/%d/%Y %I:%M:%S %p", errors="coerce")
        df = df.dropna(subset=["timestamp"]).drop(columns=["timestamp_str"])

        user_split = df["user_full"].str.partition(" ")
        df["user_id"]   = user_split[0].str.strip()
        df["user_name"] = user_split[2].str.strip().replace("", np.nan).fillna(df["user_id"])
        df = df.drop(columns=["user_full"])

        df["lpn"] = df["lpn"].str.strip('=" ')

        # Lọc bỏ user tự động & log hệ thống
        is_system_user = df["user_id"].str.startswith(("slDownload", "USR-"), na=False) | (df["user_id"] == "")
        
        exclude_activities = frozenset({
            "location_status_change", "location_override",
            "location_allocate_to_empty_clear_automatic", "location_allocate_to_empty_set_automatic",
            "inventory_status_change", "inventory_identifier_changed",
            "inventory_attribute_change", "inventory_delete",
            "item_footprint_uom_creation", "item_footprint_uom_removal",
            "lot_supplier_changed", "lot_date_changed",
            "change_item_lot", "create_item_lot",
            "work_order_started", "work_order_stopped",
            "transport_equipment/planned_inbound_order_changed",
            "transport_equipment_created", "transport_equipment_checked_in",
            "transport_equipment_closed", "transport_equipment_reopened",
            "transport_equipment_dispatched", "transport_equipment_moved",
            "master_receipt_close", "shipment_created",
            "shipment_changed", "shipment_line_created",
            "shipment_line_changed", "outbound_order_created",
            "outbound_order_line_created", "stop_assigned_to_load",
            "shipment_assigned_to_stop", "cancel_pick",
            "uc_workflow", "uc-workflow", "transport_equipment_loading",
            "identify", "identify_against_work_order",
            "identify_w/o_order", "logical_movement",
            "wqso_change_assigned_user", "wqso_change_priority",
            "reverse_receipt", "engagement_process_change", "work_suspended"
        })
        df_clean = df[~is_system_user & ~df["activity"].isin(exclude_activities)].copy()
        del df

        # Lưu danh sách user thô (đã bỏ system user) để gợi ý user mới ở Tab 9
        self.last_imported_users = df_clean[["user_id", "user_name"]].drop_duplicates().reset_index(drop=True)
        # Lọc chỉ giữ lại nhân viên thuộc danh mục Kho (nếu danh mục đã được thiết lập)
        df_wh_staff = self.load_warehouse_staff()
        if not df_wh_staff.empty:
            valid_wh_ids = set(df_wh_staff["user_id"])
            df_clean = df_clean[df_clean["user_id"].isin(valid_wh_ids)].copy()
            # Cập nhật lại tên chuẩn & gắn thêm vị trí làm việc từ danh mục
            staff_map = df_wh_staff.set_index("user_id")
            df_clean["user_name"] = df_clean["user_id"].map(staff_map["user_name"]).fillna(df_clean["user_name"])
            df_clean["work_position"] = df_clean["user_id"].map(staff_map["work_position"]).fillna("Nhân viên Kho")
        else:
            df_clean["work_position"] = "Chưa phân loại"

        # 2. Gộp cặp Pickup -> Deposit qua iPad bằng shift(-1)
        is_dest_ipad = (df_clean["dest_loc"] == df_clean["device"]) | (df_clean["dest_area"] == "RDTS")
        is_src_ipad  = (df_clean["src_loc"] == df_clean["device"]) | (df_clean["src_area"] == "RDTS")

        df_clean["step_type"] = np.select(
            [
                (~is_src_ipad) & is_dest_ipad,
                is_src_ipad & (~is_dest_ipad),
                is_src_ipad & is_dest_ipad
            ],
            ["pickup", "deposit", "ignore"],
            default="direct"
        )
        df_clean = df_clean[df_clean["step_type"] != "ignore"].copy()
        df_clean = df_clean.sort_values(["user_id", "lpn", "timestamp", "quantity"]).reset_index(drop=True)

        grp = df_clean.groupby(["user_id", "lpn"], sort=False)
        next_step      = grp["step_type"].shift(-1)
        next_dest_loc  = grp["dest_loc"].shift(-1)
        next_dest_area = grp["dest_area"].shift(-1)
        next_time      = grp["timestamp"].shift(-1)

        is_normal_move = (
            (df_clean["step_type"] == "pickup")
            & (next_step == "deposit")
            & ((next_time - df_clean["timestamp"]).dt.total_seconds() <= 7200)
        )
        is_direct_move = (df_clean["step_type"] == "direct")

        df_final = df_clean[is_normal_move | is_direct_move].copy()
        matched_mask = is_normal_move[df_final.index]

        df_final["real_src_loc"]   = df_final["src_loc"]
        df_final["real_src_area"]  = df_final["src_area"]
        df_final["real_dest_loc"]  = np.where(matched_mask, next_dest_loc[df_final.index], df_final["dest_loc"])
        df_final["real_dest_area"] = np.where(matched_mask, next_dest_area[df_final.index], df_final["dest_area"])
        df_final["pickup_time"]    = df_final["timestamp"]
        df_final["deposit_time"]   = pd.to_datetime(np.where(matched_mask, next_time[df_final.index], df_final["timestamp"]))
        df_final["duration_sec"]   = (df_final["deposit_time"] - df_final["pickup_time"]).dt.total_seconds()

        # 3. Tính ngày ca làm việc (lùi 6h) & phân nhóm nghiệp vụ (tắt regex để tăng tốc)
        df_final["shift_date"] = (df_final["deposit_time"] - pd.Timedelta(hours=6)).dt.strftime("%Y-%m-%d")
        df_final["hour"]       = df_final["deposit_time"].dt.hour

        conds = [
            df_final["activity"].str.contains("receiving", na=False, regex=False),
            df_final["real_dest_loc"].str.startswith("TRL", na=False),
            df_final["operation"].str.contains("supply_to_production", na=False, regex=False),
            df_final["activity"].str.contains("replenishment", na=False, regex=False),
            df_final["real_dest_loc"] == "PROBLEM"
        ]
        choices = [
            "1_nhap_hang_receiving",
            "4_xuat_hang_len_xe_loading",
            "3_cap_hang_san_xuat_prod_supply",
            "5_cham_hang_replenishment",
            "6_xu_ly_hang_loi_problem"
        ]
        df_final["task_group"] = np.select(conds, choices, default="2_cat_hang_va_di_chuyen_noi_bo")

        # Xóa bớt các cột đã tính toán xong, giảm dung lượng dataframe
        df_final.drop(columns=["src_loc", "dest_loc", "src_area", "dest_area", "timestamp", "step_type"], inplace=True)
        # Sắp xếp lại thứ tự các cột cho thuận mắt (bỏ các cột nháp không nằm trong danh sách)
        final_cols = [
            "shift_date", "hour", "pickup_time", "deposit_time", "duration_sec",
            "user_id", "user_name", "work_position",
            "lpn", "item", "quantity", "uom",
            "real_src_loc", "real_dest_loc", "real_src_area", "real_dest_area",
            "task_group", "activity", "operation", "warehouse", "device", "move_reference"
        ]
        df_final = df_final[final_cols]
        return df_final

    @staticmethod
    def _to_shift_hour(ts_series: pd.Series) -> np.ndarray:
        """Quy đổi giờ sang trục 6.0 -> 30.0 (sau 0h sáng cộng thêm 24h)."""
        # Không chính xác nếu ca 3 về muộn và ca 1 vào sớm
        h = ts_series.dt.hour + ts_series.dt.minute / 60.0 + ts_series.dt.second / 3600.0
        return np.where(h < 6.0, h + 24.0, h)

    def _detect_shift_and_discipline_old(self, df_staff: pd.DataFrame) -> pd.DataFrame:
        """Tự động nhận diện ca làm việc khớp nhất và tính phút đi trễ / về sớm."""
        start_h = self._to_shift_hour(df_staff["gio_quet_dau"])
        end_h   = self._to_shift_hour(df_staff["gio_quet_cuoi"])

        best_shift = np.full(len(df_staff), "", dtype=object)
        best_score = np.full(len(df_staff), np.inf)
        std_start  = np.zeros(len(df_staff))
        std_end    = np.zeros(len(df_staff))

        for name, s_h, e_h in self.SHIFTS_CONFIG:
            score = np.abs(start_h - s_h) * 1.2 + np.abs(end_h - e_h)
            mask = score < best_score
            best_score = np.where(mask, score, best_score)
            best_shift = np.where(mask, name, best_shift)
            std_start  = np.where(mask, s_h, std_start)
            std_end    = np.where(mask, e_h, std_end)

        df_staff["ca_lam_viec"]       = best_shift
        df_staff["phut_vao_viec_tre"] = np.maximum(0, (start_h - std_start) * 60.0).round(1)
        df_staff["phut_nghi_som"]     = np.maximum(0, (std_end - end_h) * 60.0).round(1)
        return df_staff

    def _detect_shift_and_discipline_old_2(self, df_staff: pd.DataFrame) -> pd.DataFrame:
        """Tự động nhận diện 9 ca làm việc (gồm cả ca 12h, 16h) và tính đi trễ / về sớm."""
        """
            Tính tổng thời lượng làm việc thực tế của nhân viên và neo theo giờ vào ca (start_h),
            vì toàn bộ các ca đêm đều bắt đầu trước 00:00 (14h, 18h, 22h) và kết thúc lúc 06:00 sáng hôm sau
        """
        # 1. Lấy giờ thực tế trong ngày (0.0 -> 24.0)
        s_raw = (df_staff["gio_quet_dau"].dt.hour 
                + df_staff["gio_quet_dau"].dt.minute / 60.0 
                + df_staff["gio_quet_dau"].dt.second / 3600.0).to_numpy()
        e_raw = (df_staff["gio_quet_cuoi"].dt.hour 
                + df_staff["gio_quet_cuoi"].dt.minute / 60.0 
                + df_staff["gio_quet_cuoi"].dt.second / 3600.0).to_numpy()

        # 2. Quy đổi end_h sang trục liên tục dựa trên mối quan hệ với s_raw:
        # Nếu giờ ra nhỏ hơn giờ vào (ví dụ vào 22:00, ra 06:03), nghĩa là đã bước sang ngày hôm sau -> cộng 24h
        start_h = s_raw
        end_h   = np.where(e_raw < s_raw, e_raw + 24.0, e_raw)

        # Xử lý ngoại lệ hiếm gặp: Nhân viên ca 1 vào rất sớm (vd 05:45) và về cực sớm (vd 05:55 trước 6h)
        # Lúc này cả s_raw và e_raw đều < 6.0 và s_raw <= e_raw -> giữ nguyên trục 0..24 là chuẩn.

        best_shift = np.full(len(df_staff), "", dtype=object)
        best_score = np.full(len(df_staff), np.inf)
        std_start  = np.zeros(len(df_staff))
        std_end    = np.zeros(len(df_staff))

        for name, s_h, e_h in self.SHIFTS_CONFIG:
            # Tính độ lệch giờ vào, giờ ra VÀ độ lệch tổng thời lượng ca
            diff_start = np.abs(start_h - s_h)
            diff_end   = np.abs(end_h - e_h)
            
            # Trọng số: ưu tiên giờ bắt đầu (1.2) + giờ kết thúc (1.0)
            score = diff_start * 1.2 + diff_end

            mask = score < best_score
            best_score = np.where(mask, score, best_score)
            best_shift = np.where(mask, name, best_shift)
            std_start  = np.where(mask, s_h, std_start)
            std_end    = np.where(mask, e_h, std_end)

        df_staff["ca_lam_viec"]       = best_shift
        df_staff["phut_vao_viec_tre"] = np.maximum(0, (start_h - std_start) * 60.0).round(1)
        df_staff["phut_nghi_som"]     = np.maximum(0, (std_end - end_h) * 60.0).round(1)
        return df_staff

    def _detect_shift_and_discipline(self, df_staff: pd.DataFrame) -> pd.DataFrame:
        """Ưu tiên nhận diện Ca 1.12 khi vào muộn (vd 7:30) dựa trên giờ ra 18h và phạt đi sớm."""
        s_raw = (df_staff["gio_quet_dau"].dt.hour 
                + df_staff["gio_quet_dau"].dt.minute / 60.0 
                + df_staff["gio_quet_dau"].dt.second / 3600.0).to_numpy()
        e_raw = (df_staff["gio_quet_cuoi"].dt.hour 
                + df_staff["gio_quet_cuoi"].dt.minute / 60.0 
                + df_staff["gio_quet_cuoi"].dt.second / 3600.0).to_numpy()

        start_h = s_raw
        end_h   = np.where(e_raw < s_raw, e_raw + 24.0, e_raw)

        best_shift = np.full(len(df_staff), "", dtype=object)
        best_score = np.full(len(df_staff), np.inf)
        std_start  = np.zeros(len(df_staff))
        std_end    = np.zeros(len(df_staff))

        for name, s_h, e_h in self.SHIFTS_CONFIG:
            # Chênh lệch có dấu: dương (+) là đi trễ, âm (-) là đi sớm
            raw_diff_start = start_h - s_h
            
            # 1. Phạt nặng hệ số 4.0 nếu đi sớm hơn giờ chuẩn (vd: 7:30 sớm hơn 8:00 của HC2)
            # 2. Nếu đi trễ (vd: 7:30 trễ hơn 6:00 của Ca 1.12), chỉ tính hệ số 1.0
            # Lưu ý nhỏ: Mức -0.15 tương đương 9 phút — tức là nhân viên được phép đến sớm trước giờ vào ca tối đa 9 phút mà không bị phạt điểm
            weight_start = np.where(raw_diff_start < -0.15, 4.0, 1.0)
            
            # 3. Tăng trọng số giờ ra lên 2.0 để neo chặt theo giờ kết thúc ca (18:00 vs 17:00)
            score = np.abs(raw_diff_start) * weight_start + np.abs(end_h - e_h) * 2.0

            mask = score < best_score
            best_score = np.where(mask, score, best_score)
            best_shift = np.where(mask, name, best_shift)
            std_start  = np.where(mask, s_h, std_start)
            std_end    = np.where(mask, e_h, std_end)

        df_staff["ca_lam_viec"]       = best_shift
        df_staff["phut_vao_viec_tre"] = np.maximum(0, (start_h - std_start) * 60.0).round(1)
        df_staff["phut_nghi_som"]     = np.maximum(0, (std_end - end_h) * 60.0).round(1)
        return df_staff


    def build_full_wms_reports(self, df_final: pd.DataFrame) -> dict[str, pd.DataFrame]:
        """Tính toàn bộ các bảng báo cáo KPI kho từ bảng df_final đã làm sạch."""
        if df_final is None or df_final.empty:
            return {}

        df = df_final.sort_values(["shift_date", "user_id", "deposit_time"]).reset_index(drop=True)

        # 1. Gom cụm chuyến xe chở chồng đôi (1 - 4 pallet / chuyến)
        grp_user_day = df.groupby(["shift_date", "user_id"])
        gap_deposit  = grp_user_day["deposit_time"].diff().dt.total_seconds()

        is_new_trip = (
            gap_deposit.isna() |
            (gap_deposit > 15) |
            (df["real_src_area"] != grp_user_day["real_src_area"].shift(1)) |
            (df["real_dest_area"] != grp_user_day["real_dest_area"].shift(1))
        )
        df["trip_id"] = is_new_trip.groupby([df["shift_date"], df["user_id"]]).cumsum()

        join_unique = lambda s: ", ".join(dict.fromkeys(x for x in s.dropna().astype(str) if x.strip()))

        df_trips = (
            df.groupby(["shift_date", "user_id", "user_name", "work_position", "task_group", "trip_id"], as_index=False)
            .agg(
                src_area=("real_src_area", "first"),
                src_locs=("real_src_loc", join_unique),
                dest_area=("real_dest_area", "first"),
                dest_locs=("real_dest_loc", join_unique),
                so_pallet_tren_chuyen=("lpn", "nunique"),
                danh_sach_lpn=("lpn", join_unique),
                bat_dau_lay=("pickup_time", "min"),
                lay_xong=("pickup_time", "max"),
                bat_dau_ha=("deposit_time", "min"),
                ha_xong=("deposit_time", "max"),
            )
        )

        df_trips["tg_chay_co_tai_sec"] = (df_trips["bat_dau_ha"] - df_trips["lay_xong"]).dt.total_seconds().clip(lower=0)
        df_trips = df_trips.sort_values(["shift_date", "user_id", "bat_dau_lay"]).reset_index(drop=True)
        df_trips["gap_giua_2_chuyen_sec"] = (
            (df_trips["bat_dau_lay"] - df_trips.groupby(["shift_date", "user_id"])["ha_xong"].shift(1))
            .dt.total_seconds()
        )

        df_trips["nghi_ngo_quet_don"]  = df_trips["so_pallet_tren_chuyen"] > 4
        df_trips["nghi_tren_15p"]      = df_trips["gap_giua_2_chuyen_sec"] > 900
        df_trips["phut_nghi_tren_15p"] = np.where(df_trips["nghi_tren_15p"], df_trips["gap_giua_2_chuyen_sec"] / 60.0, 0)

        # 2. Báo cáo KPI Nhân viên kèm phân ca, kỷ luật giờ giấc & định mức KPI
        rpt_staff = (
            df_trips.groupby(["shift_date", "user_id", "user_name"], as_index=False)
            .agg(
                vi_tri=("work_position", "first"),
                nhom_viec_chinh=("task_group", lambda x: x.mode().iloc[0] if not x.mode().empty else ""),
                gio_quet_dau=("bat_dau_lay", "min"),
                gio_quet_cuoi=("ha_xong", "max"),
                tong_so_chuyen_xe=("trip_id", "count"),
                tong_so_pallet=("so_pallet_tren_chuyen", "sum"),
                tb_pallet_moi_chuyen=("so_pallet_tren_chuyen", "mean"),
                chuyen_cho_4_pallet=("so_pallet_tren_chuyen", lambda x: (x == 4).sum()),
                chuyen_quet_don_tren_4_pl=("nghi_ngo_quet_don", "sum"),
                tg_chay_co_tai_tb_sec=("tg_chay_co_tai_sec", "mean"),
                so_lan_nghi_tren_15p=("nghi_tren_15p", "sum"),
                tong_phut_nghi_tren_15p=("phut_nghi_tren_15p", "sum")
            )
            .round({"tb_pallet_moi_chuyen": 2, "tg_chay_co_tai_tb_sec": 1, "tong_phut_nghi_tren_15p": 1})
        )

        rpt_staff = self._detect_shift_and_discipline(rpt_staff)
        rpt_staff["tong_gio_hien_dien"] = (
            (rpt_staff["gio_quet_cuoi"] - rpt_staff["gio_quet_dau"]).dt.total_seconds() / 3600.0
        ).round(2)

        rpt_staff["gio_ot"] = np.maximum(0, rpt_staff["tong_gio_hien_dien"] - 8.0).round(2)
        rpt_staff["gio_chuan"] = (rpt_staff["tong_gio_hien_dien"] - rpt_staff["gio_ot"]).round(2)
        rpt_staff["nang_suat_pallet_gio"] = np.where(
            rpt_staff["tong_gio_hien_dien"] > 0,
            (rpt_staff["tong_so_pallet"] / rpt_staff["tong_gio_hien_dien"]).round(1),
            rpt_staff["tong_so_pallet"]
        )

        rpt_staff["kpi_muc_tieu_pl_gio"] = rpt_staff["vi_tri"].map(self.POSITION_KPI_TARGETS).fillna(20.0)
        rpt_staff["ty_le_dat_kpi_pct"] = np.where(
            rpt_staff["kpi_muc_tieu_pl_gio"] > 0,
            (rpt_staff["nang_suat_pallet_gio"] / rpt_staff["kpi_muc_tieu_pl_gio"] * 100).round(1),
            100.0
        )
        rpt_staff["danh_gia_kpi"] = np.where(
            rpt_staff["ty_le_dat_kpi_pct"] >= 100.0,
            "✅ Đạt định mức",
            "⚠️ Chưa đạt"
        )

        cols_staff = [
            "shift_date", "ca_lam_viec", "user_id", "user_name", "vi_tri", "nhom_viec_chinh",
            "gio_quet_dau", "gio_quet_cuoi", "tong_gio_hien_dien", "gio_chuan", "gio_ot",
            "phut_vao_viec_tre", "phut_nghi_som",
            "tong_so_chuyen_xe", "tong_so_pallet", "nang_suat_pallet_gio",
            "kpi_muc_tieu_pl_gio", "ty_le_dat_kpi_pct", "danh_gia_kpi",
            "tb_pallet_moi_chuyen", "chuyen_cho_4_pallet", "chuyen_quet_don_tren_4_pl",
            "tg_chay_co_tai_tb_sec", "so_lan_nghi_tren_15p", "tong_phut_nghi_tren_15p"
        ]
        rpt_staff = rpt_staff[cols_staff].sort_values(
            ["shift_date", "vi_tri", "ty_le_dat_kpi_pct"], ascending=[True, True, False]
        ).reset_index(drop=True)

        # Tách riêng 2 bảng KPI Nhân viên: Đội Xe nâng vs Đội Tally / Văn phòng
        is_forklift = rpt_staff["vi_tri"].isin(self.FORKLIFT_GROUP)
        rpt_staff_forklift = rpt_staff[is_forklift].reset_index(drop=True)
        rpt_staff_tally_office = rpt_staff[~is_forklift].reset_index(drop=True)

        # 3. Tạo bảng tổng hợp theo Vị trí làm việc (Tính trước khi chấm định mức cho nó)
        rpt_position_summary = (
            rpt_staff.groupby(["shift_date", "vi_tri"], as_index=False)
            .agg(
                so_nhan_su=("user_id", "nunique"),
                tong_chuyen_quet=("tong_so_chuyen_xe", "sum"),
                tong_pallet=("tong_so_pallet", "sum"),
                tong_gio_cong=("tong_gio_hien_dien", "sum"),
                tong_gio_ot=("gio_ot", "sum"),
                tong_phut_chet_15p=("tong_phut_nghi_tren_15p", "sum")
            )
        )
        rpt_position_summary["tb_pallet_moi_luot"] = np.where(
            rpt_position_summary["tong_chuyen_quet"] > 0,
            (rpt_position_summary["tong_pallet"] / rpt_position_summary["tong_chuyen_quet"]).round(2),
            0.0
        )
        rpt_position_summary["nang_suat_thuc_te_pl_gio"] = np.where(
            rpt_position_summary["tong_gio_cong"] > 0,
            (rpt_position_summary["tong_pallet"] / rpt_position_summary["tong_gio_cong"]).round(1),
            0.0
        )
        rpt_position_summary["kpi_muc_tieu_pl_gio"] = rpt_position_summary["vi_tri"].map(self.POSITION_KPI_TARGETS).fillna(20.0)
        rpt_position_summary["danh_gia_kpi"] = np.where(
            rpt_position_summary["nang_suat_thuc_te_pl_gio"] >= rpt_position_summary["kpi_muc_tieu_pl_gio"],
            "✅ Đạt định mức",
            "⚠️ Chưa đạt"
        )
        rpt_position_summary = rpt_position_summary.round({
            "tong_gio_cong": 1, "tong_gio_ot": 1, "tong_phut_chet_15p": 1
        }).sort_values(["shift_date", "tong_pallet"], ascending=[True, False]).reset_index(drop=True)

        # 4. Phân tích OT & Hiệu suất nhân lực theo ngày
        rpt_staff_temp = rpt_staff.assign(
            co_tang_ca=rpt_staff["gio_ot"] > 0.5,
            tong_tre_som=rpt_staff["phut_vao_viec_tre"] + rpt_staff["phut_nghi_som"]
        )
        rpt_daily_efficiency = (
            rpt_staff_temp.groupby("shift_date", as_index=False)
            .agg(
                tong_nhan_su=("user_id", "nunique"),
                nhan_su_tang_ca=("co_tang_ca", "sum"),
                tong_chuyen_xe=("tong_so_chuyen_xe", "sum"),
                tong_pallet=("tong_so_pallet", "sum"),
                tong_gio_cong=("tong_gio_hien_dien", "sum"),
                tong_gio_chuan=("gio_chuan", "sum"),
                tong_gio_ot=("gio_ot", "sum"),
                tb_pallet_moi_chuyen=("tb_pallet_moi_chuyen", "mean"),
                tong_phut_loss_15p=("tong_phut_nghi_tren_15p", "sum"),
                tong_phut_tre_som=("tong_tre_som", "sum")
            )
        )
        rpt_daily_efficiency["ty_le_ot_pct"] = np.where(
            rpt_daily_efficiency["tong_gio_cong"] > 0,
            (rpt_daily_efficiency["tong_gio_ot"] / rpt_daily_efficiency["tong_gio_cong"] * 100).round(1),
            0.0
        )
        rpt_daily_efficiency["nang_suat_thuc_te_pl_gio"] = np.where(
            rpt_daily_efficiency["tong_gio_cong"] > 0,
            (rpt_daily_efficiency["tong_pallet"] / rpt_daily_efficiency["tong_gio_cong"]).round(1),
            0.0
        )
        rpt_daily_efficiency["gio_cong_tren_100_pl"] = np.where(
            rpt_daily_efficiency["tong_pallet"] > 0,
            (rpt_daily_efficiency["tong_gio_cong"] / rpt_daily_efficiency["tong_pallet"] * 100).round(2),
            0.0
        )
        rpt_daily_efficiency = rpt_daily_efficiency.round({
            "tong_gio_cong": 1, "tong_gio_chuan": 1, "tong_gio_ot": 1,
            "tb_pallet_moi_chuyen": 2, "tong_phut_loss_15p": 1, "tong_phut_tre_som": 1
        }).sort_values("shift_date").reset_index(drop=True)

        # 5. Tổng hợp theo Ca làm việc
        rpt_shift_summary = (
            rpt_staff.groupby(["shift_date", "ca_lam_viec"], as_index=False)
            .agg(
                so_nhan_su=("user_id", "nunique"),
                tong_chuyen_xe=("tong_so_chuyen_xe", "sum"),
                tong_pallet=("tong_so_pallet", "sum"),
                nang_suat_tb_pallet_gio=("nang_suat_pallet_gio", "mean"),
                tb_pallet_moi_chuyen=("tb_pallet_moi_chuyen", "mean"),
                tb_phut_vao_tre=("phut_vao_viec_tre", "mean"),
                tb_phut_nghi_som=("phut_nghi_som", "mean"),
                tong_phut_loss_tren_15p=("tong_phut_nghi_tren_15p", "sum")
            )
            .round({"nang_suat_tb_pallet_gio": 1, "tb_pallet_moi_chuyen": 2, "tb_phut_vao_tre": 1, "tb_phut_nghi_som": 1})
        )

        # 6. Nhịp độ theo giờ
        rpt_hourly = (
            df.pivot_table(index="hour", columns="task_group", values="lpn", aggfunc="nunique", fill_value=0)
            .assign(tong_pallet_xu_ly=lambda x: x.sum(axis=1))
            .reset_index()
        )

        # 7. Luồng khu vực
        rpt_area_flow = (
            df_trips.groupby(["task_group", "src_area", "dest_area"], as_index=False)
            .agg(
                tong_so_chuyen=("trip_id", "count"),
                tong_so_pallet=("so_pallet_tren_chuyen", "sum"),
                tb_pallet_moi_chuyen=("so_pallet_tren_chuyen", "mean"),
                tg_chay_tb_sec=("tg_chay_co_tai_sec", "mean")
            )
            .round({"tb_pallet_moi_chuyen": 2, "tg_chay_tb_sec": 1})
            .sort_values("tong_so_pallet", ascending=False)
            .reset_index(drop=True)
        )

        # 8. Hàng lỗi PROBLEM
        rpt_problem = (
            df[df["real_dest_loc"] == "PROBLEM"]
            .groupby(["shift_date", "user_id", "user_name", "item"], as_index=False)
            .agg(so_pallet_loi=("lpn", "nunique"), tong_so_luong=("quantity", "sum"), uom=("uom", "first"))
            .sort_values("so_pallet_loi", ascending=False)
            .reset_index(drop=True)
        )

        # 9. Chi tiết chuyến xe & Transaction Detail rút gọn
        df_trips = df_trips.merge(rpt_staff[["shift_date", "user_id", "ca_lam_viec"]], on=["shift_date", "user_id"], how="left")
        cols_detail = [
            "shift_date", "ca_lam_viec", "user_id", "user_name", "task_group", "trip_id",
            "src_locs", "dest_locs", "src_area", "dest_area",
            "so_pallet_tren_chuyen", "danh_sach_lpn",
            "bat_dau_lay", "lay_xong", "bat_dau_ha", "ha_xong",
            "tg_chay_co_tai_sec", "gap_giua_2_chuyen_sec", "nghi_ngo_quet_don", "nghi_tren_15p"
        ]

        cols_trans_detail = [
            "shift_date", "ca_lam_viec", "user_id", "user_name",
            "pickup_time", "deposit_time", "duration_sec",
            "lpn", "item", "quantity", "uom",
            "real_src_loc", "real_dest_loc",
            "task_group", "activity", "operation"
        ]
        df_trans_detail = (
            df.merge(
                rpt_staff[["shift_date", "user_id", "ca_lam_viec"]],
                on=["shift_date", "user_id"],
                how="left"
            )[cols_trans_detail]
        )

        return {
            "1_Tong_Hop_Theo_Ca": rpt_shift_summary,
            "2_KPI_Nhan_Vien": rpt_staff,
            "2A_KPI_Doi_Xe_Nang": rpt_staff_forklift,
            "2B_KPI_Tally_Van_Phong": rpt_staff_tally_office,
            "3_Nhip_Do_Theo_Gio": rpt_hourly,
            "4_Luong_Khu_Vuc": rpt_area_flow,
            "5_Hang_Loi_Problem": rpt_problem,
            "6_Chi_Tiet_Chuyen_Xe": df_trips[cols_detail],
            "7_Chi_Tiet_Giao_Dich": df_trans_detail,
            "8_Phan_Tich_OT_Hieu_Suat": rpt_daily_efficiency,
            "9_Tong_Hop_Theo_Vi_Tri": rpt_position_summary,
        }


    def export_reports_to_excel_bytes(self, reports_dict: dict[str, pd.DataFrame]) -> bytes:
        """Xuất từ điển 6 báo cáo ra luồng bytes Excel để tải trực tiếp trên Streamlit."""
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            for sheet_name, df_sheet in reports_dict.items():
                # Cắt tối đa 1 triệu dòng cho sheet chi tiết để tránh vượt giới hạn Excel
                df_sheet.head(1_000_000).to_excel(writer, sheet_name=sheet_name, index=False)
        return output.getvalue()

###################################################################################################
# CODE CŨ, VERSION NÀY KHÔNG CẦN DÙNG ĐẾN NỮA
    # def build_pallet_moves(self, df_final: pd.DataFrame, force_recompute: bool = False):
    #     if self.pallet_moves is not None and not force_recompute:
    #         return self.pallet_moves

    #     if df_final is None or df_final.empty:
    #         self.pallet_moves = pd.DataFrame()
    #         return self.pallet_moves

    #     self.pallet_moves = (
    #         df_final.groupby(
    #             ["shift_date", "user_id", "user_name", "deposit_time", "lpn"],
    #             as_index=False,
    #             dropna=False,
    #             observed=True
    #         )
    #         .agg(
    #             total_qty=("quantity", "sum"),
    #             move_duration=("duration_sec", "max")
    #         )
    #     )
    #     return self.pallet_moves

    # def _aggregate_kpi(
    #     self,
    #     df_pallet_moves: pd.DataFrame,
    #     group_cols: list,
    #     pallet_col_name: str,
    #     qty_col_name: str,
    #     sort_cols: list,
    #     ascending: list
    # ) -> TransactionResult:
    #     try:
    #         if df_pallet_moves is None or df_pallet_moves.empty:
    #             return TransactionResult(
    #                 status=ImportFileStatus.INVALID,
    #                 error_message="Chưa có dữ liệu pallet moves để thống kê KPI."
    #             )

    #         df_kpi = (
    #             df_pallet_moves.groupby(group_cols, as_index=False, dropna=False, observed=True)
    #             .agg(**{
    #                 pallet_col_name: ("lpn", "count"),
    #                 qty_col_name: ("total_qty", "sum"),
    #                 "avg_duration_sec": ("move_duration", "mean")
    #             })
    #             .sort_values(sort_cols, ascending=ascending)
    #             .reset_index(drop=True)
    #         )
    #         df_kpi["avg_duration_sec"] = df_kpi["avg_duration_sec"].round(1)

    #         return TransactionResult(
    #             status=ImportFileStatus.SUCCESS,
    #             data=df_kpi
    #         )
    #     except Exception as e:
    #         return TransactionResult(
    #             status=ImportFileStatus.SYSTEM_ERROR,
    #             error_message=f"Lỗi tổng hợp báo cáo KPI: {str(e)}"
    #         )

    # def report_kpi_by_user(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
    #     return self._aggregate_kpi(
    #         df_pallet_moves=df_pallet_moves,
    #         group_cols=["user_id", "user_name"],
    #         pallet_col_name="total_pallets",
    #         qty_col_name="total_quantity",
    #         sort_cols=["total_pallets"],
    #         ascending=[False]
    #     )

    # def report_kpi_by_user_date(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
    #     return self._aggregate_kpi(
    #         df_pallet_moves=df_pallet_moves,
    #         group_cols=["shift_date", "user_id", "user_name"],
    #         pallet_col_name="daily_pallets",
    #         qty_col_name="daily_quantity",
    #         sort_cols=["shift_date", "daily_pallets"],
    #         ascending=[True, False]
    #     )
#====================================================================================
# BẢN VÁ LỖI NẾU FILE IMPORT THIẾU "
# def read_file_transaction_csv(self, linkfile_trans_csv) -> pd.DataFrame:
#     # 1. Lấy raw_bytes an toàn
#     if hasattr(linkfile_trans_csv, "seek"):
#         linkfile_trans_csv.seek(0)

#     if isinstance(linkfile_trans_csv, bytes):
#         raw_bytes = linkfile_trans_csv
#     elif hasattr(linkfile_trans_csv, "getvalue"):
#         raw_bytes = linkfile_trans_csv.getvalue()
#     elif hasattr(linkfile_trans_csv, "read"):
#         raw_bytes = linkfile_trans_csv.read()
#     else:
#         with open(linkfile_trans_csv, "rb") as f:
#             raw_bytes = f.read()

#     if not raw_bytes or not raw_bytes.strip():
#         raise ValueError("File CSV bị rỗng (0 dữ liệu).")

#     # 2. Vá lỗi file bị cắt ngang ở cuối (nếu tổng số dấu " bị lẻ, cắt bỏ phần dở dang ở dòng cuối)
#     if raw_bytes.count(b'"') % 2 != 0:
#         last_newline = raw_bytes.rfind(b'\n')
#         while last_newline > 0 and raw_bytes[:last_newline].count(b'"') % 2 != 0:
#             last_newline = raw_bytes.rfind(b'\n', 0, last_newline)
#         if last_newline > 0:
#             raw_bytes = raw_bytes[:last_newline]

#     # 3. Dùng csv.reader đọc đúng 1 dòng logic đầu tiên làm header (không bao giờ lỗi nrows=0)
#     text_stream = io.TextIOWrapper(io.BytesIO(raw_bytes), encoding='utf-8-sig', errors='replace', newline='')
#     reader = csv.reader(text_stream)
#     try:
#         raw_header = next(reader)
#     except StopIteration:
#         raise ValueError("File không có dòng tiêu đề (header) hợp lệ.")
#     finally:
#         text_stream.detach()  # Tránh đóng mất BytesIO bên dưới

#     col_map = {re.sub(r'\s+', '_', c.strip().lower()): c for c in raw_header}

#     needed = [
#         'transaction_date_user', 'item', 'quantity', 'move_uom', 
#         'lpn_destination_lpn', 'activity_operation', 
#         'source_location_destination_location', 'warehouse', 'move_reference'
#     ]

#     missing_cols = [c for c in needed if c not in col_map]
#     if missing_cols:
#         raise ValueError(f"File thiếu các cột bắt buộc: {', '.join(missing_cols)}")

#     # 4. Đọc dữ liệu bằng engine C mặc định (nhanh gấp 10x engine='python' và chịu được \n trong ô)
#     df_raw = pd.read_csv(
#         io.BytesIO(raw_bytes),
#         usecols=[col_map[c] for c in needed],
#         encoding='utf-8-sig',
#         encoding_errors='replace',
#         low_memory=False
#     )
#     df_raw.columns = [re.sub(r'\s+', '_', c.strip().lower()) for c in df_raw.columns]

#     return df_raw
###########################################################################################################
# VERSION CŨ ĐỌC FILE TRANSACTION CSV UPLOADED BẢN ĐẦU TIÊN
    # def read_file_transaction_csv(self, linkfile_trans_csv) -> pd.DataFrame:
    #         try:
    #             # 1. Chuyển đổi an toàn nếu đầu vào là bytes hoặc UploadedFile
    #             if isinstance(linkfile_trans_csv, bytes):
    #                 linkfile_trans_csv = io.BytesIO(linkfile_trans_csv)
    #             elif hasattr(linkfile_trans_csv, "seek"):
    #                 linkfile_trans_csv.seek(0)

    #             # 2. Đọc header (thêm engine='python' vì header chứa \n, và lưu vị trí index thay vì tên gốc)
    #             raw_header = pd.read_csv(linkfile_trans_csv, nrows=0, engine='python').columns
    #             col_map = {re.sub(r'\s+', '_', c.strip().lower()): idx for idx, c in enumerate(raw_header)}

    #             needed = [
    #                 'transaction_date_user', 'item', 'quantity', 'move_uom', 
    #                 'lpn_destination_lpn', 'activity_operation', 
    #                 'source_location_destination_location', 'warehouse', 'move_reference',
    #                 'device', 'source_area_destination_area'
    #             ]

    #             # Đưa con trỏ về đầu file trước khi đọc lần 2
    #             if hasattr(linkfile_trans_csv, "seek"):
    #                 linkfile_trans_csv.seek(0)

    #             # 3. Đọc từ file CHỈ ĐÚNG 9 CỘT CẦN THIẾT (truyền danh sách index cột)
    #             df_raw = pd.read_csv(
    #                 linkfile_trans_csv,
    #                 usecols=[col_map[c] for c in needed],
    #                 engine='python'
    #             )
    #             df_raw.columns = [re.sub(r'\s+', '_', c.strip().lower()) for c in df_raw.columns]
            
    #             return df_raw
            
    #         except Exception as e:
    #             raise ValueError(f"Lỗi đọc file transaction: {str(e)}")
    
    # def read_files_transaction_csv(self, uploadfiles) -> TransactionResult:
    #     list_result = []
    #     try:
    #         if not isinstance(uploadfiles, (list, tuple)): uploadfiles = [uploadfiles]
    #         for file in uploadfiles:
    #             df_one_file = self.read_file_transaction_csv(file)
    #             list_result.append(df_one_file)

    #         if not list_result:
    #             logger.error(f"Processed read transaction error")
    #             return TransactionResult(status=ImportFileStatus.INVALID, error_message="Không có file nào được tải lên.")
            
    #         df_raw_final = pd.concat(list_result, ignore_index=True)
    #         # CLEAN DATA TẠI ĐÂY
    #         df_direct_moves = self.clean_transaction_prime(df_raw_final)
    #         # Tạo sẵn luôn bảng pallet_moves chuẩn hóa để các tab KPI dùng ngay
    #         self.build_pallet_moves(df_direct_moves, force_recompute=True)
            
    #         return TransactionResult(
    #             status=ImportFileStatus.SUCCESS,
    #             data=df_direct_moves
    #         )
    #     except (ValueError, pd.errors.ParserError, KeyError) as val_error:
    #         # ĐÂY LÀ NƠI HỨNG LỖI INVALID FILE TẬP TRUNG
    #         # Bất kỳ file nào trong vòng lặp bị lỗi cấu trúc cột, nó sẽ nhảy ngay lập tức vào đây. Kể cả ValueError trong chương trình con
    #         # Giúp ngắt toán tử concat phía dưới, không làm sập phần mềm.
    #         # pd.errors.ParserError
    #         # File người dùng tải lên không phải file CSV văn bản (ví dụ: file Excel .xlsx nhưng bị đổi đuôi thành .csv, hoặc file xuất ra bị lỗi mã hóa UTF-16).
    #         # Khi đó, trong khối try...except, bạn có thể bắt thêm lỗi pd.errors.ParserError để báo cho người dùng biết file không đúng định dạng CSV chuẩn:
    #         return TransactionResult(
    #             status=ImportFileStatus.INVALID,
    #             error_message=f"Xử lý thất bại! Lý do: {str(val_error)}"
    #         )
    #     except Exception as e:
    #         # Hứng các lỗi hệ thống bất ngờ khác (mất kết nối, file hỏng nặng...)
    #         return TransactionResult(
    #             status=ImportFileStatus.SYSTEM_ERROR,
    #             error_message=f"Lỗi hệ thống chưa xác định: {str(e)}"
    #         )
        
    # def clean_transaction_prime(self, df_raw: pd.DataFrame) -> pd.DataFrame:
    #     df = df_raw
    #     # 1. Tách các cột bị gộp (bao gồm cả source_area và destination_area)
    #     df[['transaction_date', 'user_raw']] = df['transaction_date_user'].str.split('\n', n=1, expand=True)
    #     df[['user', 'full_name']] = df['user_raw'].str.strip().str.split(None, n=1, expand=True)
    #     df[['activity', 'operation']] = df['activity_operation'].str.split('\n', n=1, expand=True)
    #     df[['source_location', 'destination_location']] = df['source_location_destination_location'].str.split('\n', n=1, expand=True)
    #     df[['source_area', 'destination_area']] = df['source_area_destination_area'].str.split('\n', n=1, expand=True)

    #     # 2. Cắt sạch =" và " ở cột LPN
    #     df['lpn_destination_lpn'] = df['lpn_destination_lpn'].str.strip('=" \n\r\t')

    #     col_get = [
    #         "transaction_date", "item", "quantity", "move_uom", 
    #         "lpn_destination_lpn", "activity", "operation", 
    #         "source_location", "destination_location", 
    #         "source_area", "destination_area",
    #         "user", "full_name", "warehouse", "move_reference"
    #     ]
    #     df = df[col_get].copy()

    #     # 3. Dọn sạch \n, khoảng trắng và chữ 'None' thành NaN
    #     for col in df.select_dtypes(include='object').columns:
    #         s = df[col].str.replace('\n', ' ', regex=False).str.strip()
    #         df[col] = s.mask((s == '') | (s == 'None'), np.nan)

    #     # 4. Chuyển định dạng ngày giờ (báo lỗi rõ ràng nếu file sai định dạng ngày)
    #     try:
    #         df['transaction_date'] = pd.to_datetime(df['transaction_date'], format='%m/%d/%Y %I:%M:%S %p')
    #     except ValueError:
    #         raise ValueError("Cột 'Transaction Date' không đúng định dạng MM/DD/YYYY HH:MM:SS AM/PM.")

    #     # 5. Chuẩn hóa activity, operation sang chữ thường + gạch dưới rồi ép category
    #     for col in ['activity', 'operation']:
    #         df[col] = (
    #             df[col].str.strip().str.lower().str.replace(r'[\s-]+', '_', regex=True).astype('category')
    #         )

    #     # 6. Loại bỏ các activity không tính KPI
    #     exclude_activities = [
    #         'location_allocate_to_empty_clear_automatic', 'location_status_change',
    #         'identify_against_work_order', 'logical_movement', 'location_override',
    #         'transport_equipment_loading', 'transport_equipment/planned_inbound_order_changed',
    #         'undirected_partial_inventory_move', 'location_allocate_to_empty_set_automatic',
    #         'inventory_identifier_changed', 'unpick', 'uc_workflow',
    #         'lot_supplier_changed', 'lot_date_changed', 'change_item_lot',
    #         'outbound_order_line_created', 'shipment_assigned_to_stop',
    #         'shipment_changed', 'shipment_line_changed', 'shipment_line_created',
    #         'stop_assigned_to_load', 'cancel_pick', 'transport_equipment_checked_in',
    #         'transport_equipment_created', 'transport_equipment_dispatched', 'transport_equipment_closed',
    #         'master_receipt_close', 'transport_equipment_moved', 'identify_w/o_order', 'wqso_change_priority',
    #         'outbound_order_created', 'shipment_created', 'create_item_lot', 'wqso_change_assigned_user'
    #     ]
    #     df = df[~df['activity'].isin(exclude_activities)].reset_index(drop=True)

    #     # 7. Gộp dòng trung gian iPad/RF (kéo luôn cả source_area thật từ bước Pick up)
    #     df = df.sort_values(['lpn_destination_lpn', 'transaction_date', 'quantity']).reset_index(drop=True)

    #     is_src_rf = df['source_location'].str.len() >= 9
    #     is_dest_rf = df['destination_location'].str.len() >= 9

    #     df['real_source'] = df['source_location'].mask(is_src_rf)
    #     df['real_source_area'] = df['source_area'].mask(is_src_rf)
    #     df['pickup_time'] = df['transaction_date'].mask(is_src_rf)

    #     grp = df.groupby(['lpn_destination_lpn', 'user'], observed=True)
    #     df['source_location'] = grp['real_source'].ffill().fillna(df['source_location'])
    #     df['source_area'] = grp['real_source_area'].ffill().fillna(df['source_area'])
    #     df['pickup_time'] = grp['pickup_time'].ffill().fillna(df['transaction_date'])

    #     df = df.rename(columns={'transaction_date': 'deposit_time'})
    #     df.drop(columns=['real_source', 'real_source_area'], inplace=True)

    #     df = df[
    #         (~is_dest_rf) & 
    #         (df['source_location'] != df['destination_location'])
    #     ].reset_index(drop=True)

    #     # 8. Tính thời gian di chuyển & sắp xếp lại vị trí 2 cột mới
    #     df['duration_sec'] = (df['deposit_time'] - df['pickup_time']).dt.total_seconds()
        
    #     pickup = df.pop('pickup_time')
    #     duration = df.pop('duration_sec')
    #     pos = df.columns.get_loc('deposit_time')
    #     df.insert(pos, 'pickup_time', pickup)
    #     df.insert(pos + 2, 'duration_sec', duration)

    #     # df.to_excel("clean_transaction_prime.xlsx", index=False)
    #     return df

    # def build_pallet_moves(self, df_direct_moves: pd.DataFrame, force_recompute: bool = False):
    #     """Chỉ tính toán self.pallet_moves đúng 1 lần duy nhất trừ khi có dữ liệu mới."""
    #     if self.pallet_moves is not None and not force_recompute:
    #         return self.pallet_moves

    #     if df_direct_moves is None or df_direct_moves.empty:
    #         self.pallet_moves = pd.DataFrame()
    #         return self.pallet_moves

    #     df = df_direct_moves
    #     df['quantity'] = pd.to_numeric(df['quantity'], errors='coerce').fillna(0)
    #     df['work_date'] = df['deposit_time'].dt.date

    #     self.pallet_moves = (
    #         df.groupby(
    #             ['work_date', 'user', 'full_name', 'deposit_time', 'lpn_destination_lpn'],
    #             as_index=False,
    #             dropna=False,
    #             observed=True
    #         )
    #         .agg(
    #             total_qty=('quantity', 'sum'),
    #             move_duration=('duration_sec', 'max')
    #         )
    #     )
    #     return self.pallet_moves

    # def _aggregate_kpi(
    #     self, 
    #     df_pallet_moves: pd.DataFrame, 
    #     group_cols: list, 
    #     pallet_col_name: str, 
    #     qty_col_name: str, 
    #     sort_cols: list, 
    #     ascending: list
    # ) -> TransactionResult:
    #     try:
    #         if df_pallet_moves is None or df_pallet_moves.empty:
    #             return TransactionResult(
    #                 status=ImportFileStatus.INVALID,
    #                 error_message="Chưa có dữ liệu pallet moves để thống kê KPI."
    #             )

    #         df_kpi = (
    #             df_pallet_moves.groupby(group_cols, as_index=False, dropna=False, observed=True)
    #             .agg(**{
    #                 pallet_col_name: ('lpn_destination_lpn', 'count'),
    #                 qty_col_name: ('total_qty', 'sum'),
    #                 'avg_duration_sec': ('move_duration', 'mean')
    #             })
    #             .sort_values(sort_cols, ascending=ascending)
    #             .reset_index(drop=True)
    #         )
    #         df_kpi['avg_duration_sec'] = df_kpi['avg_duration_sec'].round(1)

    #         return TransactionResult(
    #             status=ImportFileStatus.SUCCESS,
    #             data=df_kpi
    #         )
    #     except Exception as e:
    #         return TransactionResult(
    #             status=ImportFileStatus.SYSTEM_ERROR,
    #             error_message=f"Lỗi tổng hợp báo cáo KPI: {str(e)}"
    #         )

    # def report_kpi_by_user(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
    #     return self._aggregate_kpi(
    #         df_pallet_moves=df_pallet_moves,
    #         group_cols=['user', 'full_name'],
    #         pallet_col_name='total_pallets',
    #         qty_col_name='total_quantity',
    #         sort_cols=['total_pallets'],
    #         ascending=[False]
    #     )

    # def report_kpi_by_user_date(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
    #     return self._aggregate_kpi(
    #         df_pallet_moves=df_pallet_moves,
    #         group_cols=['work_date', 'user', 'full_name'],
    #         pallet_col_name='daily_pallets',
    #         qty_col_name='daily_quantity',
    #         sort_cols=['work_date', 'daily_pallets'],
    #         ascending=[True, False]
    #     )
    ###################################################################################################
    