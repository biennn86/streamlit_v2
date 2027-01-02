import streamlit as st
import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

class TransactionCharts:
    @staticmethod
    def plot_shift_performance(df_shift: pd.DataFrame) -> go.Figure:
        """Tab 1: Biểu đồ kết hợp Tổng Pallet (Cột) & Năng suất TB PL/giờ (Đường) theo Ca."""
        if df_shift.empty:
            return go.Figure()

        # Gom nhóm theo ca làm việc nếu người dùng đang chọn nhiều ngày
        df_plot = (
            df_shift.groupby("ca_lam_viec", as_index=False)
            .agg(
                tong_pallet=("tong_pallet", "sum"),
                nang_suat_tb=("nang_suat_tb_pallet_gio", "mean")
            )
            .sort_values("tong_pallet", ascending=False)
        )

        fig = make_subplots(specs=[[{"secondary_y": True}]])

        fig.add_trace(
            go.Bar(
                x=df_plot["ca_lam_viec"],
                y=df_plot["tong_pallet"],
                name="Tổng số Pallet",
                marker_color="#2563eb",
                text=df_plot["tong_pallet"],
                textposition="outside"
            ),
            secondary_y=False
        )

        fig.add_trace(
            go.Scatter(
                x=df_plot["ca_lam_viec"],
                y=df_plot["nang_suat_tb"].round(1),
                name="Năng suất TB (PL/giờ)",
                mode="lines+markers+text",
                text=df_plot["nang_suat_tb"].round(1),
                textposition="top center",
                line=dict(color="#f59e0b", width=3),
                marker=dict(size=8)
            ),
            secondary_y=True
        )

        fig.update_layout(
            title="Sản lượng Pallet & Năng suất Trung bình theo Ca làm việc",
            title_x=0.5,
            title_xanchor="center",
            height=400,
            margin=dict(l=20, r=20, t=50, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            hovermode="x unified"
        )
        fig.update_yaxes(title_text="Tổng số Pallet", secondary_y=False)
        fig.update_yaxes(title_text="Năng suất (PL/giờ)", secondary_y=True, showgrid=False)
        return fig

    @staticmethod
    def plot_top_staff(df_staff: pd.DataFrame, top_n: int = 15) -> go.Figure:
        """Tab 2: Biểu đồ thanh ngang Top Nhân viên có sản lượng & năng suất cao nhất."""
        if df_staff.empty:
            return go.Figure()

        df_plot = (
            df_staff.groupby(["user_id", "user_name"], as_index=False)
            .agg(
                tong_pallet=("tong_so_pallet", "sum"),
                nang_suat_tb=("nang_suat_pallet_gio", "mean"),
                tong_chuyen=("tong_so_chuyen_xe", "sum")
            )
            .sort_values("tong_pallet", ascending=True)
            .tail(top_n)
        )
        df_plot["label"] = df_plot["user_id"] + " - " + df_plot["user_name"]

        fig = px.bar(
            df_plot,
            x="tong_pallet",
            y="label",
            orientation="h",
            color="nang_suat_tb",
            color_continuous_scale="Blues",
            text="tong_pallet",
            hover_data={"tong_chuyen": True, "nang_suat_tb": ":.1f", "label": False},
            labels={
                "tong_pallet": "Tổng số Pallet",
                "label": "Nhân viên",
                "nang_suat_tb": "Năng suất (PL/giờ)",
                "tong_chuyen": "Tổng chuyến xe"
            },
            title=f"Top {len(df_plot)} Nhân sự dẫn đầu sản lượng Pallet (Màu sắc thể hiện tốc độ PL/giờ)"
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(height=450, margin=dict(l=20, r=40, t=50, b=20), title_x=0.5, title_xanchor="center")

        # Thêm config trục x. 02/01/2027
        # Nới rộng trục X thêm 1% + tắt cắt chữ
        fig.update_traces(textposition="outside", cliponaxis=False)
        # Nới rộng trục X thêm 1% so với giá trị lớn nhất để chữ bên ngoài luôn thoáng
        max_val = df_plot["tong_pallet"].max() if not df_plot.empty else 0
        fig.update_xaxes(range=[0, max_val * 1.05])
        return fig

    @staticmethod
    def plot_hourly_workload(df_hourly: pd.DataFrame) -> go.Figure:
        """Tab 3: Biểu đồ cột chồng nhịp độ xử lý hàng hóa theo từng khung giờ (0h - 23h)."""
        if df_hourly.empty:
            return go.Figure()

        task_cols = [c for c in df_hourly.columns if c not in ["hour", "tong_pallet_xu_ly"]]
        df_melted = df_hourly.melt(
            id_vars=["hour"],
            value_vars=task_cols,
            var_name="Nhom_Nghiep_Vu",
            value_name="So_Pallet"
        )

        fig = px.bar(
            df_melted,
            x="hour",
            y="So_Pallet",
            color="Nhom_Nghiep_Vu",
            title="Nhịp độ tải trọng kho theo từng khung giờ trong ngày",
            labels={"hour": "Khung giờ (0h - 23h)", "So_Pallet": "Số lượng Pallet", "Nhom_Nghiep_Vu": "Nhóm việc"},
            color_discrete_sequence=px.colors.qualitative.Set2
        )
        fig.update_xaxes(dtick=1)
        fig.update_layout(
            title_x=0.5,
            title_xanchor="center",
            height=420,
            margin=dict(l=20, r=20, t=50, b=20),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
            hovermode="x unified"
        )
        return fig

    @staticmethod
    def plot_area_flows(df_area: pd.DataFrame, top_n: int = 12) -> go.Figure:
        """Tab 4: Biểu đồ Top các tuyến di chuyển (Source Area -> Dest Area) sôi động nhất."""
        if df_area.empty:
            return go.Figure()

        df_plot = df_area.head(top_n).copy()
        df_plot["route"] = df_plot["src_area"].fillna("N/A") + " ➔ " + df_plot["dest_area"].fillna("N/A")
        df_plot = df_plot.sort_values("tong_so_pallet", ascending=True)

        fig = px.bar(
            df_plot,
            x="tong_so_pallet",
            y="route",
            color="task_group",
            orientation="h",
            text="tong_so_pallet",
            hover_data={"tong_so_chuyen": True, "tg_chay_tb_sec": True},
            title=f"Top {len(df_plot)} tuyến luân chuyển hàng hóa giữa các khu vực",
            labels={
                "tong_so_pallet": "Tổng số Pallet",
                "route": "Tuyến khu vực",
                "task_group": "Nhóm nghiệp vụ",
                "tong_so_chuyen": "Số chuyến",
                "tg_chay_tb_sec": "TG chạy TB (giây)"
            }
        )
        fig.update_traces(textposition="outside")
        fig.update_layout(height=420, margin=dict(l=20, r=40, t=50, b=20), title_x=0.5, title_xanchor="center")
        return fig

    @staticmethod
    def plot_problem_items(df_problem: pd.DataFrame, top_n: int = 10) -> go.Figure:
        """Tab 5: Biểu đồ Top mã hàng (Item) phát sinh lỗi PROBLEM nhiều nhất."""
        if df_problem.empty:
            return go.Figure()

        df_plot = (
            df_problem.groupby("item", as_index=False)
            .agg(so_pallet_loi=("so_pallet_loi", "sum"))
            .sort_values("so_pallet_loi", ascending=True)
            .tail(top_n)
        )
        # Ép kiểu chuỗi rõ ràng để không bị hiểu nhầm là số
        df_plot["item"] = df_plot["item"].astype(str)

        fig = px.bar(
            df_plot,
            x="so_pallet_loi",
            y="item",
            orientation="h",
            text="so_pallet_loi",
            color_discrete_sequence=["#ef4444"],
            labels={"so_pallet_loi": "Số Pallet lỗi", "item": "Mã hàng (Item)"}
        )
        fig.update_traces(textposition="outside")
        
        # Khóa cứng trục Y là dạng danh mục (category) và căn giữa tiêu đề
        fig.update_yaxes(type="category")
        fig.update_layout(
            title=dict(
                text=f"Top {len(df_plot)} mã hàng (Item) đưa vào khu vực PROBLEM nhiều nhất",
                x=0.5,
                xanchor="center"
            ),
            height=400,
            margin=dict(l=20, r=40, t=50, b=20)
        )
        return fig

    @staticmethod
    def plot_ot_vs_volume_trend(df_eff: pd.DataFrame) -> go.Figure:
        """Tab 8 (Biểu đồ 1): So sánh Giờ chuẩn + Giờ OT (Cột chồng) với Sản lượng Pallet (Đường) theo ngày."""
        if df_eff.empty:
            return go.Figure()

        fig = make_subplots(specs=[[{"secondary_y": True}]])

        # Cột giờ làm chuẩn
        fig.add_trace(
            go.Bar(
                x=df_eff["shift_date"],
                y=df_eff["tong_gio_chuan"],
                name="Giờ công chuẩn (h)",
                marker_color="#3b82f6"
            ),
            secondary_y=False
        )

        # Cột chồng giờ tăng ca (OT)
        fig.add_trace(
            go.Bar(
                x=df_eff["shift_date"],
                y=df_eff["tong_gio_ot"],
                name="Giờ tăng ca OT (h)",
                marker_color="#ef4444",
                text=df_eff["ty_le_ot_pct"].apply(lambda v: f"{v}% OT" if v > 0 else ""),
                textposition="inside"
            ),
            secondary_y=False
        )

        # Đường sản lượng Pallet
        fig.add_trace(
            go.Scatter(
                x=df_eff["shift_date"],
                y=df_eff["tong_pallet"],
                name="Tổng sản lượng (Pallet)",
                mode="lines+markers+text",
                text=df_eff["tong_pallet"],
                textposition="top center",
                line=dict(color="#10b981", width=3),
                marker=dict(size=9)
            ),
            secondary_y=True
        )

        fig.update_layout(
            barmode="stack",
            title=dict(
                text="Tương quan Sản lượng Pallet vs. Tổng Giờ công & Giờ Tăng ca (OT) theo Ngày",
                x=0.5,
                xanchor="center"
            ),
            height=430,
            margin=dict(l=20, r=20, t=60, b=30),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
            hovermode="x unified"
        )
        fig.update_xaxes(type="category", title_text="Ngày Ca Làm Việc")
        fig.update_yaxes(title_text="Tổng Giờ Công (Giờ)", secondary_y=False)
        fig.update_yaxes(title_text="Tổng Sản Lượng (Pallet)", secondary_y=True, showgrid=False)
        return fig

    @staticmethod
    def plot_same_volume_comparison(df_eff: pd.DataFrame) -> go.Figure:
        """Tab 8 (Biểu đồ 2): Phân tích các ngày cùng mức sản lượng nhưng chênh lệch Giờ công & Nhân sự."""
        if df_eff.empty:
            return go.Figure()

        fig = px.scatter(
            df_eff,
            x="tong_pallet",
            y="tong_gio_cong",
            size="tong_nhan_su",
            color="ty_le_ot_pct",
            text="shift_date",
            color_continuous_scale="YlOrRd",
            hover_data={
                "shift_date": True,
                "tong_nhan_su": True,
                "nhan_su_tang_ca": True,
                "tong_gio_ot": ":.1f",
                "gio_cong_tren_100_pl": ":.2f",
                "tb_pallet_moi_chuyen": ":.2f",
                "tong_phut_loss_15p": ":.1f"
            },
            labels={
                "tong_pallet": "Tổng Sản Lượng (Pallet)",
                "tong_gio_cong": "Tổng Giờ Công Thực Tế (Giờ)",
                "tong_nhan_su": "Số Nhân Sự",
                "ty_le_ot_pct": "Tỷ lệ OT (%)",
                "gio_cong_tren_100_pl": "Giờ công / 100 PL",
                "tb_pallet_moi_chuyen": "TB Pallet / Chuyến",
                "tong_phut_loss_15p": "Tổng phút nghỉ loss >15p"
            }
        )
        fig.update_traces(textposition="top center")
        fig.update_layout(
            title=dict(
                text="Ma trận Hiệu suất: Cùng Sản lượng (Trục X) nhưng Chênh lệch Giờ công (Trục Y) & Tỷ lệ OT (Màu)",
                x=0.5,
                xanchor="center"
            ),
            height=430,
            margin=dict(l=20, r=20, t=60, b=30)
        )
        return fig
    
    @staticmethod
    def plot_staff_discipline(df_staff: pd.DataFrame, top_n: int = 15) -> go.Figure:
        """Tab 2 (Biểu đồ 2): Phân tích kỷ luật thời gian (Vào trễ, Nghỉ sớm, Thời gian chết >15p)."""
        if df_staff.empty:
            return go.Figure()
        # Gom nhóm theo nhân viên và tính tổng các loại thời gian thất thoát
        df_plot = (
            df_staff.groupby(["user_id", "user_name"], as_index=False)
            .agg(
                phut_vao_tre=("phut_vao_viec_tre", "sum"),
                phut_nghi_som=("phut_nghi_som", "sum"),
                phut_loss_15p=("tong_phut_nghi_tren_15p", "sum")
            )
        )
        df_plot["tong_phut_mat"] = df_plot["phut_vao_tre"] + df_plot["phut_nghi_som"] + df_plot["phut_loss_15p"]
        
        # Chỉ lấy Top nhân viên có tổng thời gian thất thoát lớn nhất (> 0)
        df_plot = (
            df_plot[df_plot["tong_phut_mat"] > 0]
            .sort_values("tong_phut_mat", ascending=False)
            .head(top_n)
        )

        if df_plot.empty:
            return go.Figure()

        df_plot["label"] = df_plot["user_id"] + " - " + df_plot["user_name"]

        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=df_plot["label"],
            y=df_plot["phut_vao_tre"].round(1),
            name="Vào việc trễ (phút)",
            marker_color="#f59e0b"
        ))
        fig.add_trace(go.Bar(
            x=df_plot["label"],
            y=df_plot["phut_nghi_som"].round(1),
            name="Nghỉ sớm (phút)",
            marker_color="#3b82f6"
        ))
        fig.add_trace(go.Bar(
            x=df_plot["label"],
            y=df_plot["phut_loss_15p"].round(1),
            name="Thời gian loss >15p (phút)",
            marker_color="#ef4444"
        ))

        fig.update_layout(
            barmode="group",
            title=dict(
                text=f"Top {len(df_plot)} Nhân sự có thời gian thất thoát / kỷ luật giờ giấc cao nhất",
                x=0.5,
                xanchor="center"
            ),
            xaxis_title="Nhân viên",
            yaxis_title="Tổng số phút",
            height=450,
            margin=dict(l=20, r=20, t=60, b=40),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
            hovermode="x unified"
        )
        return fig

    @staticmethod
    def plot_position_performance(df_pos: pd.DataFrame) -> go.Figure:
        """Biểu đồ so sánh Tổng Pallet (Cột) & Năng suất thực tế PL/giờ (Đường) theo Vị trí làm việc."""
        if df_pos.empty:
            return go.Figure()

        df_plot = (
            df_pos.groupby("vi_tri", as_index=False)
            .agg(
                tong_pallet=("tong_pallet", "sum"),
                tong_gio=("tong_gio_cong", "sum"),
                so_nhan_su=("so_nhan_su", "max")
            )
            .sort_values("tong_pallet", ascending=False)
        )
        df_plot["nang_suat_tb"] = np.where(
            df_plot["tong_gio"] > 0,
            (df_plot["tong_pallet"] / df_plot["tong_gio"]).round(1),
            0.0
        )

        fig = make_subplots(specs=[[{"secondary_y": True}]])
        fig.add_trace(
            go.Bar(
                x=df_plot["vi_tri"],
                y=df_plot["tong_pallet"],
                name="Tổng Sản Lượng (Pallet)",
                marker_color="#0ea5e9",
                text=df_plot["tong_pallet"],
                textposition="outside"
            ),
            secondary_y=False
        )
        fig.add_trace(
            go.Scatter(
                x=df_plot["vi_tri"],
                y=df_plot["nang_suat_tb"],
                name="Năng suất Thực tế (PL/giờ)",
                mode="lines+markers+text",
                text=df_plot["nang_suat_tb"],
                textposition="top center",
                line=dict(color="#f97316", width=3),
                marker=dict(size=9)
            ),
            secondary_y=True
        )
        fig.update_layout(
            title=dict(text="So sánh Sản lượng & Năng suất Thực tế theo từng Vị trí làm việc", x=0.5, xanchor="center"),
            height=420,
            margin=dict(l=20, r=20, t=60, b=30),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
            hovermode="x unified"
        )
        fig.update_yaxes(title_text="Tổng số Pallet", secondary_y=False)
        fig.update_yaxes(title_text="Năng suất (PL/giờ)", secondary_y=True, showgrid=False)
        return fig

    @staticmethod
    def get_column_configs() -> dict:
        """Từ điển đổi tên cột sang tiếng Việt có dấu và định dạng số cho st.dataframe."""
        
        return {
            # Nhóm Thời gian & Ca
            "shift_date": st.column_config.TextColumn("Ngày Ca Làm Việc"),
            "ca_lam_viec": st.column_config.TextColumn("Ca Làm Việc"),
            "hour": st.column_config.NumberColumn("Khung Giờ (0-23h)", format="%d"),
            "gio_quet_dau": st.column_config.DatetimeColumn("Giờ Quét Đầu", format="DD/MM/YYYY HH:mm:ss"),
            "gio_quet_cuoi": st.column_config.DatetimeColumn("Giờ Quét Cuối", format="DD/MM/YYYY HH:mm:ss"),
            "tong_gio_hien_dien": st.column_config.NumberColumn("Tổng Giờ Hiện Diện", format="%.2f"),
            "pickup_time": st.column_config.DatetimeColumn("Giờ Nhấc Hàng", format="DD/MM/YYYY HH:mm:ss"),
            "deposit_time": st.column_config.DatetimeColumn("Giờ Hạ Hàng", format="DD/MM/YYYY HH:mm:ss"),
            "bat_dau_lay": st.column_config.DatetimeColumn("Bắt Đầu Lấy", format="HH:mm:ss"),
            "lay_xong": st.column_config.DatetimeColumn("Lấy Xong", format="HH:mm:ss"),
            "bat_dau_ha": st.column_config.DatetimeColumn("Bắt Đầu Hạ", format="HH:mm:ss"),
            "ha_xong": st.column_config.DatetimeColumn("Hạ Xong", format="HH:mm:ss"),

            # Nhóm Nhân sự & Kỷ luật
            "user_id": st.column_config.TextColumn("Mã NV"),
            "user_name": st.column_config.TextColumn("Họ và Tên"),
            "vi_tri": st.column_config.TextColumn("Vị Trí Làm Việc"),
            "so_nhan_su": st.column_config.NumberColumn("Số Nhân Sự"),
            "nhom_viec_chinh": st.column_config.TextColumn("Nhóm Việc Chính"),
            "phut_vao_viec_tre": st.column_config.NumberColumn("Vào Trễ (Phút)"),
            "phut_nghi_som": st.column_config.NumberColumn("Nghỉ Sớm (Phút)"),
            "tb_phut_vao_tre": st.column_config.NumberColumn("TB Vào Trễ"),
            "tb_phut_nghi_som": st.column_config.NumberColumn("TB Nghỉ Sớm"),
            "so_lan_nghi_tren_15p": st.column_config.NumberColumn("Số Lần Nghỉ >15p"),
            "tong_phut_nghi_tren_15p": st.column_config.NumberColumn("Tổng Phút Nghỉ >15p"),
            "tong_phut_loss_tren_15p": st.column_config.NumberColumn("Tổng Phút Loss >15p"),

            # Nhóm Sản lượng & Năng suất
            "trip_id": st.column_config.NumberColumn("Mã Chuyến", format="#%d"),
            "tong_chuyen_quet": st.column_config.NumberColumn("Tổng Số Chuyến"),
            "tb_pallet_moi_luot": st.column_config.NumberColumn("TB Pallet / Chuyến"),
            "tong_so_chuyen": st.column_config.NumberColumn("Tổng Số Chuyến"),
            "tong_so_chuyen_xe": st.column_config.NumberColumn("Tổng Chuyến Xe"),
            "tong_chuyen_xe": st.column_config.NumberColumn("Tổng Chuyến Xe"),
            "tong_pallet": st.column_config.NumberColumn("Tổng Số Pallet"),
            "tong_so_pallet": st.column_config.NumberColumn("Tổng Số Pallet"),
            "tong_pallet_xu_ly": st.column_config.NumberColumn("Tổng Pallet Xử Lý"),
            "so_pallet_tren_chuyen": st.column_config.NumberColumn("Số PL / Chuyến"),
            "nang_suat_pallet_gio": st.column_config.NumberColumn("Năng Suất (PL/Giờ)"),
            "nang_suat_tb_pallet_gio": st.column_config.NumberColumn("Năng Suất TB (PL/Giờ)"),
            "tb_pallet_moi_chuyen": st.column_config.NumberColumn("TB Pallet / Chuyến"),
            "chuyen_cho_4_pallet": st.column_config.NumberColumn("Chuyến Chở 4 PL"),
            "chuyen_quet_don_tren_4_pl": st.column_config.NumberColumn("Nghi Ngờ Quét Dồn (>4 PL)"),
            "nghi_ngo_quet_don": st.column_config.CheckboxColumn("Nghi Quét Dồn"),
            "nghi_tren_15p": st.column_config.CheckboxColumn("Nghỉ >15 Phút"),

            # Nhóm Thời gian chạy & Hàng hóa
            "duration_sec": st.column_config.NumberColumn("Thời Gian Thao Tác (sec)",),
            "tg_chay_co_tai_sec": st.column_config.NumberColumn("TG Chạy Có Tải (sec)",),
            "tg_chay_co_tai_tb_sec": st.column_config.NumberColumn("TG Chạy Có Tải TB (sec)",),
            "tg_chay_tb_sec": st.column_config.NumberColumn("TG Chạy TB (sec)",),
            "gap_giua_2_chuyen_sec": st.column_config.NumberColumn("Thời Gian Chờ Giữa 2 Chuyến (sec)",),
            "lpn": st.column_config.TextColumn("LPN"),
            "danh_sach_lpn": st.column_config.TextColumn("Danh Sách LPN"),
            "item": st.column_config.TextColumn("Item"),
            "quantity": st.column_config.NumberColumn("Số Lượng"),
            "tong_so_luong": st.column_config.NumberColumn("Tổng Số Lượng"),
            "uom": st.column_config.TextColumn("ĐVT"),
            "so_pallet_loi": st.column_config.NumberColumn("Số Pallet Lỗi"),

            # Nhóm Khu vực & Nghiệp vụ
            "task_group": st.column_config.TextColumn("Nhóm Nghiệp Vụ"),
            "activity": st.column_config.TextColumn("Hoạt Động (Activity)"),
            "operation": st.column_config.TextColumn("Thao Tác (Operation)"),
            "src_area": st.column_config.TextColumn("Khu Vực Nguồn"),
            "dest_area": st.column_config.TextColumn("Khu Vực Đích"),
            "real_src_area": st.column_config.TextColumn("Khu Vực Nguồn"),
            "real_dest_area": st.column_config.TextColumn("Khu Vực Đích"),
            "src_locs": st.column_config.TextColumn("Vị Trí Lấy Hàng"),
            "dest_locs": st.column_config.TextColumn("Vị Trí Hạ Hàng"),
            "real_src_loc": st.column_config.TextColumn("Vị Trí Nguồn"),
            "real_dest_loc": st.column_config.TextColumn("Vị Trí Đích"),

            # Nhóm Phân tích OT & Hiệu suất Nhân lực (Bảng 8)
            "co_tang_ca": st.column_config.CheckboxColumn("Có Tăng Ca"),
            "tong_nhan_su": st.column_config.NumberColumn("Tổng Nhân Sự"),
            "nhan_su_tang_ca": st.column_config.NumberColumn("Nhân Sự Tăng Ca"),
            "tong_gio_cong": st.column_config.NumberColumn("Tổng Giờ Công"),
            "tong_gio_chuan": st.column_config.NumberColumn("Giờ Công Chuẩn"),
            "tong_gio_ot": st.column_config.NumberColumn("Giờ Tăng Ca (OT)"),
            "ty_le_ot_pct": st.column_config.NumberColumn("Tỷ Lệ OT (%)"),
            "nang_suat_thuc_te_pl_gio": st.column_config.NumberColumn("Năng Suất Thực Tế"),
            "gio_cong_tren_100_pl": st.column_config.NumberColumn("Giờ Công / 100 PL"),
            "tong_phut_loss_15p": st.column_config.NumberColumn("Thời Gian Loss >15p"),
            "tong_phut_chet_15p": st.column_config.NumberColumn("Tổng Phút Loss >15p"),
            "tong_phut_tre_som": st.column_config.NumberColumn("Tổng Phút Trễ / Sớm"),
            "gio_ot": st.column_config.NumberColumn("Giờ OT"),
            "gio_chuan": st.column_config.NumberColumn("Giờ Chuẩn"),

            # Định mức KPI nhân viên
            "kpi_muc_tieu_pl_gio": st.column_config.NumberColumn("Định Mức KPI", format="%.1f PL/h"),
            "ty_le_dat_kpi_pct": st.column_config.ProgressColumn(
                "Tỷ Lệ Đạt KPI (%)",
                format="%.1f%%",
                min_value=0,
                max_value=130,
            ),
            "danh_gia_kpi": st.column_config.TextColumn("Đánh Giá KPI"),
        }

