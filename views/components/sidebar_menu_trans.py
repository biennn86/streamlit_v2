import streamlit as st
from core.app_manager import AppManager
from config.settings import AppConfig

def handle_new_import_trans_prime():
    #Thay đổi trạng thái file upload từ mặc định False thành True khi có upload file mới
    AppManager().state.set(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, True)
    # print(f"Status file_uploader sau khi onchange: {AppManager().state.get(AppConfig.StateKeys.FILE_UPLOADER, 'Bien')}")
    # Thay đổi trạng thái show_transaction_report để khi chọn file import transaction mới thì code không tự chạy khi chưa click button Run Transaction
    AppManager().state.set("show_transaction_report", False)

    #Xử lý khi import file mới
    current_key = f"file_uploader_trans_{AppManager().state.get(AppConfig.StateKeys.UPLOAD_ID_TRANS_PRIME)}"
    # Lấy dữ liệu file người dùng vừa chọn từ widget hiện tại
    new_files = AppManager().state.get(current_key, [])
    if new_files:
        # Lấy danh sách tên file hiện tại vừa import
        # current_file_names = [f.name for f in new_files]
        #Nếu danh sách file này KHÁC hoàn toàn với danh sách file của lần import trước
        # last_files = AppManager().state.get(AppConfig.StateKeys.LAST_PROCESSED_FILES, [])
        # if current_file_names != last_files: #AppConfig.StateKeys.LAST_PROCESSED_FILES:
        # Cập nhật danh sách lịch sử mới
        #AppManager().state.set(AppConfig.StateKeys.LAST_PROCESSED_FILES, current_file_names)
        # Cất file vào biến lưu trữ độc lập
        AppManager().state.set(AppConfig.StateKeys.CURRENT_FILE_TRANS_PRIME, new_files)
        # Tăng ID ngay tại đây để widget tự động đổi sang key mới ở dòng dưới
        AppManager().state.set(AppConfig.StateKeys.UPLOAD_ID_TRANS_PRIME, AppManager().state.get(AppConfig.StateKeys.UPLOAD_ID_TRANS_PRIME, 0) + 1)

def import_trans_prime_csv():
    # Tạo key động cho lần import hiện tại
    current_uploader_key = f"file_uploader_trans_{AppManager().state.get(AppConfig.StateKeys.UPLOAD_ID_TRANS_PRIME)}"
    with st.sidebar:
        with st.expander('Import File Inventory'):
            st.file_uploader('Choose File Inventory Prime CSV',
                                accept_multiple_files=True,
                                key=current_uploader_key,
                                type=["csv", "xlsx", "xlsm"],
                                on_change=handle_new_import_trans_prime)
    if AppManager().state.get(AppConfig.StateKeys.CURRENT_FILE_TRANS_PRIME, []):
        files_to_process = AppManager().state.get(AppConfig.StateKeys.CURRENT_FILE_TRANS_PRIME, [])
        return files_to_process

def sidebar_button_transaction():
    with st.sidebar:
        with st.expander('Run Transcation'):
            return st.button('Run Transcation')

