
import os
import json
import customtkinter as ctk
from PIL import Image
from tkinter import filedialog, messagebox


class DatasetManagerFrame(ctk.CTkFrame):

    BG = "#0B1020"
    CARD = "#151D32"
    CARD_HOVER = "#1C2842"
    PURPLE = "#8B5CF6"
    PURPLE_HOVER = "#7C3AED"
    TEXT = "#F1F5F9"
    MUTED = "#94A3B8"
    RED = "#EF4444"

    def __init__(self, master, db_manager, user, sync_coordinator=None):

        super().__init__(master, fg_color=self.BG, corner_radius=0)

        self.db_manager = db_manager
        self.user = user
        self.sync_coordinator = sync_coordinator

        self.gesture_data = []
        self.search_var = ctk.StringVar(value="")

        # Use the same folder as Gesture Registration
        self.gesture_images_dir = os.path.join(
            os.getcwd(),
            "gesture_images"
        )

        self.gesture_image_refs = []

        self.setup_ui()
        self.load_dataset_table()

    # ============================================================
    # IMAGE LOADING
    # ============================================================

    def load_gesture_image(self, gesture_id):

        image_path = os.path.join(
            self.gesture_images_dir,
            f"{gesture_id}.jpg"
        )

        if not os.path.exists(image_path):
            return None

        try:

            image = Image.open(image_path).convert("RGB")

            return ctk.CTkImage(
                light_image=image,
                dark_image=image,
                size=(85, 85)
            )

        except Exception as e:

            print(
                f"[GESTURE IMAGE] Unable to load {image_path}: {e}"
            )

            return None

    # ============================================================
    # SYNC
    # ============================================================

    def _trigger_sync(self):

        if self.sync_coordinator is not None:
            self.sync_coordinator.trigger_manual_sync()

    # ============================================================
    # UI
    # ============================================================

    def setup_ui(self):

        self.main_frame = ctk.CTkFrame(
            self,
            fg_color="transparent"
        )

        self.main_frame.pack(
            fill="both",
            expand=True,
            padx=25,
            pady=20
        )

        # Header

        header = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        header.pack(fill="x", pady=(0, 20))

        title_section = ctk.CTkFrame(
            header,
            fg_color="transparent"
        )

        title_section.pack(side="left")

        ctk.CTkLabel(
            title_section,
            text="Dataset Manager",
            font=ctk.CTkFont(size=27, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_section,
            text="Manage, organize and maintain your gesture datasets",
            font=ctk.CTkFont(size=12),
            text_color=self.MUTED
        ).pack(anchor="w", pady=(5, 0))

        # Header Actions

        actions = ctk.CTkFrame(
            header,
            fg_color="transparent"
        )

        actions.pack(side="right")

        ctk.CTkButton(
            actions,
            text="↻ Refresh",
            width=95,
            height=36,
            fg_color=self.CARD,
            hover_color=self.CARD_HOVER,
            text_color=self.TEXT,
            command=self.load_dataset_table
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            actions,
            text="↓ Export JSON",
            width=115,
            height=36,
            fg_color=self.CARD,
            hover_color=self.CARD_HOVER,
            text_color=self.TEXT,
            command=self.export_dataset
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            actions,
            text="+ Import JSON",
            width=115,
            height=36,
            fg_color=self.PURPLE,
            hover_color=self.PURPLE_HOVER,
            text_color="white",
            command=self.import_dataset
        ).pack(side="left", padx=4)

        # Statistics

        self.stats_frame = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        self.stats_frame.pack(fill="x", pady=(0, 20))

        self.total_gestures_label = self.create_stat_card(
            self.stats_frame,
            "TOTAL GESTURES",
            "0",
            "Registered gestures"
        )

        self.total_samples_label = self.create_stat_card(
            self.stats_frame,
            "TOTAL SAMPLES",
            "0",
            "Training samples"
        )

        self.hand_types_label = self.create_stat_card(
            self.stats_frame,
            "HAND TYPES",
            "0",
            "Unique hand types"
        )

        # Search

        search_frame = ctk.CTkFrame(
            self.main_frame,
            fg_color=self.CARD,
            corner_radius=12
        )

        search_frame.pack(fill="x", pady=(0, 15))

        self.search_entry = ctk.CTkEntry(
            search_frame,
            placeholder_text="Search gestures by name, hand type or action...",
            textvariable=self.search_var,
            height=42,
            fg_color=self.BG,
            border_color="#334155",
            text_color=self.TEXT,
            placeholder_text_color=self.MUTED
        )

        self.search_entry.pack(
            fill="x",
            padx=15,
            pady=12
        )

        self.search_var.trace_add(
            "write",
            lambda *args: self.display_gestures()
        )

        # Gesture List Header

        list_header = ctk.CTkFrame(
            self.main_frame,
            fg_color="transparent"
        )

        list_header.pack(fill="x", pady=(5, 10))

        ctk.CTkLabel(
            list_header,
            text="Registered Gestures",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=self.TEXT
        ).pack(side="left")

        self.result_label = ctk.CTkLabel(
            list_header,
            text="0 gestures",
            font=ctk.CTkFont(size=11),
            text_color=self.MUTED
        )

        self.result_label.pack(side="right")

        # Scrollable List

        self.scroll_frame = ctk.CTkScrollableFrame(
            self.main_frame,
            fg_color="transparent",
            corner_radius=10
        )

        self.scroll_frame.pack(
            fill="both",
            expand=True
        )

    # ============================================================
    # STATISTICS
    # ============================================================

    def create_stat_card(self, parent, title, value, subtitle):

        card = ctk.CTkFrame(
            parent,
            fg_color=self.CARD,
            corner_radius=12
        )

        card.pack(
            side="left",
            fill="both",
            expand=True,
            padx=(0, 10),
            pady=2
        )

        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.MUTED
        ).pack(anchor="w", padx=16, pady=(14, 2))

        value_label = ctk.CTkLabel(
            card,
            text=value,
            font=ctk.CTkFont(size=26, weight="bold"),
            text_color=self.PURPLE
        )

        value_label.pack(anchor="w", padx=16)

        ctk.CTkLabel(
            card,
            text=subtitle,
            font=ctk.CTkFont(size=10),
            text_color=self.MUTED
        ).pack(anchor="w", padx=16, pady=(0, 14))

        return value_label

    # ============================================================
    # LOAD DATASET
    # ============================================================

    def load_dataset_table(self):

        for widget in self.scroll_frame.winfo_children():
            widget.destroy()

        self.gesture_image_refs.clear()

        try:

            self.gesture_data = self.db_manager.get_user_gestures(
                self.user["id"]
            ) or []

            self.update_statistics()
            self.display_gestures()

        except Exception as e:

            messagebox.showerror(
                "Dataset Error",
                f"Unable to load gestures:\n{e}"
            )

    # ============================================================
    # UPDATE STATISTICS
    # ============================================================

    def update_statistics(self):

        total_gestures = len(self.gesture_data)

        total_samples = sum(
            int(g.get("sample_count") or 0)
            for g in self.gesture_data
        )

        hand_types = len(set(
            g.get("hand_type", "Unknown")
            for g in self.gesture_data
        ))

        self.total_gestures_label.configure(
            text=str(total_gestures)
        )

        self.total_samples_label.configure(
            text=str(total_samples)
        )

        self.hand_types_label.configure(
            text=str(hand_types)
        )

    # ============================================================
    # DISPLAY GESTURES
    # ============================================================

    def display_gestures(self):

        for widget in self.scroll_frame.winfo_children():
            widget.destroy()

        self.gesture_image_refs.clear()

        search_text = self.search_var.get().strip().lower()

        filtered = [
            g for g in self.gesture_data
            if search_text in str(g.get("name", "")).lower()
            or search_text in str(g.get("hand_type", "")).lower()
            or search_text in str(g.get("action_name") or "").lower()
        ]

        self.result_label.configure(
            text=f"{len(filtered)} gestures"
        )

        if not filtered:

            empty_text = (
                "No matching gestures found."
                if search_text
                else "No gestures recorded yet.\nGo to Gesture Registration to add your first gesture."
            )

            ctk.CTkLabel(
                self.scroll_frame,
                text=empty_text,
                font=ctk.CTkFont(size=14),
                text_color=self.MUTED,
                justify="center"
            ).pack(pady=60)

            return

        for gesture in filtered:
            self.create_gesture_card(gesture)

    # ============================================================
    # GESTURE CARD WITH MEDIAPIPE IMAGE
    # ============================================================

    def create_gesture_card(self, gesture):

        row = ctk.CTkFrame(
            self.scroll_frame,
            fg_color=self.CARD,
            corner_radius=12,
            border_width=1,
            border_color="#26334D"
        )

        row.pack(
            fill="x",
            padx=3,
            pady=6
        )

        # Image container

        image_frame = ctk.CTkFrame(
            row,
            width=100,
            height=100,
            fg_color="#080D19",
            corner_radius=10
        )

        image_frame.pack(
            side="left",
            padx=(14, 5),
            pady=12
        )

        image_frame.pack_propagate(False)

        gesture_image = self.load_gesture_image(
            gesture["id"]
        )

        if gesture_image:

            self.gesture_image_refs.append(gesture_image)

            image_label = ctk.CTkLabel(
                image_frame,
                text="",
                image=gesture_image
            )

            image_label.pack(
                fill="both",
                expand=True,
                padx=5,
                pady=5
            )

        else:

            ctk.CTkLabel(
                image_frame,
                text="No Preview",
                font=ctk.CTkFont(size=10),
                text_color=self.MUTED
            ).pack(
                expand=True
            )

        # Gesture Information

        info = ctk.CTkFrame(
            row,
            fg_color="transparent"
        )

        info.pack(
            side="left",
            fill="both",
            expand=True,
            padx=16,
            pady=14
        )

        name = gesture.get(
            "name",
            "Unnamed Gesture"
        )

        ctk.CTkLabel(
            info,
            text=name,
            font=ctk.CTkFont(size=16, weight="bold"),
            text_color=self.TEXT
        ).pack(anchor="w")

        details = ctk.CTkFrame(
            info,
            fg_color="transparent"
        )

        details.pack(
            anchor="w",
            pady=(7, 0)
        )

        fields = [
            ("HAND", gesture.get("hand_type", "Unknown")),
            ("SAMPLES", str(gesture.get("sample_count", 0))),
            ("ACTION", gesture.get("action_name") or "Not mapped")
        ]

        for label, value in fields:

            ctk.CTkLabel(
                details,
                text=f"{label}: {value}",
                font=ctk.CTkFont(size=10),
                text_color=self.MUTED
            ).pack(
                side="left",
                padx=(0, 18)
            )

        # Action Buttons

        buttons = ctk.CTkFrame(
            row,
            fg_color="transparent"
        )

        buttons.pack(
            side="right",
            padx=12
        )

        ctk.CTkButton(
            buttons,
            text="Rename",
            width=75,
            height=32,
            fg_color="#273653",
            hover_color="#354768",
            text_color=self.TEXT,
            command=lambda gid=gesture["id"], n=name:
                self.rename_gesture(gid, n)
        ).pack(side="left", padx=4)

        ctk.CTkButton(
            buttons,
            text="Delete",
            width=75,
            height=32,
            fg_color="#7F1D2D",
            hover_color="#991B32",
            text_color="white",
            command=lambda gid=gesture["id"]:
                self.delete_gesture(gid)
        ).pack(side="left", padx=4)

    # ============================================================
    # DELETE
    # ============================================================

    def delete_gesture(self, gesture_id):

        confirm = messagebox.askyesno(
            "Delete Gesture",
            "Are you sure you want to delete this gesture and its samples?"
        )

        if not confirm:
            return

        try:

            deleted = self.db_manager.delete_gesture(
                gesture_id,
                user_id=self.user["id"]
            )

            if deleted:

                self.load_dataset_table()
                self._trigger_sync()

                # Delete associated preview image
                image_path = os.path.join(
                    self.gesture_images_dir,
                    f"{gesture_id}.jpg"
                )

                if os.path.exists(image_path):
                    os.remove(image_path)

                messagebox.showinfo(
                    "Success",
                    "Gesture deleted successfully."
                )

            else:

                messagebox.showwarning(
                    "Delete Failed",
                    "The gesture could not be deleted."
                )

        except Exception as e:

            messagebox.showerror(
                "Delete Error",
                str(e)
            )

    # ============================================================
    # RENAME
    # ============================================================

    def rename_gesture(self, gesture_id, current_name):

        dialog = ctk.CTkInputDialog(
            text=f"Enter a new name for '{current_name}':",
            title="Rename Gesture"
        )

        new_name = dialog.get_input()

        if not new_name or not new_name.strip():
            return

        try:

            renamed = self.db_manager.rename_gesture(
                gesture_id,
                new_name.strip(),
                user_id=self.user["id"]
            )

            if renamed:

                self.load_dataset_table()
                self._trigger_sync()

                messagebox.showinfo(
                    "Success",
                    "Gesture renamed successfully."
                )

            else:

                messagebox.showwarning(
                    "Rename Failed",
                    "Unable to rename this gesture."
                )

        except Exception as e:

            messagebox.showerror(
                "Rename Error",
                str(e)
            )

    # ============================================================
    # EXPORT
    # ============================================================

    def export_dataset(self):

        filepath = filedialog.asksaveasfilename(
            defaultextension=".json",
            filetypes=[("JSON Files", "*.json")],
            title="Export Gesture Dataset"
        )

        if not filepath:
            return

        try:

            gestures = self.db_manager.get_user_gestures(
                self.user["id"]
            ) or []

            dataset = []

            for gesture in gestures:

                samples = self.db_manager.get_gesture_samples(
                    gesture["id"],
                    user_id=self.user["id"]
                )

                dataset.append({
                    "name": gesture["name"],
                    "hand_type": gesture["hand_type"],
                    "samples": [
                        sample["landmarks"]
                        for sample in samples
                    ]
                })

            with open(filepath, "w", encoding="utf-8") as file:

                json.dump(
                    dataset,
                    file,
                    indent=2,
                    ensure_ascii=False
                )

            messagebox.showinfo(
                "Export Successful",
                f"Successfully exported {len(dataset)} gestures."
            )

        except Exception as e:

            messagebox.showerror(
                "Export Error",
                str(e)
            )

    # ============================================================
    # IMPORT
    # ============================================================

    def import_dataset(self):

        filepath = filedialog.askopenfilename(
            filetypes=[("JSON Files", "*.json")],
            title="Import Gesture Dataset"
        )

        if not filepath:
            return

        try:

            with open(filepath, "r", encoding="utf-8") as file:
                dataset = json.load(file)

            if not isinstance(dataset, list):
                raise ValueError(
                    "Invalid dataset format. Expected a JSON list."
                )

            for item in dataset:

                if (
                    not isinstance(item, dict)
                    or not item.get("name")
                    or not item.get("hand_type")
                    or not isinstance(item.get("samples", []), list)
                ):

                    raise ValueError(
                        "Invalid gesture entry. Check name, hand_type and samples."
                    )

            imported_count = 0
            failed_count = 0

            for item in dataset:

                try:

                    gid, _ = self.db_manager.create_gesture(
                        self.user["id"],
                        item["name"],
                        item["hand_type"]
                    )

                    if not gid:

                        failed_count += 1
                        continue

                    samples = item.get("samples", [])

                    if samples:

                        self.db_manager.add_gesture_samples_bulk(
                            gid,
                            samples,
                            user_id=self.user["id"]
                        )

                    imported_count += 1

                except Exception:

                    failed_count += 1

            self.load_dataset_table()

            if imported_count > 0:
                self._trigger_sync()

            messagebox.showinfo(
                "Import Completed",
                f"Successfully imported: {imported_count}\n"
                f"Failed: {failed_count}"
            )

        except Exception as e:

            messagebox.showerror(
                "Import Error",
                f"Unable to import dataset:\n{e}"
            )
