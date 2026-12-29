
import customtkinter as ctk
import tkinter as tk


BG = "#0B1020"
CARD = "#151D32"
CARD_LIGHT = "#1C2740"
PURPLE = "#8B5CF6"
PURPLE_HOVER = "#7C3AED"
TEXT = "#F8FAFC"
MUTED = "#94A3B8"
BORDER = "#26334F"

LEVEL_COLORS = {
    "ERROR": "#EF4444",
    "WARNING": "#F59E0B",
    "INFO": "#22C55E",
    "DEBUG": "#60A5FA"
}


class ReportsLogsFrame(ctk.CTkFrame):

    def __init__(self, master, db_manager, user):
        super().__init__(master, fg_color=BG, corner_radius=0)

        self.db_manager = db_manager
        self.user = user

        self.all_logs = []
        self.selected_filter = "ALL"

        self.setup_ui()
        self.load_logs()

    # -------------------------------------------------
    # MAIN UI
    # -------------------------------------------------

    def setup_ui(self):

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # HEADER

        header = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )
        header.grid(
            row=0,
            column=0,
            padx=22,
            pady=(22, 12),
            sticky="ew"
        )

        header.grid_columnconfigure(0, weight=1)

        title_area = ctk.CTkFrame(
            header,
            fg_color="transparent"
        )
        title_area.grid(row=0, column=0, sticky="w")

        ctk.CTkLabel(
            title_area,
            text="SYSTEM MONITORING",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=PURPLE
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_area,
            text="Reports & Logs",
            font=ctk.CTkFont(size=27, weight="bold"),
            text_color=TEXT
        ).pack(anchor="w", pady=(3, 2))

        ctk.CTkLabel(
            title_area,
            text="Monitor application events, warnings, and errors.",
            font=ctk.CTkFont(size=12),
            text_color=MUTED
        ).pack(anchor="w")

        self.btn_refresh = ctk.CTkButton(
            header,
            text="↻  Refresh",
            command=self.load_logs,
            width=115,
            height=38,
            corner_radius=9,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            font=ctk.CTkFont(size=12, weight="bold")
        )
        self.btn_refresh.grid(
            row=0,
            column=1,
            padx=(10, 0),
            sticky="e"
        )

        # STATISTICS

        self.stats_frame = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )
        self.stats_frame.grid(
            row=1,
            column=0,
            padx=18,
            pady=10,
            sticky="ew"
        )

        for i in range(4):
            self.stats_frame.grid_columnconfigure(i, weight=1)

        self.total_value = self.create_stat_card(
            0, "TOTAL EVENTS", "0", "#A78BFA"
        )

        self.info_value = self.create_stat_card(
            1, "INFORMATION", "0", "#22C55E"
        )

        self.warning_value = self.create_stat_card(
            2, "WARNINGS", "0", "#F59E0B"
        )

        self.error_value = self.create_stat_card(
            3, "ERRORS", "0", "#EF4444"
        )

        # LOG PANEL

        self.log_panel = ctk.CTkFrame(
            self,
            fg_color=CARD,
            corner_radius=16,
            border_width=1,
            border_color=BORDER
        )

        self.log_panel.grid(
            row=2,
            column=0,
            padx=18,
            pady=(8, 18),
            sticky="nsew"
        )

        self.log_panel.grid_columnconfigure(0, weight=1)
        self.log_panel.grid_rowconfigure(2, weight=1)

        # LOG HEADER

        log_header = ctk.CTkFrame(
            self.log_panel,
            fg_color="transparent"
        )
        log_header.grid(
            row=0,
            column=0,
            padx=18,
            pady=(18, 8),
            sticky="ew"
        )

        log_header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            log_header,
            text="Recent Event Audit Trail",
            font=ctk.CTkFont(size=17, weight="bold"),
            text_color=TEXT
        ).grid(row=0, column=0, sticky="w")

        self.lbl_count = ctk.CTkLabel(
            log_header,
            text="0 events",
            font=ctk.CTkFont(size=11),
            text_color=MUTED
        )

        self.lbl_count.grid(
            row=0,
            column=1,
            sticky="e"
        )

        # SEARCH AND FILTER

        filter_frame = ctk.CTkFrame(
            self.log_panel,
            fg_color="transparent"
        )

        filter_frame.grid(
            row=1,
            column=0,
            padx=18,
            pady=8,
            sticky="ew"
        )

        filter_frame.grid_columnconfigure(0, weight=1)

        self.search_entry = ctk.CTkEntry(
            filter_frame,
            placeholder_text="Search log messages...",
            height=36,
            corner_radius=9,
            fg_color=CARD_LIGHT,
            border_color=BORDER,
            text_color=TEXT
        )

        self.search_entry.grid(
            row=0,
            column=0,
            padx=(0, 10),
            sticky="ew"
        )

        self.search_entry.bind(
            "<KeyRelease>",
            lambda event: self.apply_filters()
        )

        self.filter_menu = ctk.CTkOptionMenu(
            filter_frame,
            values=["ALL", "INFO", "WARNING", "ERROR", "DEBUG"],
            command=self.change_filter,
            width=125,
            height=36,
            corner_radius=9,
            fg_color=CARD_LIGHT,
            button_color=PURPLE,
            button_hover_color=PURPLE_HOVER,
            dropdown_fg_color=CARD_LIGHT,
            text_color=TEXT
        )

        self.filter_menu.set("ALL")

        self.filter_menu.grid(
            row=0,
            column=1
        )

        # SCROLLABLE LOG LIST

        self.scroll_logs = ctk.CTkScrollableFrame(
            self.log_panel,
            fg_color="transparent",
            corner_radius=10
        )

        self.scroll_logs.grid(
            row=2,
            column=0,
            padx=12,
            pady=(5, 12),
            sticky="nsew"
        )

    # -------------------------------------------------
    # STATISTICS CARD
    # -------------------------------------------------

    def create_stat_card(self, column, title, value, color):

        card = ctk.CTkFrame(
            self.stats_frame,
            fg_color=CARD,
            corner_radius=13,
            border_width=1,
            border_color=BORDER
        )

        card.grid(
            row=0,
            column=column,
            padx=5,
            pady=5,
            sticky="ew"
        )

        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=MUTED
        ).pack(
            anchor="w",
            padx=15,
            pady=(13, 4)
        )

        value_label = ctk.CTkLabel(
            card,
            text=value,
            font=ctk.CTkFont(size=25, weight="bold"),
            text_color=color
        )

        value_label.pack(
            anchor="w",
            padx=15,
            pady=(0, 13)
        )

        return value_label

    # -------------------------------------------------
    # LOAD LOGS
    # -------------------------------------------------

    def load_logs(self):

        self.btn_refresh.configure(
            state="disabled",
            text="Loading..."
        )

        self.update_idletasks()

        try:

            self.all_logs = self.db_manager.get_logs(
                self.user["id"],
                limit=100
            ) or []

            self.update_statistics()
            self.apply_filters()

        except Exception as e:

            self.show_message(
                "Unable to load logs",
                str(e),
                RED
            )

        finally:

            self.btn_refresh.configure(
                state="normal",
                text="↻  Refresh"
            )

    # -------------------------------------------------
    # UPDATE STATISTICS
    # -------------------------------------------------

    def update_statistics(self):

        total = len(self.all_logs)

        info = sum(
            1 for log in self.all_logs
            if log.get("log_level", "").upper() == "INFO"
        )

        warning = sum(
            1 for log in self.all_logs
            if log.get("log_level", "").upper() == "WARNING"
        )

        error = sum(
            1 for log in self.all_logs
            if log.get("log_level", "").upper() == "ERROR"
        )

        self.total_value.configure(text=str(total))
        self.info_value.configure(text=str(info))
        self.warning_value.configure(text=str(warning))
        self.error_value.configure(text=str(error))

    # -------------------------------------------------
    # FILTER
    # -------------------------------------------------

    def change_filter(self, value):

        self.selected_filter = value
        self.apply_filters()

    def apply_filters(self):

        search_text = self.search_entry.get().strip().lower()

        filtered_logs = []

        for log in self.all_logs:

            level = log.get("log_level", "INFO").upper()
            message = str(log.get("message", ""))

            if self.selected_filter != "ALL":
                if level != self.selected_filter:
                    continue

            if search_text:
                searchable = (
                    message + " " +
                    str(log.get("timestamp", "")) + " " +
                    level
                ).lower()

                if search_text not in searchable:
                    continue

            filtered_logs.append(log)

        self.display_logs(filtered_logs)

    # -------------------------------------------------
    # DISPLAY LOGS
    # -------------------------------------------------

    def display_logs(self, logs):

        for widget in self.scroll_logs.winfo_children():
            widget.destroy()

        self.lbl_count.configure(
            text=f"{len(logs)} events"
        )

        if not logs:

            ctk.CTkLabel(
                self.scroll_logs,
                text="No matching events found.\n\nTry changing your search or filter.",
                font=ctk.CTkFont(size=14),
                text_color=MUTED,
                justify="center"
            ).pack(
                expand=True,
                pady=50
            )

            return

        for log in logs:

            self.create_log_row(log)

    # -------------------------------------------------
    # LOG ROW
    # -------------------------------------------------

    def create_log_row(self, log):

        level = log.get("log_level", "INFO").upper()
        timestamp = log.get("timestamp", "")
        message = log.get("message", "")

        color = LEVEL_COLORS.get(
            level,
            MUTED
        )

        row = ctk.CTkFrame(
            self.scroll_logs,
            fg_color=CARD_LIGHT,
            corner_radius=10,
            border_width=1,
            border_color=BORDER
        )

        row.pack(
            fill="x",
            padx=5,
            pady=4
        )

        row.grid_columnconfigure(2, weight=1)

        # LEVEL INDICATOR

        indicator = ctk.CTkFrame(
            row,
            fg_color=color,
            width=4,
            corner_radius=5
        )

        indicator.grid(
            row=0,
            column=0,
            rowspan=2,
            sticky="ns",
            padx=(8, 8),
            pady=10
        )

        # TIME

        ctk.CTkLabel(
            row,
            text=str(timestamp),
            font=ctk.CTkFont(size=10),
            text_color=MUTED,
            width=145,
            anchor="w"
        ).grid(
            row=0,
            column=1,
            rowspan=2,
            padx=5,
            pady=12,
            sticky="w"
        )

        # MESSAGE

        ctk.CTkLabel(
            row,
            text=str(message),
            font=ctk.CTkFont(size=12),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=500
        ).grid(
            row=0,
            column=2,
            rowspan=2,
            padx=10,
            pady=12,
            sticky="ew"
        )

        # LEVEL BADGE

        badge = ctk.CTkLabel(
            row,
            text=level,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=color,
            fg_color="#26334F",
            corner_radius=6,
            width=75,
            height=25
        )

        badge.grid(
            row=0,
            column=3,
            rowspan=2,
            padx=12,
            pady=10
        )

    # -------------------------------------------------
    # MESSAGE
    # -------------------------------------------------

    def show_message(self, title, message, color):

        ctk.CTkLabel(
            self.scroll_logs,
            text=f"{title}\n{message}",
            font=ctk.CTkFont(size=13),
            text_color=color,
            justify="center",
            wraplength=500
        ).pack(
            expand=True,
            pady=40
        )
