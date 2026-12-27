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
    
    def import_files_trans_prime(self, link_file)-> Tuple[bool, str]:
        # Nếu người dùng truyền vào một danh sách
        if isinstance(link_file, (list, tuple)):
            result = self.transaction_model.read_files_transaction_csv(link_file)
        else:
            result = self.transaction_model.read_files_transaction_csv([link_file])

        if result.status == ImportFileStatus.SUCCESS:
            #Trả status file_import về False. Để không chạy vào phương thức import trong view nữa
            self.state.set(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
            # Đưa transaction prime vào state
            self.state.transaction_prime = result.data
            return True,  f"Successfully Imported Transaction Prime"
        elif result.status == ImportFileStatus.INVALID:
            return False, result.error_message
        elif result.status == ImportFileStatus.SYSTEM_ERROR:
            return False, result.error_message

    def report_transaction(self) -> pd.DataFrame:
        self.transaction_model.process_transaction(self.state.transaction_prime)

    def controller_report_trans_kpi_by_user(self):
        self.report_transaction()
        return self.transaction_model.report_kpi_by_user()
    
    def controller_report_trans_kpi_by_user_date(self):
        self.report_transaction()
        return self.transaction_model.report_kpi_by_user_date()