'''
    Code ban đầu
    @staticmethod
    def get_column_configs() -> dict:
        """Từ điển đổi tên cột sang tiếng Việt có dấu và định dạng số cho st.dataframe."""
        import streamlit as st
        return {
            # Nhóm Thời gian & Ca
            "shift_date": st.column_config.TextColumn("Ngày Ca Làm Việc"),
            "ca_lam_viec": st.column_config.TextColumn("Ca Làm Việc"),
            "hour": st.column_config.NumberColumn("Khung Giờ (0-23h)", format="%d h"),
            "gio_quet_dau": st.column_config.DatetimeColumn("Giờ Quét Đầu", format="DD/MM/YYYY HH:mm:ss"),
            "gio_quet_cuoi": st.column_config.DatetimeColumn("Giờ Quét Cuối", format="DD/MM/YYYY HH:mm:ss"),
            "tong_gio_hien_dien": st.column_config.NumberColumn("Tổng Giờ Hiện Diện", format="%.2f giờ"),
            "pickup_time": st.column_config.DatetimeColumn("Giờ Nhấc Hàng", format="DD/MM/YYYY HH:mm:ss"),
            "deposit_time": st.column_config.DatetimeColumn("Giờ Hạ Hàng", format="DD/MM/YYYY HH:mm:ss"),
            "bat_dau_lay": st.column_config.DatetimeColumn("Bắt Đầu Lấy", format="HH:mm:ss"),
            "lay_xong": st.column_config.DatetimeColumn("Lấy Xong", format="HH:mm:ss"),
            "bat_dau_ha": st.column_config.DatetimeColumn("Bắt Đầu Hạ", format="HH:mm:ss"),
            "ha_xong": st.column_config.DatetimeColumn("Hạ Xong", format="HH:mm:ss"),

            # Nhóm Nhân sự & Kỷ luật
            "user_id": st.column_config.TextColumn("Mã NV"),
            "user_name": st.column_config.TextColumn("Họ và Tên"),
            "so_nhan_su": st.column_config.NumberColumn("Số Nhân Sự", format="%d người"),
            "nhom_viec_chinh": st.column_config.TextColumn("Nhóm Việc Chính"),
            "phut_vao_viec_tre": st.column_config.NumberColumn("Vào Trễ (Phút)", format="%.1f p"),
            "phut_nghi_som": st.column_config.NumberColumn("Nghỉ Sớm (Phút)", format="%.1f p"),
            "tb_phut_vao_tre": st.column_config.NumberColumn("TB Vào Trễ", format="%.1f p"),
            "tb_phut_nghi_som": st.column_config.NumberColumn("TB Nghỉ Sớm", format="%.1f p"),
            "so_lan_nghi_tren_15p": st.column_config.NumberColumn("Số Lần Nghỉ >15p", format="%d lần"),
            "tong_phut_nghi_tren_15p": st.column_config.NumberColumn("Tổng Phút Nghỉ >15p", format="%.1f p"),
            "tong_phut_chet_tren_15p": st.column_config.NumberColumn("Tổng Phút Chết >15p", format="%.1f p"),

            # Nhóm Sản lượng & Năng suất
            "trip_id": st.column_config.NumberColumn("Mã Chuyến", format="#%d"),
            "tong_so_chuyen": st.column_config.NumberColumn("Tổng Số Chuyến", format="%,d"),
            "tong_so_chuyen_xe": st.column_config.NumberColumn("Tổng Chuyến Xe", format="%,d"),
            "tong_chuyen_xe": st.column_config.NumberColumn("Tổng Chuyến Xe", format="%,d"),
            "tong_pallet": st.column_config.NumberColumn("Tổng Số Pallet", format="%,d"),
            "tong_so_pallet": st.column_config.NumberColumn("Tổng Số Pallet", format="%,d"),
            "tong_pallet_xu_ly": st.column_config.NumberColumn("Tổng Pallet Xử Lý", format="%,d"),
            "so_pallet_tren_chuyen": st.column_config.NumberColumn("Số PL / Chuyến", format="%d PL"),
            "nang_suat_pallet_gio": st.column_config.NumberColumn("Năng Suất (PL/Giờ)", format="%.1f PL/h"),
            "nang_suat_tb_pallet_gio": st.column_config.NumberColumn("Năng Suất TB (PL/Giờ)", format="%.1f PL/h"),
            "tb_pallet_moi_chuyen": st.column_config.NumberColumn("TB Pallet / Chuyến", format="%.2f PL"),
            "chuyen_cho_4_pallet": st.column_config.NumberColumn("Chuyến Chở 4 PL", format="%,d"),
            "chuyen_quet_don_tren_4_pl": st.column_config.NumberColumn("Nghi Ngờ Quét Dồn (>4 PL)", format="%,d"),
            "nghi_ngo_quet_don": st.column_config.CheckboxColumn("Nghi Quét Dồn"),
            "nghi_tren_15p": st.column_config.CheckboxColumn("Nghỉ >15 Phút"),

            # Nhóm Thời gian chạy & Hàng hóa
            "duration_sec": st.column_config.NumberColumn("Thời Gian Thao Tác", format="%.1f giây"),
            "tg_chay_co_tai_sec": st.column_config.NumberColumn("TG Chạy Có Tải", format="%.1f giây"),
            "tg_chay_co_tai_tb_sec": st.column_config.NumberColumn("TG Chạy Có Tải TB", format="%.1f giây"),
            "tg_chay_tb_sec": st.column_config.NumberColumn("TG Chạy TB", format="%.1f giây"),
            "gap_giua_2_chuyen_sec": st.column_config.NumberColumn("Thời Gian Chờ Giữa 2 Chuyến", format="%.1f giây"),
            "lpn": st.column_config.TextColumn("Mã Pallet (LPN)"),
            "danh_sach_lpn": st.column_config.TextColumn("Danh Sách LPN"),
            "item": st.column_config.TextColumn("Mã Hàng (Item)"),
            "quantity": st.column_config.NumberColumn("Số Lượng", format="%,.0f"),
            "tong_so_luong": st.column_config.NumberColumn("Tổng Số Lượng", format="%,.0f"),
            "uom": st.column_config.TextColumn("ĐVT"),
            "so_pallet_loi": st.column_config.NumberColumn("Số Pallet Lỗi", format="%,d"),

            # Nhóm Khu vực & Nghiệp vụ
            "task_group": st.column_config.TextColumn("Nhóm Nghiệp Vụ"),
            "activity": st.column_config.TextColumn("Hoạt Động (Activity)"),
            "operation": st.column_config.TextColumn("Thao Tác (Operation)"),
            "src_area": st.column_config.TextColumn("Khu Vực Nguồn"),
            "dest_area": st.column_config.TextColumn("Khu Vực Đích"),
            "real_src_area": st.column_config.TextColumn("Khu Vực Nguồn"),
            "real_dest_area": st.column_config.TextColumn("Khu Vực Đích"),
            "src_locs": st.column_config.TextColumn("Vị Trí Lấy Hàng"),
            "dest_locs": st.column_config.TextColumn("Vị Trí Hạ Hàng"),
            "real_src_loc": st.column_config.TextColumn("Vị Trí Nguồn"),
            "real_dest_loc": st.column_config.TextColumn("Vị Trí Đích"),

            # Nhóm Phân tích OT & Hiệu suất Nhân lực (Bảng 8)
            "nhan_su_tang_ca": st.column_config.NumberColumn("Nhân Sự Tăng Ca", format="%d người"),
            "tong_gio_cong": st.column_config.NumberColumn("Tổng Giờ Công", format="%.1f giờ"),
            "tong_gio_chuan": st.column_config.NumberColumn("Giờ Công Chuẩn", format="%.1f giờ"),
            "tong_gio_ot": st.column_config.NumberColumn("Giờ Tăng Ca (OT)", format="%.1f giờ"),
            "ty_le_ot_pct": st.column_config.NumberColumn("Tỷ Lệ OT (%)", format="%.1f %%"),
            "nang_suat_thuc_te_pl_gio": st.column_config.NumberColumn("Năng Suất Thực Tế", format="%.1f PL/h"),
            "gio_cong_tren_100_pl": st.column_config.NumberColumn("Giờ Công / 100 PL", format="%.2f giờ"),
            "tong_phut_chet_15p": st.column_config.NumberColumn("Thời Gian Chết >15p", format="%.1f p"),
            "tong_phut_tre_som": st.column_config.NumberColumn("Tổng Phút Trễ / Sớm", format="%.1f p"),
            "gio_ot": st.column_config.NumberColumn("Giờ OT", format="%.2f giờ"),
            "gio_chuan": st.column_config.NumberColumn("Giờ Chuẩn", format="%.2f giờ"),
        }
'''