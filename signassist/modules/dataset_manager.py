import customtkinter as ctk
import json
from tkinter import filedialog


class DatasetManagerFrame(ctk.CTkFrame):
    """
    Dataset Manager module for inspecting recorded gesture datasets, sample counts,
    renaming gestures, deleting sample sets, exporting dataset to JSON, and importing JSON datasets.
    """
    def __init__(self, master, db_manager, user, sync_coordinator=None):
        super().__init__(master)
        self.db_manager = db_manager
        self.user = user
        self.sync_coordinator = sync_coordinator

        self.setup_ui()
        self.load_dataset_table()

    def _trigger_sync(self):
        if self.sync_coordinator is not None:
            self.sync_coordinator.trigger_manual_sync()

    def setup_ui(self):
        # Header & Actions Toolbar
        self.toolbar = ctk.CTkFrame(self, corner_radius=10)
        self.toolbar.pack(fill="x", padx=15, pady=15)

        ctk.CTkLabel(self.toolbar, text="Dataset Manager", font=ctk.CTkFont(size=20, weight="bold")).pack(side="left", padx=15)

        self.btn_export = ctk.CTkButton(self.toolbar, text="Export JSON", command=self.export_dataset)
        self.btn_export.pack(side="right", padx=10, pady=10)

        self.btn_import = ctk.CTkButton(self.toolbar, text="Import JSON", command=self.import_dataset)
        self.btn_import.pack(side="right", padx=10, pady=10)

        self.btn_refresh = ctk.CTkButton(self.toolbar, text="Refresh", command=self.load_dataset_table, width=80)
        self.btn_refresh.pack(side="right", padx=10, pady=10)

        # Dataset Scrollable List
        self.scroll_frame = ctk.CTkScrollableFrame(self, label_text="Registered Gestures & Sample Statistics")
        self.scroll_frame.pack(fill="both", expand=True, padx=15, pady=(0, 15))

    def load_dataset_table(self):
        # Clear existing rows
        for widget in self.scroll_frame.winfo_children():
            widget.destroy()

        gestures = self.db_manager.get_user_gestures(self.user['id'])
        if not gestures:
            ctk.CTkLabel(self.scroll_frame, text="No gestures recorded yet. Go to Gesture Registration!").pack(pady=20)
            return

        for g in gestures:
            row = ctk.CTkFrame(self.scroll_frame, corner_radius=8)
            row.pack(fill="x", padx=10, pady=5)

            lbl_info = ctk.CTkLabel(
                row,
                text=f"Gesture: {g['name']}  |  Type: {g['hand_type']}  |  Samples: {g['sample_count']}  |  Mapped Action: {g['action_name'] or 'None'}",
                font=ctk.CTkFont(size=13, weight="bold")
            )
            lbl_info.pack(side="left", padx=15, pady=10)

            btn_del = ctk.CTkButton(
                row, text="Delete", fg_color="red", width=70,
                command=lambda gid=g['id']: self.delete_gesture(gid)
            )
            btn_del.pack(side="right", padx=10, pady=10)

            btn_rename = ctk.CTkButton(
                row, text="Rename", width=70,
                command=lambda gid=g['id'], name=g['name']: self.rename_gesture(gid, name)
            )
            btn_rename.pack(side="right", padx=5, pady=10)

    def delete_gesture(self, gesture_id):
        deleted = self.db_manager.delete_gesture(gesture_id, user_id=self.user['id'])
        self.load_dataset_table()
        if deleted:
            self._trigger_sync()

    def rename_gesture(self, gesture_id, current_name):
        dialog = ctk.CTkInputDialog(text=f"Enter new name for '{current_name}':", title="Rename Gesture")
        new_name = dialog.get_input()
        if new_name and new_name.strip():
            renamed = self.db_manager.rename_gesture(gesture_id, new_name.strip(), user_id=self.user['id'])
            self.load_dataset_table()
            if renamed:
                self._trigger_sync()

    def export_dataset(self):
        filepath = filedialog.asksaveasfilename(
            defaultextension=".json", filetypes=[("JSON Files", "*.json")]
        )
        if not filepath:
            return

        gestures = self.db_manager.get_user_gestures(self.user['id'])
        dataset = []
        for g in gestures:
            samples = self.db_manager.get_gesture_samples(g['id'], user_id=self.user['id'])
            dataset.append({
                "name": g['name'],
                "hand_type": g['hand_type'],
                "samples": [s['landmarks'] for s in samples]
            })

        with open(filepath, "w") as f:
            json.dump(dataset, f, indent=2)

    def import_dataset(self):
        filepath = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json")])
        if not filepath:
            return

        with open(filepath, "r") as f:
            dataset = json.load(f)

        imported_count = 0
        for item in dataset: 
            gid, _ = self.db_manager.create_gesture(self.user['id'], item['name'], item['hand_type'])
            if not gid:
                continue
            imported_count += 1
            # PERF FIX: bulk-insert all samples for this gesture in one
            # connection/transaction instead of one connect+commit per sample.
            samples = item.get('samples', [])
            if samples:
                self.db_manager.add_gesture_samples_bulk(
                    gid, samples, user_id=self.user['id']
                )

        self.load_dataset_table()
        if imported_count > 0:
            self._trigger_sync()
