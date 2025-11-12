import sys
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QVBoxLayout, QHBoxLayout, QWidget,
    QLabel, QLineEdit, QPushButton, QTextEdit, QMessageBox, QInputDialog
)
from datetime import datetime, timezone
from PyQt6.QtCore import QTimer, QDateTime, Qt
import firebase_admin
from firebase_admin import credentials, firestore
import os

# ====== CONFIG ======
SERVICE_ACCOUNT_PATH = "serviceAccountKey.json"
POLL_INTERVAL_MS = 3000  # 3 secondes (plus raisonnable)
DEFAULT_ROOM = "general"
# ====================

# Initialisation Firebase
firebase_app = None
db = None

if os.path.exists(SERVICE_ACCOUNT_PATH):
    cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
    firebase_app = firebase_admin.initialize_app(cred)
    db = firestore.client()

class ChatApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Messagerie Firebase - PyQt6")
        self.setGeometry(100, 100, 600, 500)

        # Variables
        self.username = None
        self.room = DEFAULT_ROOM
        self.last_ts = 0.0

        # Interface
        self.init_ui()

        # Timer pour le polling
        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.fetch_new_messages)
        self.poll_timer.start(POLL_INTERVAL_MS)

    def init_ui(self):
        # Widget central
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # Layout principal
        layout = QVBoxLayout(central_widget)

        # Barre supérieure (utilisateur + salle)
        top_bar = QHBoxLayout()
        self.user_label = QLabel("(non défini)")
        top_bar.addWidget(QLabel("Utilisateur:"))
        top_bar.addWidget(self.user_label)
        top_bar.addStretch()

        set_name_btn = QPushButton("Définir nom")
        set_name_btn.clicked.connect(self.set_username)
        top_bar.addWidget(set_name_btn)

        set_room_btn = QPushButton("Changer salle")
        set_room_btn.clicked.connect(self.set_room)
        top_bar.addWidget(set_room_btn)

        reconnect_btn = QPushButton("Reconnecter Firebase")
        reconnect_btn.clicked.connect(self.try_init_firebase)
        top_bar.addWidget(reconnect_btn)

        layout.addLayout(top_bar)

        # Zone de discussion
        self.chat_area = QTextEdit()
        self.chat_area.setReadOnly(True)
        layout.addWidget(self.chat_area)

        # Barre inférieure (saisie + envoyer)
        bottom_bar = QHBoxLayout()
        self.message_entry = QLineEdit()
        self.message_entry.returnPressed.connect(self.send_message)
        bottom_bar.addWidget(self.message_entry)

        send_btn = QPushButton("Envoyer")
        send_btn.clicked.connect(self.send_message)
        bottom_bar.addWidget(send_btn)

        layout.addLayout(bottom_bar)

    def set_username(self):
        self.username, ok = QInputDialog.getText(self, "Nom d'utilisateur", "Entrez votre nom:")
        if ok and self.username:
            self.user_label.setText(self.username)

    def set_room(self):
        room, ok = QInputDialog.getText(self, "Salle", "Nom de la salle:", text=self.room)
        if ok and room:
            self.room = room
            self.append_system_message(f"Salle changée -> {self.room}")
            self.last_ts = 0.0

    def append_system_message(self, text):
        self.append_message("SYSTEM", text)

    def append_message(self, user, text, timestamp=None):
        if timestamp is None:
            timestamp = QDateTime.currentDateTime().toSecsSinceEpoch()
        dt = QDateTime.fromSecsSinceEpoch(int(timestamp)).toString("yyyy-MM-dd HH:mm:ss")
        self.chat_area.append(f"[{dt}] {user}: {text}")

    def send_message(self):
        if db is None:
            QMessageBox.warning(self, "Non connecté", "Firebase n'est pas initialisé.")
            return
        if not self.username:
            QMessageBox.warning(self, "Nom manquant", "Définissez d'abord un nom d'utilisateur.")
            return
        text = self.message_entry.text().strip()
        if not text:
            return
        doc = {
            'user': self.username,
            'text': text,
            'timestamp': firestore.SERVER_TIMESTAMP,
        }
        try:
            coll = db.collection('rooms').document(self.room).collection('messages')
            coll.add(doc)
            self.message_entry.clear()
        except Exception as e:
            QMessageBox.critical(self, "Erreur envoi", f"Impossible d'envoyer le message:\n{e}")

    def try_init_firebase(self):
        global db, firebase_app
        if db is None:
            if not os.path.exists(SERVICE_ACCOUNT_PATH):
                QMessageBox.warning(self, "Clé manquante", f"Le fichier {SERVICE_ACCOUNT_PATH} est introuvable.")
                return
            try:
                cred = credentials.Certificate(SERVICE_ACCOUNT_PATH)
                firebase_app = firebase_admin.initialize_app(cred)
                db = firestore.client()
                QMessageBox.information(self, "Firebase", "Connexion à Firebase réussie.")
            except Exception as e:
                QMessageBox.critical(self, "Erreur Firebase", f"Impossible d'initialiser Firebase:\n{e}")

    def fetch_new_messages(self):
        if db is None:
            return

        coll = db.collection('rooms').document(self.room).collection('messages')

        # --- ✅ Correction : filtrer côté serveur ---
        if self.last_ts > 0.0:
            query = (
                coll
                .where("timestamp", ">", datetime.fromtimestamp(self.last_ts, tz=timezone.utc))
                .order_by("timestamp")
                .limit(100)
            )
        else:
            # Première lecture : on charge les 20 derniers messages seulement
            query = coll.order_by("timestamp", direction=firestore.Query.DESCENDING).limit(20)

        docs = query.stream()

        new_items = []
        max_ts = self.last_ts

        for d in docs:
            data = d.to_dict() or {}
            ts = data.get('timestamp')
            if isinstance(ts, datetime):
                ts_seconds = ts.replace(tzinfo=timezone.utc).timestamp()
            else:
                continue

            # Si c'est la première lecture, on accumule les plus récents
            if self.last_ts == 0.0 or ts_seconds > self.last_ts:
                user = data.get('user', '??')
                text = data.get('text', '')
                new_items.append((ts_seconds, user, text))
                if ts_seconds > max_ts:
                    max_ts = ts_seconds

        if new_items:
            # Trie les messages dans l’ordre chronologique
            new_items.sort(key=lambda x: x[0])
            self.last_ts = max_ts
            for ts_seconds, user, text in new_items:
                self.append_message(user, text, timestamp=ts_seconds)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = ChatApp()
    window.show()
    sys.exit(app.exec())
