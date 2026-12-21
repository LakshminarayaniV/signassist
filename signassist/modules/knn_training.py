import customtkinter as ctk
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from landmark_utils import extract_two_hand_features


class KNNTrainingFrame(ctk.CTkFrame):
    """
    KNN Training & Performance Evaluation dashboard module.
    Trains Scikit-Learn KNN classifier on extracted database landmarks,
    displays accuracy scores, confusion matrix chart, and updates predictor.
    """
    def __init__(self, master, db_manager, user, knn_manager, predictor, sync_coordinator=None):
        super().__init__(master)
        self.db_manager = db_manager
        self.user = user
        self.knn_manager = knn_manager
        self.predictor = predictor
        self.sync_coordinator = sync_coordinator

        self.setup_ui()

    def setup_ui(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(0, weight=1)

        # --- LEFT: Controls & Metrics ---
        self.control_panel = ctk.CTkFrame(self, corner_radius=12)
        self.control_panel.grid(row=0, column=0, padx=15, pady=15, sticky="nsew")

        ctk.CTkLabel(self.control_panel, text="KNN Model Trainer", font=ctk.CTkFont(size=20, weight="bold")).pack(pady=15)

        # K Value Option
        ctk.CTkLabel(self.control_panel, text="K-Neighbors Value (k):").pack(anchor="w", padx=20, pady=(10, 0))
        self.combo_k = ctk.CTkOptionMenu(self.control_panel, values=["3", "5", "7", "9"])
        self.combo_k.set("5")
        self.combo_k.pack(pady=5, padx=20, fill="x")

        # Train Button
        self.btn_train = ctk.CTkButton(
            self.control_panel, text="Train KNN Model Now", command=self.train_model, fg_color="green"
        )
        self.btn_train.pack(pady=20, padx=20, fill="x")

        # Metrics Card
        self.lbl_accuracy = ctk.CTkLabel(self.control_panel, text="Accuracy: -- %", font=ctk.CTkFont(size=16, weight="bold"))
        self.lbl_accuracy.pack(pady=10)

        self.lbl_time = ctk.CTkLabel(self.control_panel, text="Training Time: -- s", font=ctk.CTkFont(size=14))
        self.lbl_time.pack(pady=5)

        self.lbl_samples = ctk.CTkLabel(self.control_panel, text="Total Samples: --", font=ctk.CTkFont(size=14))
        self.lbl_samples.pack(pady=5)

        # --- RIGHT: Confusion Matrix Visualization ---
        self.chart_panel = ctk.CTkFrame(self, corner_radius=12)
        self.chart_panel.grid(row=0, column=1, padx=15, pady=15, sticky="nsew")

        ctk.CTkLabel(self.chart_panel, text="Confusion Matrix", font=ctk.CTkFont(size=18, weight="bold")).pack(pady=15)
        self.chart_container = ctk.CTkFrame(self.chart_panel)
        self.chart_container.pack(fill="both", expand=True, padx=10, pady=10)

    def train_model(self):
        gestures = self.db_manager.get_user_gestures(self.user['id'])
        X, y = [], []

        for g in gestures:
            samples = self.db_manager.get_gesture_samples(g['id'], user_id=self.user['id'])
            for s in samples:
                raw_landmarks = s['landmarks']
                if len(raw_landmarks) >= 2:
                    feat = extract_two_hand_features(raw_landmarks[0], raw_landmarks[1])
                elif len(raw_landmarks) == 1:
                    feat = extract_two_hand_features(raw_landmarks[0], None)
                else:
                    continue
                X.append(feat)
                y.append(g['name'])

        if len(X) < 5:
            self.lbl_accuracy.configure(text="Need at least 5 samples to train!", text_color="red")
            return

        k_val = int(self.combo_k.get())
        results = self.knn_manager.train(X, y, k=k_val)

        # Update Metrics
        self.lbl_accuracy.configure(
            text=f"Accuracy: {results['accuracy'] * 100:.2f}%", text_color="green"
        )
        self.lbl_time.configure(text=f"Training Time: {results['training_time']:.4f} s")
        self.lbl_samples.configure(text=f"Total Samples: {results['sample_count']}")

        # Log training history to DB via DAO
        self.db_manager.record_training_history(
            self.user['id'],
            results['accuracy'],
            results['sample_count'],
            results['training_time'],
        )

        # Plot Confusion Matrix
        self.plot_confusion_matrix(results['confusion_matrix'], results['labels'])

        # Refresh real-time predictor model reference
        self.predictor.knn_manager = self.knn_manager

        if self.sync_coordinator is not None:
            self.sync_coordinator.notify_local_model_trained(self.user['id'])

    def plot_confusion_matrix(self, matrix, labels):
        for widget in self.chart_container.winfo_children():
            widget.destroy()

        fig, ax = plt.subplots(figsize=(5, 4), dpi=100)
        cax = ax.matshow(matrix, cmap='Blues')
        fig.colorbar(cax)

        ax.set_xticks(range(len(labels)))
        ax.set_yticks(range(len(labels)))
        ax.set_xticklabels(labels, rotation=45)
        ax.set_yticklabels(labels)

        for i in range(len(labels)):
            for j in range(len(labels)):
                ax.text(j, i, str(matrix[i][j]), ha='center', va='center', color='black')

        plt.tight_layout()

        canvas = FigureCanvasTkAgg(fig, master=self.chart_container)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
