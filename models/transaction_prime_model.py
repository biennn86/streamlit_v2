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

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class ImportTransactionResult:
    def __init__(self, status: ImportFileStatus, data = None, error_message=None):
        self.status = status  
        self.data = data                
        self.error_message = error_message

class TransactionModel:
    def __init__(self):
        self.df_transaction = pd.DataFrame()
        self.df_trans_user_statistic = pd.DataFrame()

    def read_file_transaction_csv(self, linkfile_trans_csv) -> pd.DataFrame:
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
    
    def read_files_transaction_csv(self, uploadfiles) -> pd.DataFrame:
        list_result = []
        try:
            for file in uploadfiles:
                df_one_file = self.read_file_transaction_csv(file)
                list_result.append(df_one_file)

            if not list_result:
                logger.error(f"Processed read transaction error")
                return ImportTransactionResult(status=ImportFileStatus.INVALID, error_message="Không có file nào được tải lên.")
            
            df_data_final = pd.concat(list_result, ignore_index=True)
            
            self.df_transaction = df_data_final

            return ImportTransactionResult(
                status=ImportFileStatus.SUCCESS,
                data=df_data_final
            )
        except ValueError as val_error:
            # ĐÂY LÀ NƠI HỨNG LỖI INVALID FILE TẬP TRUNG
            # Bất kỳ file nào trong vòng lặp bị lỗi cấu trúc cột, nó sẽ nhảy ngay lập tức vào đây. Kể cả ValueError trong chương trình con
            # Giúp ngắt toán tử concat phía dưới, không làm sập phần mềm.
            return ImportTransactionResult(
                status=ImportFileStatus.INVALID,
                error_message=f"Xử lý thất bại! Lý do: {str(val_error)}"
            )
        except (ValueError, pd.errors.ParserError) as val_error:
            # ile người dùng tải lên không phải file CSV văn bản (ví dụ: file Excel .xlsx nhưng bị đổi đuôi thành .csv, hoặc file xuất ra bị lỗi mã hóa UTF-16).
            # Khi đó, trong khối try...except, bạn có thể bắt thêm lỗi pd.errors.ParserError để báo cho người dùng biết file không đúng định dạng CSV chuẩn:
            return ImportTransactionResult(
                status=ImportFileStatus.INVALID,
                error_message=f"File CSV không đúng định dạng hoặc sai cấu trúc cột! Chi tiết: {str(val_error)}"
            )
        except Exception as e:
            # Hứng các lỗi hệ thống bất ngờ khác (mất kết nối, file hỏng nặng...)
            return ImportTransactionResult(
                status=ImportFileStatus.SYSTEM_ERROR,
                error_message=f"Lỗi hệ thống chưa xác định: {str(e)}"
            )
    def process_transaction(self, df_trans) -> pd.DataFrame:
        df= df_trans.copy()
        # 1. Tách cột & dọn sạch bằng thao tác chuỗi thuần (KHÔNG dùng regex nặng)
        df[['transaction_date', 'user_raw']] = df['transaction_date_user'].str.split('\n', n=1, expand=True)
        df[['user', 'full_name']] = df['user_raw'].str.strip().str.split(None, n=1, expand=True) # split(None) tự tách theo mọi khoảng trắng, không cần regex!
        df[['activity', 'operation']] = df['activity_operation'].str.split('\n', n=1, expand=True)
        df[['source_location', 'destination_location']] = df['source_location_destination_location'].str.split('\n', n=1, expand=True)

        # 2. Cắt sạch =" và " ở 2 đầu bằng .str.strip() (nhanh gấp 10x regex)
        df['lpn_destination_lpn'] = df['lpn_destination_lpn'].str.strip('=" \n\r\t')

        col_get = [
            "transaction_date", "item", "quantity", "move_uom", 
            "lpn_destination_lpn", "activity", "operation", 
            "source_location", "destination_location", "user", 
            "full_name", "warehouse", "move_reference"
        ]
        df = df[col_get]

        # 3. Dọn sạch \n và khoảng trắng bằng thao tác chuỗi thuần
        for col in df.select_dtypes(include='object').columns:
            s = df[col].str.replace('\n', ' ', regex=False).str.strip()
            df[col] = s.mask(s == '', pd.NA)

        # 4. Chuyển định dạng cột transcation_date sang datetime
        df['transaction_date'] = pd.to_datetime(df['transaction_date'], format='%m/%d/%Y %I:%M:%S %p')
        df = df.fillna(np.nan)

        # 5. Chuyển data 2 cột này thành chữ thường
        cols = ['activity', 'operation']
        df[cols] = df[cols].astype('category').apply(
            lambda s: s.cat.rename_categories(
                lambda x: '_'.join(x.strip().lower().split())
            )
        )
        # 6. Loại bỏ nhưng dòng không cần thiết
        # 6.1. Khai báo danh sách các activity cần loại bỏ
        exclude_activities = [
            'location_allocate_to_empty_clear_automatic',
            'location_status_change',
            'identify_against_work_order',
            'logical_movement',
            'transport_equipment_loading',
            'transport_equipment/planned_inbound_order_changed',
            'undirected_partial_inventory_move',
            'location_allocate_to_empty_set_automatic',
            'inventory_identifier_changed',
            'unpick',
            'uc-workflow',
            'lot_supplier_changed',
            'lot_date_changed',
            'change_item_lot',
            'outbound_order_line_created',
            'outbound_order_line_created',
            'shipment_assigned_to_stop',
            'shipment_changed',
            'shipment_line_changed',
            'shipment_line_created',
            'stop_assigned_to_load',
            'cancel_pick',
            'transport_equipment_checked_in',
            'transport_equipment_created',
            'transport_equipment_dispatched',
            'master_receipt_close',
            'transport_equipment_moved',
            'outbound_order_created',
            'shipment_created'
        ]
        # 7. Lọc giữ lại những dòng KHÔNG nằm trong danh sách trên
        df = df[~df['activity'].isin(exclude_activities)].reset_index(drop=True)
        # GỘP DÒNG TRANSACTION BỎ QUA BƯỚC TRUNG GIAN VỊ TRÍ TRÊN IPAD ĐỂ TRÁNH DOUBLE. CÁCH 2
        # Ghép cặp theo cả quantity hoặc dùng groupby theo từng đợt di chuyển
        # Để khắc phục triệt để trường hợp nhiều dòng chi tiết trên cùng 1 pallet xảy ra trong cùng 1 giây,
        # thêm cột quantity (và item nếu cần) vào khóa sắp xếp và điều kiện ghép cặp,
        # hoặc dùng cách kéo source_location thật bằng ffill() (không bị ảnh hưởng bởi thứ tự trong cùng 1 giây):
        df_gop = df.copy()
        # 1. Đảm bảo transaction_date đang ở kiểu datetime và sắp xếp chuẩn
        df_gop['transaction_date'] = pd.to_datetime(df_gop['transaction_date'])
        df_gop = df_gop.sort_values(['lpn_destination_lpn', 'transaction_date', 'quantity']).reset_index(drop=True)

        # 2. Xác định vị trí máy RF (chuỗi >= 9 ký tự)
        is_src_rf = df_gop['source_location'].str.len() >= 9
        is_dest_rf = df_gop['destination_location'].str.len() >= 9

        # 3. Lưu lại vị trí nguồn thật (A) VÀ thời gian nhấc hàng thật (pickup_time) từ bước Pick up
        df_gop['real_source'] = df_gop['source_location'].mask(is_src_rf)
        df_gop['pickup_time'] = df_gop['transaction_date'].mask(is_src_rf)

        # Kéo cả 2 thông tin này từ bước Pick up đắp sang bước Deposit theo nhóm LPN + User
        grp = df_gop.groupby(['lpn_destination_lpn', 'user'])
        df_gop['source_location'] = grp['real_source'].ffill().fillna(df_gop['source_location'])
        df_gop['pickup_time'] = grp['pickup_time'].ffill().fillna(df_gop['transaction_date'])

        # Đổi tên transaction_date thành deposit_time cho rõ nghĩa
        df_gop = df_gop.rename(columns={'transaction_date': 'deposit_time'})
        df_gop.drop(columns=['real_source'], inplace=True)

        # 4. Lọc bỏ các dòng trung gian (đến RF) và dòng quét tại chỗ
        df_final = df_gop[
            (~is_dest_rf) & 
            (df_gop['source_location'] != df_gop['destination_location'])
        ].reset_index(drop=True)

        # 5. Tính tổng thời gian lấy & di chuyển pallet (tính bằng giây)
        df_final['duration_sec'] = (df_final['deposit_time'] - df_final['pickup_time']).dt.total_seconds()
        #6. Chuyển 2 cột pickup_time, duration_sec lên gần deposit_time
        pickup = df_final.pop('pickup_time')
        duration = df_final.pop('duration_sec')

        pos = df_final.columns.get_loc('deposit_time')
        df_final.insert(pos, 'pickup_time', pickup)        # Đặt trước deposit_time
        df_final.insert(pos + 2, 'duration_sec', duration) # Đặt ngay sau deposit_time
        self.df_trans_user_statistic = df_final

    def report_kpi(self):
        # THỐNG KÊ
        # Chuẩn hóa dữ liệu về cấp độ 1 Lượt di chuyển Pallet
        # tránh việc 1 pallet chứa 2 dòng chi tiết bị tính thành 2 lượt hoặc cộng trùng thời gian di chuyển
        # Bước 1
        # 1. Đảm bảo quantity là kiểu số và tạo cột ngày (date)
        self.df_trans_user_statistic['quantity'] = pd.to_numeric(self.df_trans_user_statistic['quantity'], errors='coerce').fillna(0)
        self.df_trans_user_statistic['work_date'] = self.df_trans_user_statistic['deposit_time'].dt.date

        # 2. Gom các dòng chi tiết cùng 1 lượt di chuyển pallet thành 1 lượt chuẩn
        # (Cùng ngày, cùng nhân viên, cùng thời điểm hạ hàng và cùng mã LPN)
        self.pallet_moves = (
            self.df_trans_user_statistic.groupby(['work_date', 'user', 'full_name', 'deposit_time', 'lpn_destination_lpn'], as_index=False, dropna=False)
            .agg(
                total_qty=('quantity', 'sum'),          # Tổng số lượng hàng trên pallet đó
                move_duration=('duration_sec', 'max')   # Thời gian di chuyển của lượt pallet đó (không bị nhân đôi)
            )
        )
    def report_kpi_by_user(self):
        self.report_kpi()
        # Bước 2
        # Báo cáo tổng hợp theo từng nhân viên (user, full_name)
        # Từ bảng pallet_moves đã chuẩn hóa ở trên, bạn tính tổng số lượt pallet, tổng sản lượng hàng hóa và thời gian xử lý trung bình cho từng nhân viên
        kpi_by_user = (
            self.pallet_moves.groupby(['user', 'full_name'], as_index=False, dropna=False)
            .agg(
                total_pallets=('lpn_destination_lpn', 'count'), # Tổng số lượt di chuyển pallet
                total_quantity=('total_qty', 'sum'),            # Tổng sản lượng (quantity)
                avg_duration_sec=('move_duration', 'mean')      # Thời gian trung bình 1 lượt (giây)
            )
            .sort_values('total_pallets', ascending=False)
            .reset_index(drop=True)
        )

        # Làm tròn thời gian trung bình 1 chữ số thập phân cho dễ nhìn
        kpi_by_user['avg_duration_sec'] = kpi_by_user['avg_duration_sec'].round(1)
        return kpi_by_user
    
    def report_kpi_by_user_date(self):
        self.report_kpi()
        # Bước 3: Báo cáo sản lượng theo ngày của từng user
        # Cách A: Bảng chi tiết từng ngày của mỗi user
        kpi_by_user_date = (
            self.pallet_moves.groupby(['work_date', 'user', 'full_name'], as_index=False, dropna=False)
            .agg(
                daily_pallets=('lpn_destination_lpn', 'count'),
                daily_quantity=('total_qty', 'sum'),
                avg_duration_sec=('move_duration', 'mean')
            )
            .sort_values(['work_date', 'daily_pallets'], ascending=[True, False])
            .reset_index(drop=True)
        )
        kpi_by_user_date['avg_duration_sec'] = kpi_by_user_date['avg_duration_sec'].round(1)

        return kpi_by_user_date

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