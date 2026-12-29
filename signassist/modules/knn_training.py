
import customtkinter as ctk
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from landmark_utils import extract_two_hand_features
import tkinter as tk


BG = "#0B1020"
CARD = "#151D32"
CARD_LIGHT = "#1C2740"
PURPLE = "#8B5CF6"
PURPLE_HOVER = "#7C3AED"
TEXT = "#F8FAFC"
MUTED = "#94A3B8"
GREEN = "#22C55E"
RED = "#EF4444"
BORDER = "#26334F"


class KNNTrainingFrame(ctk.CTkFrame):

    def __init__(
        self,
        master,
        db_manager,
        user,
        knn_manager,
        predictor,
        sync_coordinator=None
    ):
        super().__init__(master, fg_color=BG, corner_radius=0)

        self.db_manager = db_manager
        self.user = user
        self.knn_manager = knn_manager
        self.predictor = predictor
        self.sync_coordinator = sync_coordinator

        self.canvas = None
        self.figure = None

        self.setup_ui()

    # -------------------------------------------------
    # MAIN UI
    # -------------------------------------------------

    def setup_ui(self):

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(0, weight=1)

        self.control_panel = ctk.CTkFrame(
            self,
            fg_color=CARD,
            corner_radius=18,
            border_width=1,
            border_color=BORDER
        )

        self.control_panel.grid(
            row=0,
            column=0,
            padx=(18, 9),
            pady=18,
            sticky="nsew"
        )

        self.chart_panel = ctk.CTkFrame(
            self,
            fg_color=CARD,
            corner_radius=18,
            border_width=1,
            border_color=BORDER
        )

        self.chart_panel.grid(
            row=0,
            column=1,
            padx=(9, 18),
            pady=18,
            sticky="nsew"
        )

        self.setup_control_panel()
        self.setup_chart_panel()

    # -------------------------------------------------
    # LEFT PANEL
    # -------------------------------------------------

    def setup_control_panel(self):

        panel = self.control_panel

        ctk.CTkLabel(
            panel,
            text="MODEL TRAINING",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=PURPLE
        ).pack(anchor="w", padx=24, pady=(25, 5))

        ctk.CTkLabel(
            panel,
            text="KNN Trainer",
            font=ctk.CTkFont(size=26, weight="bold"),
            text_color=TEXT
        ).pack(anchor="w", padx=24)

        ctk.CTkLabel(
            panel,
            text="Train and evaluate your gesture recognition model.",
            font=ctk.CTkFont(size=12),
            text_color=MUTED,
            wraplength=260,
            justify="left"
        ).pack(anchor="w", padx=24, pady=(5, 25))

        # K VALUE CARD

        self.k_card = ctk.CTkFrame(
            panel,
            fg_color=CARD_LIGHT,
            corner_radius=14
        )
        self.k_card.pack(fill="x", padx=18, pady=8)

        ctk.CTkLabel(
            self.k_card,
            text="K-NEIGHBORS VALUE",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=MUTED
        ).pack(anchor="w", padx=16, pady=(15, 5))

        self.combo_k = ctk.CTkOptionMenu(
            self.k_card,
            values=["3", "5", "7", "9"],
            fg_color="#293653",
            button_color=PURPLE,
            button_hover_color=PURPLE_HOVER,
            dropdown_fg_color=CARD_LIGHT,
            text_color=TEXT,
            font=ctk.CTkFont(size=14, weight="bold"),
            corner_radius=9,
            height=38
        )

        self.combo_k.set("5")
        self.combo_k.pack(fill="x", padx=16, pady=(5, 16))

        # TRAIN BUTTON

        self.btn_train = ctk.CTkButton(
            panel,
            text="▶   Train KNN Model",
            command=self.train_model,
            fg_color=PURPLE,
            hover_color=PURPLE_HOVER,
            text_color="white",
            font=ctk.CTkFont(size=14, weight="bold"),
            corner_radius=10,
            height=45
        )

        self.btn_train.pack(fill="x", padx=18, pady=18)

        # STATUS

        self.lbl_status = ctk.CTkLabel(
            panel,
            text="Ready to train",
            font=ctk.CTkFont(size=12),
            text_color=MUTED
        )

        self.lbl_status.pack(anchor="w", padx=24, pady=(0, 15))

        # METRICS TITLE

        ctk.CTkLabel(
            panel,
            text="TRAINING PERFORMANCE",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=PURPLE
        ).pack(anchor="w", padx=24, pady=(10, 12))

        # ACCURACY CARD

        self.accuracy_card = ctk.CTkFrame(
            panel,
            fg_color=CARD_LIGHT,
            corner_radius=12
        )
        self.accuracy_card.pack(fill="x", padx=18, pady=6)

        ctk.CTkLabel(
            self.accuracy_card,
            text="MODEL ACCURACY",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=MUTED
        ).pack(anchor="w", padx=15, pady=(12, 2))

        self.lbl_accuracy = ctk.CTkLabel(
            self.accuracy_card,
            text="-- %",
            font=ctk.CTkFont(size=27, weight="bold"),
            text_color=GREEN
        )
        self.lbl_accuracy.pack(anchor="w", padx=15, pady=(0, 12))

        # TRAINING TIME CARD

        self.time_card = ctk.CTkFrame(
            panel,
            fg_color=CARD_LIGHT,
            corner_radius=12
        )
        self.time_card.pack(fill="x", padx=18, pady=6)

        ctk.CTkLabel(
            self.time_card,
            text="TRAINING TIME",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=MUTED
        ).pack(anchor="w", padx=15, pady=(12, 2))

        self.lbl_time = ctk.CTkLabel(
            self.time_card,
            text="-- s",
            font=ctk.CTkFont(size=21, weight="bold"),
            text_color=TEXT
        )
        self.lbl_time.pack(anchor="w", padx=15, pady=(0, 12))

        # SAMPLE COUNT CARD

        self.samples_card = ctk.CTkFrame(
            panel,
            fg_color=CARD_LIGHT,
            corner_radius=12
        )
        self.samples_card.pack(fill="x", padx=18, pady=6)

        ctk.CTkLabel(
            self.samples_card,
            text="TOTAL SAMPLES",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=MUTED
        ).pack(anchor="w", padx=15, pady=(12, 2))

        self.lbl_samples = ctk.CTkLabel(
            self.samples_card,
            text="--",
            font=ctk.CTkFont(size=21, weight="bold"),
            text_color=TEXT
        )
        self.lbl_samples.pack(anchor="w", padx=15, pady=(0, 12))

    # -------------------------------------------------
    # RIGHT PANEL
    # -------------------------------------------------

    def setup_chart_panel(self):

        panel = self.chart_panel

        header = ctk.CTkFrame(
            panel,
            fg_color="transparent"
        )
        header.pack(fill="x", padx=22, pady=(22, 5))

        ctk.CTkLabel(
            header,
            text="MODEL EVALUATION",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=PURPLE
        ).pack(anchor="w")

        ctk.CTkLabel(
            header,
            text="Confusion Matrix",
            font=ctk.CTkFont(size=23, weight="bold"),
            text_color=TEXT
        ).pack(anchor="w", pady=(4, 2))

        ctk.CTkLabel(
            header,
            text="Visual comparison of actual and predicted gestures.",
            font=ctk.CTkFont(size=12),
            text_color=MUTED
        ).pack(anchor="w", pady=(0, 10))

        self.chart_container = ctk.CTkFrame(
            panel,
            fg_color="#10182B",
            corner_radius=14
        )

        self.chart_container.pack(
            fill="both",
            expand=True,
            padx=18,
            pady=(8, 18)
        )

        self.chart_placeholder = ctk.CTkLabel(
            self.chart_container,
            text="📊\n\nNo training results yet\n\nTrain your KNN model to view the confusion matrix.",
            font=ctk.CTkFont(size=15),
            text_color=MUTED,
            justify="center"
        )

        self.chart_placeholder.pack(
            expand=True,
            fill="both"
        )

    # -------------------------------------------------
    # TRAIN MODEL
    # -------------------------------------------------

    def train_model(self):

        self.btn_train.configure(
            state="disabled",
            text="Training..."
        )

        self.lbl_status.configure(
            text="Collecting gesture samples...",
            text_color="#FBBF24"
        )

        self.update_idletasks()

        try:

            gestures = self.db_manager.get_user_gestures(
                self.user["id"]
            )

            X = []
            y = []

            for gesture in gestures:

                samples = self.db_manager.get_gesture_samples(
                    gesture["id"],
                    user_id=self.user["id"]
                )

                for sample in samples:

                    raw_landmarks = sample["landmarks"]

                    if len(raw_landmarks) >= 2:

                        features = extract_two_hand_features(
                            raw_landmarks[0],
                            raw_landmarks[1]
                        )

                    elif len(raw_landmarks) == 1:

                        features = extract_two_hand_features(
                            raw_landmarks[0],
                            None
                        )

                    else:
                        continue

                    X.append(features)
                    y.append(gesture["name"])

            if len(X) < 5:

                self.lbl_status.configure(
                    text="Not enough samples. Add at least 5.",
                    text_color=RED
                )

                self.lbl_accuracy.configure(
                    text="Insufficient data",
                    text_color=RED
                )

                return

            k_val = int(self.combo_k.get())

            if k_val > len(X):

                self.lbl_status.configure(
                    text="K cannot exceed the number of samples.",
                    text_color=RED
                )

                return

            self.lbl_status.configure(
                text="Training KNN model...",
                text_color="#FBBF24"
            )

            self.update_idletasks()

            results = self.knn_manager.train(
                X,
                y,
                k=k_val
            )

            # UPDATE METRICS

            accuracy = results["accuracy"]
            training_time = results["training_time"]
            sample_count = results["sample_count"]

            self.lbl_accuracy.configure(
                text=f"{accuracy * 100:.2f}%",
                text_color=GREEN
            )

            self.lbl_time.configure(
                text=f"{training_time:.4f} s"
            )

            self.lbl_samples.configure(
                text=str(sample_count)
            )

            # SAVE TRAINING HISTORY

            self.db_manager.record_training_history(
                self.user["id"],
                accuracy,
                sample_count,
                training_time
            )

            # UPDATE CONFUSION MATRIX

            self.plot_confusion_matrix(
                results["confusion_matrix"],
                results["labels"]
            )

            # UPDATE PREDICTOR

            self.predictor.knn_manager = self.knn_manager

            # SYNC NOTIFICATION

            if self.sync_coordinator is not None:

                self.sync_coordinator.notify_local_model_trained(
                    self.user["id"]
                )

            self.lbl_status.configure(
                text="Model trained successfully!",
                text_color=GREEN
            )

        except Exception as e:

            self.lbl_status.configure(
                text="Training failed. Check the error details.",
                text_color=RED
            )

            self.lbl_accuracy.configure(
                text="Training Error",
                text_color=RED
            )

            tk.messagebox.showerror(
                "KNN Training Error",
                str(e)
            )

        finally:

            self.btn_train.configure(
                state="normal",
                text="▶   Train KNN Model"
            )

    # -------------------------------------------------
    # CONFUSION MATRIX
    # -------------------------------------------------

    def plot_confusion_matrix(self, matrix, labels):

        for widget in self.chart_container.winfo_children():
            widget.destroy()

        if self.figure is not None:
            plt.close(self.figure)

        self.figure, ax = plt.subplots(
            figsize=(6, 5),
            dpi=100
        )

        self.figure.patch.set_facecolor("#10182B")
        ax.set_facecolor("#151D32")

        image = ax.imshow(
            matrix,
            cmap="Purples",
            aspect="auto"
        )

        self.figure.colorbar(
            image,
            ax=ax,
            fraction=0.046,
            pad=0.04
        )

        ax.set_xticks(range(len(labels)))
        ax.set_yticks(range(len(labels)))

        ax.set_xticklabels(
            labels,
            rotation=45,
            ha="right",
            color="white",
            fontsize=9
        )

        ax.set_yticklabels(
            labels,
            color="white",
            fontsize=9
        )

        ax.set_xlabel(
            "Predicted Gesture",
            color="white",
            fontsize=10,
            labelpad=12
        )

        ax.set_ylabel(
            "Actual Gesture",
            color="white",
            fontsize=10,
            labelpad=12
        )

        ax.set_title(
            "Gesture Classification Results",
            color="white",
            fontsize=13,
            fontweight="bold",
            pad=18
        )

        ax.tick_params(
            axis="both",
            colors="white"
        )

        for spine in ax.spines.values():
            spine.set_color("#475569")

        for i in range(len(labels)):
            for j in range(len(labels)):

                ax.text(
                    j,
                    i,
                    str(matrix[i][j]),
                    ha="center",
                    va="center",
                    color="white",
                    fontsize=10,
                    fontweight="bold"
                )

        self.figure.tight_layout(pad=2)

        self.canvas = FigureCanvasTkAgg(
            self.figure,
            master=self.chart_container
        )

        self.canvas.draw()

        self.canvas.get_tk_widget().pack(
            fill="both",
            expand=True,
            padx=10,
            pady=10
        )

    # -------------------------------------------------
    # CLEANUP
    # -------------------------------------------------

    def destroy(self):

        if self.figure is not None:
            plt.close(self.figure)
            self.figure = None

        self.canvas = None

        super().destroy()
