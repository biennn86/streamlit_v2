import streamlit as st
import pandas as pd
from utils.constants import StatusBorder
from views.components.sidebar_menu_trans import *
from views.pages.base_streamlit_view import *
from models.transaction_prime_model import TransactionModel
from controllers.transaction_controller import TransactionController

from config.settings import AppConfig
from views.style.style_css import load_custom_css

class TransactionView(BaseStreamlitView):
    def __init__(self):
        transaction_model = TransactionModel()
        self.transaction_controller = TransactionController(transaction_model)

    def import_trans_prime_csv_controler(self):
        link_ton_kho_csv = import_trans_prime_csv()
        status_file_uploader_trans = self.transaction_controller.state.get(AppConfig.StateKeys.FILE_UPLOADER_TRANS_PRIME, False)
        if all([link_ton_kho_csv, status_file_uploader_trans]):
            is_valid, meesage = self.transaction_controller.import_files_trans_prime(link_ton_kho_csv)
            if is_valid:
                self.show_success(message=meesage)
            else:
                self.show_error(message=meesage)
                st.stop()

    def render(self):
        tab_transation, tab_transation_detail = st.tabs(["Transaction", "Transaction Detail"])

        with tab_transation:
            self.render_tab_transaction()

        with tab_transation_detail:
            pass

    def render_tab_transaction(self):
        self.import_trans_prime_csv_controler()
        if sidebar_button_transaction():
            kpi_user = self.transaction_controller.controller_report_trans_kpi_by_user()
            kpi_user_date = self.transaction_controller.controller_report_trans_kpi_by_user_date()
            print(kpi_user)
            #Create layout bin to bin
            cont_transaction = st.container(border=StatusBorder.BORDER.value)
            with cont_transaction:
                cont_kpi_user = st.container(border=StatusBorder.BORDER.value)
                cont_kpi_user_date = st.container(border=StatusBorder.BORDER.value)
                with cont_kpi_user:
                    st.dataframe(kpi_user, hide_index=False, height=500, use_container_width=True)
                with cont_kpi_user_date:
                    st.dataframe(kpi_user_date, hide_index=False, height=500, use_container_width=True)