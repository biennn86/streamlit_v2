import logging
from typing import List, Tuple, Dict, Any, Optional
import pandas as pd
import numpy as np
import re
import io
import csv
import datetime

from config.settings import AppConfig
from utils.constants import ValidateFile, Pattern, Columns, VNL_CAT, ImportFileStatus
from models.inventory_model import InventoryModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TransactionResult:
    def __init__(self, status: ImportFileStatus, data = None, error_message=None):
        self.status = status  
        self.data = data                
        self.error_message = error_message

class TransactionModel:
    def __init__(self, inventory: InventoryModel):
        self.inventory_model = inventory
        self.pallet_moves = None

    def get_master_location(self) -> pd.DataFrame:
        location = self.inventory_model.get_location()
        return location
    
    def read_file_transaction_csv(self, linkfile_trans_csv) -> pd.DataFrame:
        try:
            # 1. Chuyển đổi an toàn nếu đầu vào là bytes hoặc UploadedFile
            if isinstance(linkfile_trans_csv, bytes):
                linkfile_trans_csv = io.BytesIO(linkfile_trans_csv)
            elif hasattr(linkfile_trans_csv, "seek"):
                linkfile_trans_csv.seek(0)

            # 2. Đọc header (thêm engine='python' vì header chứa \n, và lưu vị trí index thay vì tên gốc)
            raw_header = pd.read_csv(linkfile_trans_csv, nrows=0, engine='python').columns
            col_map = {re.sub(r'\s+', '_', c.strip().lower()): idx for idx, c in enumerate(raw_header)}

            needed = [
                'transaction_date_user', 'item', 'quantity', 'move_uom', 
                'lpn_destination_lpn', 'activity_operation', 
                'source_location_destination_location', 'warehouse', 'move_reference',
                'device', 'source_area_destination_area'
            ]

            # Đưa con trỏ về đầu file trước khi đọc lần 2
            if hasattr(linkfile_trans_csv, "seek"):
                linkfile_trans_csv.seek(0)

            # 3. Đọc từ file CHỈ ĐÚNG 9 CỘT CẦN THIẾT (truyền danh sách index cột)
            df_raw = pd.read_csv(
                linkfile_trans_csv,
                usecols=[col_map[c] for c in needed],
                engine='python'
            )
            df_raw.columns = [re.sub(r'\s+', '_', c.strip().lower()) for c in df_raw.columns]
        
            return df_raw
        
        except Exception as e:
            raise ValueError(f"Lỗi đọc file transaction: {str(e)}")
    
    def read_files_transaction_csv(self, uploadfiles) -> TransactionResult:
        list_result = []
        try:
            if not isinstance(uploadfiles, (list, tuple)): uploadfiles = [uploadfiles]
            for file in uploadfiles:
                df_one_file = self.read_file_transaction_csv(file)
                list_result.append(df_one_file)

            if not list_result:
                logger.error(f"Processed read transaction error")
                return TransactionResult(status=ImportFileStatus.INVALID, error_message="Không có file nào được tải lên.")
            
            df_raw_final = pd.concat(list_result, ignore_index=True)
            # CLEAN DATA TẠI ĐÂY
            df_direct_moves = self.clean_transaction_prime(df_raw_final)
            # Tạo sẵn luôn bảng pallet_moves chuẩn hóa để các tab KPI dùng ngay
            self.build_pallet_moves(df_direct_moves, force_recompute=True)
            
            return TransactionResult(
                status=ImportFileStatus.SUCCESS,
                data=df_direct_moves
            )
        except (ValueError, pd.errors.ParserError, KeyError) as val_error:
            # ĐÂY LÀ NƠI HỨNG LỖI INVALID FILE TẬP TRUNG
            # Bất kỳ file nào trong vòng lặp bị lỗi cấu trúc cột, nó sẽ nhảy ngay lập tức vào đây. Kể cả ValueError trong chương trình con
            # Giúp ngắt toán tử concat phía dưới, không làm sập phần mềm.
            # pd.errors.ParserError
            # File người dùng tải lên không phải file CSV văn bản (ví dụ: file Excel .xlsx nhưng bị đổi đuôi thành .csv, hoặc file xuất ra bị lỗi mã hóa UTF-16).
            # Khi đó, trong khối try...except, bạn có thể bắt thêm lỗi pd.errors.ParserError để báo cho người dùng biết file không đúng định dạng CSV chuẩn:
            return TransactionResult(
                status=ImportFileStatus.INVALID,
                error_message=f"Xử lý thất bại! Lý do: {str(val_error)}"
            )
        except Exception as e:
            # Hứng các lỗi hệ thống bất ngờ khác (mất kết nối, file hỏng nặng...)
            return TransactionResult(
                status=ImportFileStatus.SYSTEM_ERROR,
                error_message=f"Lỗi hệ thống chưa xác định: {str(e)}"
            )
        
    def clean_transaction_prime(self, df_raw: pd.DataFrame) -> pd.DataFrame:
        df = df_raw
        # 1. Tách các cột bị gộp (bao gồm cả source_area và destination_area)
        df[['transaction_date', 'user_raw']] = df['transaction_date_user'].str.split('\n', n=1, expand=True)
        df[['user', 'full_name']] = df['user_raw'].str.strip().str.split(None, n=1, expand=True)
        df[['activity', 'operation']] = df['activity_operation'].str.split('\n', n=1, expand=True)
        df[['source_location', 'destination_location']] = df['source_location_destination_location'].str.split('\n', n=1, expand=True)
        df[['source_area', 'destination_area']] = df['source_area_destination_area'].str.split('\n', n=1, expand=True)

        # 2. Cắt sạch =" và " ở cột LPN
        df['lpn_destination_lpn'] = df['lpn_destination_lpn'].str.strip('=" \n\r\t')

        col_get = [
            "transaction_date", "item", "quantity", "move_uom", 
            "lpn_destination_lpn", "activity", "operation", 
            "source_location", "destination_location", 
            "source_area", "destination_area",
            "user", "full_name", "warehouse", "move_reference"
        ]
        df = df[col_get].copy()

        # 3. Dọn sạch \n, khoảng trắng và chữ 'None' thành NaN
        for col in df.select_dtypes(include='object').columns:
            s = df[col].str.replace('\n', ' ', regex=False).str.strip()
            df[col] = s.mask((s == '') | (s == 'None'), np.nan)

        # 4. Chuyển định dạng ngày giờ (báo lỗi rõ ràng nếu file sai định dạng ngày)
        try:
            df['transaction_date'] = pd.to_datetime(df['transaction_date'], format='%m/%d/%Y %I:%M:%S %p')
        except ValueError:
            raise ValueError("Cột 'Transaction Date' không đúng định dạng MM/DD/YYYY HH:MM:SS AM/PM.")

        # 5. Chuẩn hóa activity, operation sang chữ thường + gạch dưới rồi ép category
        for col in ['activity', 'operation']:
            df[col] = (
                df[col].str.strip().str.lower().str.replace(r'[\s-]+', '_', regex=True).astype('category')
            )

        # 6. Loại bỏ các activity không tính KPI
        exclude_activities = [
            'location_allocate_to_empty_clear_automatic', 'location_status_change',
            'identify_against_work_order', 'logical_movement', 'location_override',
            'transport_equipment_loading', 'transport_equipment/planned_inbound_order_changed',
            'undirected_partial_inventory_move', 'location_allocate_to_empty_set_automatic',
            'inventory_identifier_changed', 'unpick', 'uc_workflow',
            'lot_supplier_changed', 'lot_date_changed', 'change_item_lot',
            'outbound_order_line_created', 'shipment_assigned_to_stop',
            'shipment_changed', 'shipment_line_changed', 'shipment_line_created',
            'stop_assigned_to_load', 'cancel_pick', 'transport_equipment_checked_in',
            'transport_equipment_created', 'transport_equipment_dispatched', 'transport_equipment_closed',
            'master_receipt_close', 'transport_equipment_moved', 'identify_w/o_order', 'wqso_change_priority',
            'outbound_order_created', 'shipment_created', 'create_item_lot', 'wqso_change_assigned_user'
        ]
        df = df[~df['activity'].isin(exclude_activities)].reset_index(drop=True)

        # 7. Gộp dòng trung gian iPad/RF (kéo luôn cả source_area thật từ bước Pick up)
        df = df.sort_values(['lpn_destination_lpn', 'transaction_date', 'quantity']).reset_index(drop=True)

        is_src_rf = df['source_location'].str.len() >= 9
        is_dest_rf = df['destination_location'].str.len() >= 9

        df['real_source'] = df['source_location'].mask(is_src_rf)
        df['real_source_area'] = df['source_area'].mask(is_src_rf)
        df['pickup_time'] = df['transaction_date'].mask(is_src_rf)

        grp = df.groupby(['lpn_destination_lpn', 'user'], observed=True)
        df['source_location'] = grp['real_source'].ffill().fillna(df['source_location'])
        df['source_area'] = grp['real_source_area'].ffill().fillna(df['source_area'])
        df['pickup_time'] = grp['pickup_time'].ffill().fillna(df['transaction_date'])

        df = df.rename(columns={'transaction_date': 'deposit_time'})
        df.drop(columns=['real_source', 'real_source_area'], inplace=True)

        df = df[
            (~is_dest_rf) & 
            (df['source_location'] != df['destination_location'])
        ].reset_index(drop=True)

        # 8. Tính thời gian di chuyển & sắp xếp lại vị trí 2 cột mới
        df['duration_sec'] = (df['deposit_time'] - df['pickup_time']).dt.total_seconds()
        
        pickup = df.pop('pickup_time')
        duration = df.pop('duration_sec')
        pos = df.columns.get_loc('deposit_time')
        df.insert(pos, 'pickup_time', pickup)
        df.insert(pos + 2, 'duration_sec', duration)

        # df.to_excel("clean_transaction_prime.xlsx", index=False)
        return df

    def build_pallet_moves(self, df_direct_moves: pd.DataFrame, force_recompute: bool = False):
        """Chỉ tính toán self.pallet_moves đúng 1 lần duy nhất trừ khi có dữ liệu mới."""
        if self.pallet_moves is not None and not force_recompute:
            return self.pallet_moves

        if df_direct_moves is None or df_direct_moves.empty:
            self.pallet_moves = pd.DataFrame()
            return self.pallet_moves

        df = df_direct_moves
        df['quantity'] = pd.to_numeric(df['quantity'], errors='coerce').fillna(0)
        df['work_date'] = df['deposit_time'].dt.date

        self.pallet_moves = (
            df.groupby(
                ['work_date', 'user', 'full_name', 'deposit_time', 'lpn_destination_lpn'],
                as_index=False,
                dropna=False,
                observed=True
            )
            .agg(
                total_qty=('quantity', 'sum'),
                move_duration=('duration_sec', 'max')
            )
        )
        return self.pallet_moves

    def _aggregate_kpi(
        self, 
        df_pallet_moves: pd.DataFrame, 
        group_cols: list, 
        pallet_col_name: str, 
        qty_col_name: str, 
        sort_cols: list, 
        ascending: list
    ) -> TransactionResult:
        try:
            if df_pallet_moves is None or df_pallet_moves.empty:
                return TransactionResult(
                    status=ImportFileStatus.INVALID,
                    error_message="Chưa có dữ liệu pallet moves để thống kê KPI."
                )

            df_kpi = (
                df_pallet_moves.groupby(group_cols, as_index=False, dropna=False, observed=True)
                .agg(**{
                    pallet_col_name: ('lpn_destination_lpn', 'count'),
                    qty_col_name: ('total_qty', 'sum'),
                    'avg_duration_sec': ('move_duration', 'mean')
                })
                .sort_values(sort_cols, ascending=ascending)
                .reset_index(drop=True)
            )
            df_kpi['avg_duration_sec'] = df_kpi['avg_duration_sec'].round(1)

            return TransactionResult(
                status=ImportFileStatus.SUCCESS,
                data=df_kpi
            )
        except Exception as e:
            return TransactionResult(
                status=ImportFileStatus.SYSTEM_ERROR,
                error_message=f"Lỗi tổng hợp báo cáo KPI: {str(e)}"
            )

    def report_kpi_by_user(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
        return self._aggregate_kpi(
            df_pallet_moves=df_pallet_moves,
            group_cols=['user', 'full_name'],
            pallet_col_name='total_pallets',
            qty_col_name='total_quantity',
            sort_cols=['total_pallets'],
            ascending=[False]
        )

    def report_kpi_by_user_date(self, df_pallet_moves: pd.DataFrame) -> TransactionResult:
        return self._aggregate_kpi(
            df_pallet_moves=df_pallet_moves,
            group_cols=['work_date', 'user', 'full_name'],
            pallet_col_name='daily_pallets',
            qty_col_name='daily_quantity',
            sort_cols=['work_date', 'daily_pallets'],
            ascending=[True, False]
        )

    # def report_kpi(self):
    #     # THỐNG KÊ
    #     # Chuẩn hóa dữ liệu về cấp độ 1 Lượt di chuyển Pallet
    #     # tránh việc 1 pallet chứa 2 dòng chi tiết bị tính thành 2 lượt hoặc cộng trùng thời gian di chuyển
    #     # Bước 1
    #     # 1. Đảm bảo quantity là kiểu số và tạo cột ngày (date)
    #     self.df_trans_user_statistic['quantity'] = pd.to_numeric(self.df_trans_user_statistic['quantity'], errors='coerce').fillna(0)
    #     self.df_trans_user_statistic['work_date'] = self.df_trans_user_statistic['deposit_time'].dt.date

    #     # 2. Gom các dòng chi tiết cùng 1 lượt di chuyển pallet thành 1 lượt chuẩn
    #     # (Cùng ngày, cùng nhân viên, cùng thời điểm hạ hàng và cùng mã LPN)
    #     self.pallet_moves = (
    #         self.df_trans_user_statistic.groupby(['work_date', 'user', 'full_name', 'deposit_time', 'lpn_destination_lpn'], as_index=False, dropna=False)
    #         .agg(
    #             total_qty=('quantity', 'sum'),          # Tổng số lượng hàng trên pallet đó
    #             move_duration=('duration_sec', 'max')   # Thời gian di chuyển của lượt pallet đó (không bị nhân đôi)
    #         )
    #     )
    # def report_kpi_by_user(self):
    #     self.report_kpi()
    #     # Bước 2
    #     # Báo cáo tổng hợp theo từng nhân viên (user, full_name)
    #     # Từ bảng pallet_moves đã chuẩn hóa ở trên, bạn tính tổng số lượt pallet, tổng sản lượng hàng hóa và thời gian xử lý trung bình cho từng nhân viên
    #     kpi_by_user = (
    #         self.pallet_moves.groupby(['user', 'full_name'], as_index=False, dropna=False)
    #         .agg(
    #             total_pallets=('lpn_destination_lpn', 'count'), # Tổng số lượt di chuyển pallet
    #             total_quantity=('total_qty', 'sum'),            # Tổng sản lượng (quantity)
    #             avg_duration_sec=('move_duration', 'mean')      # Thời gian trung bình 1 lượt (giây)
    #         )
    #         .sort_values('total_pallets', ascending=False)
    #         .reset_index(drop=True)
    #     )

    #     # Làm tròn thời gian trung bình 1 chữ số thập phân cho dễ nhìn
    #     kpi_by_user['avg_duration_sec'] = kpi_by_user['avg_duration_sec'].round(1)
    #     return kpi_by_user
    
    # def report_kpi_by_user_date(self):
    #     self.report_kpi()
    #     # Bước 3: Báo cáo sản lượng theo ngày của từng user
    #     # Cách A: Bảng chi tiết từng ngày của mỗi user
    #     kpi_by_user_date = (
    #         self.pallet_moves.groupby(['work_date', 'user', 'full_name'], as_index=False, dropna=False)
    #         .agg(
    #             daily_pallets=('lpn_destination_lpn', 'count'),
    #             daily_quantity=('total_qty', 'sum'),
    #             avg_duration_sec=('move_duration', 'mean')
    #         )
    #         .sort_values(['work_date', 'daily_pallets'], ascending=[True, False])
    #         .reset_index(drop=True)
    #     )
    #     kpi_by_user_date['avg_duration_sec'] = kpi_by_user_date['avg_duration_sec'].round(1)

    #     return kpi_by_user_date

#==========================================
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