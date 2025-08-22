# -*- coding: utf-8 -*-
"""
App: File Handler (GUI estilo cliente FTP) — BR SAMOR
- Sempre COPIA (nunca move) pastas/arquivos, aplicando filtros.
- UI cinza, logo no topo, dois painéis (Origem/Destino).
- Radios "Pastas" e "Arquivos" com label "Tipo do conteúdo:".
- Botões de calendário maiores (40px) para facilitar clique.
- Endereços padrão: C:\\ESL\\SISTEMA\\ (origem e destino).
- FIX: Uso de QThread + sinais para atualizar UI (evita crash ao clicar "Copiar").
"""

import os
import sys
import shutil
import traceback
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt, QDate, QSize, QObject, QThread, pyqtSignal
from PyQt6.QtGui import QIcon, QIntValidator, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QWidget, QLabel, QLineEdit, QPushButton, QFileDialog,
    QHBoxLayout, QVBoxLayout, QGridLayout, QGroupBox, QRadioButton,
    QDateEdit, QCheckBox, QComboBox, QTextEdit, QProgressBar, QMessageBox
)

# --- Configs/Constantes ---
LOGO_URL = "http://www.brsamor.com.br/wp-content/uploads/2017/09/logo_footer.png"
CAMINHO_PADRAO = "C:\\ESL\\SISTEMA\\"

# --- Estilos (tema cinza, texto branco) ---
APP_QSS = """
* { font-family: 'Segoe UI', Arial, sans-serif; }
QWidget { background-color: #2F2F2F; color: #F1F1F1; }
QLineEdit, QComboBox, QDateEdit, QTextEdit {
    background-color: #3B3B3B; color: #F1F1F1; border: 1px solid #555; border-radius: 6px; padding: 6px;
}
QGroupBox {
    border: 1px solid #555; border-radius: 8px; margin-top: 14px; padding: 10px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0px 4px; }
QPushButton {
    background-color: #4A90E2; color: white; border: none; border-radius: 10px; padding: 10px 16px;
}
QPushButton:hover { background-color: #5AA0F2; }
QPushButton:disabled { background-color: #545454; color: #cccccc; }
QRadioButton { spacing: 8px; }
QProgressBar { border: 1px solid #555; border-radius: 6px; text-align: center; background: #3B3B3B; }
QProgressBar::chunk { background-color: #6BBF59; }
QToolTip { background-color: #444; color: #fff; border: 1px solid #666; }
"""

# ---------------------- Funções utilitárias ----------------------
def carregar_logo_pixmap() -> QPixmap:
    """Tenta carregar a logo do URL; se falhar, usa assets/logo_fallback.png (opcional)."""
    try:
        import requests
        r = requests.get(LOGO_URL, timeout=5)
        if r.status_code == 200:
            pm = QPixmap()
            if pm.loadFromData(r.content):
                return pm
    except Exception:
        pass
    fallback = Path(__file__).parent / "assets" / "logo_fallback.png"
    if fallback.exists():
        pm = QPixmap(str(fallback))
        if not pm.isNull():
            return pm
    return QPixmap()

def normalizar_lista_nomes(valor: str) -> list[str]:
    """Divide por vírgulas (ignora vazios/espaços) e remove duplicados preservando ordem."""
    if not valor:
        return []
    vistos, out = set(), []
    for p in (x.strip() for x in valor.split(",") if x.strip()):
        if p not in vistos:
            vistos.add(p)
            out.append(p)
    return out

def dentro_do_intervalo_data(ts: float, data_de: datetime | None, data_ate: datetime | None) -> bool:
    """Verifica se o timestamp está dentro do intervalo [data_de, data_ate]."""
    dt = datetime.fromtimestamp(ts)
    if data_de and dt < data_de:
        return False
    if data_ate and dt > data_ate:
        return False
    return True

def nome_unico_no_destino(dest_dir: Path, nome: str) -> Path:
    """Gera um nome único no destino para evitar sobrescrita: arquivo.txt -> arquivo_1.txt -> ..."""
    base = Path(nome).stem
    sufx = Path(nome).suffix
    candidato = dest_dir / nome
    idx = 1
    while candidato.exists():
        candidato = dest_dir / f"{base}_{idx}{sufx}"
        idx += 1
    return candidato

def caminho_relativo_seguro(arquivo: Path, raiz: Path) -> str:
    """relpath com fallback para evitar exceção rara em relative_to em Windows."""
    try:
        return os.path.relpath(str(arquivo), start=str(raiz))
    except Exception:
        return arquivo.name

# ---------------------- Worker em QThread ----------------------
class Worker(QObject):
    # sinais para UI thread
    sinal_log = pyqtSignal(str, bool)            # (mensagem, erro?)
    sinal_progresso = pyqtSignal(int)            # 0..100
    sinal_concluido = pyqtSignal(str)            # mensagem final

    def __init__(self, args: dict):
        super().__init__()
        self.args = args

    def run(self):
        try:
            modo = self.args.get("modo")
            if modo == "pastas":
                self._copiar_pastas(**self.args)
            else:
                self._copiar_arquivos(**self.args)
            self.sinal_concluido.emit("Concluído.")
        except Exception:
            self.sinal_log.emit("Erro interno:\n" + traceback.format_exc(), True)
            self.sinal_concluido.emit("Finalizado com erros.")

    # ---------- Pastas ----------
    def _copiar_pastas(self, origem: Path, destino: Path, nomes: list[str],
                       data_de: datetime | None, data_ate: datetime | None, **_):
        pastas = [p for p in origem.iterdir() if p.is_dir()]

        if nomes:
            pastas = [p for p in pastas if p.name in nomes]

        if data_de or data_ate:
            pastas = [p for p in pastas if dentro_do_intervalo_data(p.stat().st_mtime, data_de, data_ate)]

        if not pastas:
            self.sinal_log.emit("Nenhuma pasta encontrada com os filtros informados.", False)
            self.sinal_progresso.emit(100)
            return

        total = len(pastas)
        self.sinal_log.emit(f"Copiando {total} pasta(s) para o destino…", False)

        for i, pasta in enumerate(pastas, start=1):
            self.sinal_log.emit(f"— Copiando pasta: {pasta.name}", False)
            dest_dir = destino / pasta.name
            dest_dir.mkdir(parents=True, exist_ok=True)
            self._copiar_conteudo_de_pasta(pasta, dest_dir)
            self.sinal_progresso.emit(int(i / total * 100))

        self.sinal_log.emit("Concluído (pastas).", False)

    def _copiar_conteudo_de_pasta(self, pasta_origem: Path, pasta_destino: Path):
        for root, dirs, files in os.walk(pasta_origem):
            root_p = Path(root)
            for d in dirs:
                (pasta_destino / root_p.relative_to(pasta_origem) / d).mkdir(parents=True, exist_ok=True)
            for f in files:
                src = root_p / f
                dst = pasta_destino / root_p.relative_to(pasta_origem) / f
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(src, dst)
                except Exception as e:
                    self.sinal_log.emit(f"[ERRO] Falha ao copiar arquivo '{src}': {e}", True)

    # ---------- Arquivos (busca recursiva) ----------
    def _copiar_arquivos(self, origem: Path, destino: Path, nomes: list[str],
                         data_de: datetime | None, data_ate: datetime | None,
                         tam_de: int | None, tam_ate: int | None, ext: str, **_):

        # Coleta recursiva
        arquivos = []
        for root, _, files in os.walk(origem):
            root_p = Path(root)
            for f in files:
                arquivos.append(root_p / f)

        # Filtros
        if nomes:
            nomes_set = set(nomes)
            arquivos = [p for p in arquivos if (p.name in nomes_set or p.stem in nomes_set)]

        if ext and ext.lower() != "todos":
            ext_norm = ext.lower().lstrip(".")
            arquivos = [p for p in arquivos if p.suffix.lower().lstrip(".") == ext_norm]

        if data_de or data_ate:
            arquivos = [p for p in arquivos if dentro_do_intervalo_data(p.stat().st_mtime, data_de, data_ate)]

        if (tam_de is not None) or (tam_ate is not None):
            filtrados = []
            for p in arquivos:
                kb = int(max(0, p.stat().st_size) / 1024)
                if tam_de is not None and kb < tam_de:
                    continue
                if tam_ate is not None and kb > tam_ate:
                    continue
                filtrados.append(p)
            arquivos = filtrados

        if not arquivos:
            self.sinal_log.emit("Nenhum arquivo encontrado com os filtros informados (busca recursiva).", False)
            self.sinal_progresso.emit(100)
            return

        total = len(arquivos)
        self.sinal_log.emit(f"Copiando {total} arquivo(s) (busca recursiva) para o destino…", False)

        for i, arq in enumerate(arquivos, start=1):
            try:
                destino_arquivo = nome_unico_no_destino(destino, arq.name)
                shutil.copy2(arq, destino_arquivo)
                rel = caminho_relativo_seguro(arq, origem)
                self.sinal_log.emit(f"— Copiado: {rel}  →  {destino_arquivo.name}", False)
            except Exception as e:
                self.sinal_log.emit(f"[ERRO] Falha ao copiar '{arq}': {e}", True)
            self.sinal_progresso.emit(int(i / total * 100))

        self.sinal_log.emit("Concluído (arquivos).", False)

# ---------------------- Aplicação (UI) ----------------------
class FileHandlerApp(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("File Handler • BR SAMOR")
        self.setMinimumSize(1120, 720)
        self.setWindowIcon(QIcon())
        self._montar_ui()
        self._conectar_sinais()
        self.worker_thread: QThread | None = None
        self.worker: Worker | None = None

    # ============== UI ==============
    def _montar_ui(self):
        layout_root = QVBoxLayout(self)

        # Logo topo
        logo = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        pm = carregar_logo_pixmap()
        if not pm.isNull():
            logo.setPixmap(pm.scaled(QSize(280, 60), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            logo.setText("BR SAMOR")
            logo.setStyleSheet("font-size: 18px; font-weight: 600; color: #FFFFFF;")
        layout_root.addWidget(logo)

        # Painéis lado a lado
        paines = QHBoxLayout()
        layout_root.addLayout(paines)

        # -------- ESQUERDA (Origem + filtros + copiar) --------
        self.grp_esquerda = QGroupBox("Origem")
        lay_esq = QVBoxLayout(self.grp_esquerda)
        paines.addWidget(self.grp_esquerda, stretch=1)

        # Barra de caminho (pasta) - padrão
        barra_esq = QHBoxLayout()
        self.txt_origem = QLineEdit(CAMINHO_PADRAO)
        self.btn_browse_origem = QPushButton("Procurar…")
        self.btn_browse_origem.setToolTip("Selecione uma PASTA de origem")
        barra_esq.addWidget(self.txt_origem, stretch=1)
        barra_esq.addWidget(self.btn_browse_origem)
        lay_esq.addLayout(barra_esq)

        # Tipo do conteúdo (radios)
        tipo_layout = QHBoxLayout()
        tipo_layout.addWidget(QLabel("Tipo do conteúdo:"))
        self.rb_pastas = QRadioButton("Pastas"); self.rb_pastas.setChecked(True)
        self.rb_arquivos = QRadioButton("Arquivos")
        tipo_layout.addWidget(self.rb_pastas)
        tipo_layout.addWidget(self.rb_arquivos)
        tipo_layout.addStretch()
        lay_esq.addLayout(tipo_layout)

        # --- Filtros PASTAS ---
        self.grp_filtros_pastas = QGroupBox("Filtros (Pastas)")
        lay_filt_p = QGridLayout(self.grp_filtros_pastas)

        self.txt_nomes_pastas = QLineEdit(placeholderText="Nome da pasta (várias separadas por vírgula, sem espaços)")
        self.chk_data_p = QCheckBox("Filtrar por Data de modificação"); self.chk_data_p.setChecked(True)

        self.de_p_de = QDateEdit(calendarPopup=True); self.de_p_de.setDisplayFormat("dd/MM/yyyy")
        self.de_p_ate = QDateEdit(calendarPopup=True); self.de_p_ate.setDisplayFormat("dd/MM/yyyy")
        hoje = QDate.currentDate()
        self.de_p_de.setDate(hoje); self.de_p_ate.setDate(hoje)

        self.btn_cal_p_de = QPushButton("📅"); self.btn_cal_p_de.setFixedWidth(40); self.btn_cal_p_de.setStyleSheet("padding: 6px;")
        self.btn_cal_p_ate = QPushButton("📅"); self.btn_cal_p_ate.setFixedWidth(40); self.btn_cal_p_ate.setStyleSheet("padding: 6px;")

        lay_filt_p.addWidget(QLabel("Nome da pasta:"), 0, 0)
        lay_filt_p.addWidget(self.txt_nomes_pastas, 0, 1, 1, 5)
        lay_filt_p.addWidget(self.chk_data_p, 1, 0)
        lay_filt_p.addWidget(QLabel("De:"), 1, 1)
        lay_filt_p.addWidget(self.de_p_de, 1, 2)
        lay_filt_p.addWidget(self.btn_cal_p_de, 1, 3)
        lay_filt_p.addWidget(QLabel("Até:"), 1, 4)
        lay_filt_p.addWidget(self.de_p_ate, 1, 5)
        lay_filt_p.addWidget(self.btn_cal_p_ate, 1, 6)

        lay_esq.addWidget(self.grp_filtros_pastas)

        # --- Filtros ARQUIVOS ---
        self.grp_filtros_arquivos = QGroupBox("Filtros (Arquivos)")
        lay_filt_a = QGridLayout(self.grp_filtros_arquivos)

        self.txt_nomes_arquivos = QLineEdit(placeholderText="Nome do arquivo (vários separados por vírgula, sem espaços)")

        self.chk_data_a = QCheckBox("Filtrar por Data de modificação"); self.chk_data_a.setChecked(True)
        self.de_a_de = QDateEdit(calendarPopup=True); self.de_a_de.setDisplayFormat("dd/MM/yyyy")
        self.de_a_ate = QDateEdit(calendarPopup=True); self.de_a_ate.setDisplayFormat("dd/MM/yyyy")
        self.de_a_de.setDate(hoje); self.de_a_ate.setDate(hoje)
        self.btn_cal_a_de = QPushButton("📅"); self.btn_cal_a_de.setFixedWidth(40); self.btn_cal_a_de.setStyleSheet("padding: 6px;")
        self.btn_cal_a_ate = QPushButton("📅"); self.btn_cal_a_ate.setFixedWidth(40); self.btn_cal_a_ate.setStyleSheet("padding: 6px;")

        self.chk_tamanho = QCheckBox("Filtrar por Tamanho (KB)")
        self.txt_tam_de = QLineEdit(placeholderText="De (KB)")
        self.txt_tam_ate = QLineEdit(placeholderText="Até (KB)")
        only_int = QIntValidator(0, 2_147_483_647)
        self.txt_tam_de.setValidator(only_int); self.txt_tam_ate.setValidator(only_int)
        self.txt_tam_de.setEnabled(False); self.txt_tam_ate.setEnabled(False)

        self.cmb_ext = QComboBox()
        self.cmb_ext.addItems([
            "Todos", "xml", "txt", "pdf",
            "jpg", "jpeg", "png", "gif", "bmp", "webp",
            "csv", "xlsx", "docx", "pptx"
        ])

        lay_filt_a.addWidget(QLabel("Nome do arquivo:"), 0, 0)
        lay_filt_a.addWidget(self.txt_nomes_arquivos, 0, 1, 1, 6)

        lay_filt_a.addWidget(self.chk_data_a, 1, 0)
        lay_filt_a.addWidget(QLabel("De:"), 1, 1)
        lay_filt_a.addWidget(self.de_a_de, 1, 2)
        lay_filt_a.addWidget(self.btn_cal_a_de, 1, 3)
        lay_filt_a.addWidget(QLabel("Até:"), 1, 4)
        lay_filt_a.addWidget(self.de_a_ate, 1, 5)
        lay_filt_a.addWidget(self.btn_cal_a_ate, 1, 6)

        lay_filt_a.addWidget(self.chk_tamanho, 2, 0)
        lay_filt_a.addWidget(self.txt_tam_de, 2, 1)
        lay_filt_a.addWidget(self.txt_tam_ate, 2, 2)
        lay_filt_a.addWidget(QLabel("Extensão:"), 2, 4)
        lay_filt_a.addWidget(self.cmb_ext, 2, 5)

        lay_esq.addWidget(self.grp_filtros_arquivos)

        # Botão COPIAR
        self.btn_copiar = QPushButton("COPIAR PARA DESTINO")
        self.btn_copiar.setMinimumHeight(48)
        lay_esq.addWidget(self.btn_copiar)

        # -------- DIREITA (Destino + log + progresso) --------
        self.grp_direita = QGroupBox("Destino")
        lay_dir = QVBoxLayout(self.grp_direita)
        paines.addWidget(self.grp_direita, stretch=1)

        barra_dir = QHBoxLayout()
        self.txt_destino = QLineEdit(CAMINHO_PADRAO)
        self.btn_browse_destino = QPushButton("Procurar…")
        self.btn_browse_destino.setToolTip("Selecione uma PASTA de destino (será criada se não existir)")
        barra_dir.addWidget(self.txt_destino, stretch=1)
        barra_dir.addWidget(self.btn_browse_destino)
        lay_dir.addLayout(barra_dir)

        self.txt_log = QTextEdit(); self.txt_log.setReadOnly(True)
        self.txt_log.setPlaceholderText("Logs de operação aparecerão aqui…")
        lay_dir.addWidget(self.txt_log, stretch=1)

        self.progresso = QProgressBar()
        lay_dir.addWidget(self.progresso)

        # Estado inicial de grupos
        self._atualizar_estado_grupos()

    def _conectar_sinais(self):
        self.btn_browse_origem.clicked.connect(lambda: self._selecionar_pasta(self.txt_origem))
        self.btn_browse_destino.clicked.connect(lambda: self._selecionar_pasta(self.txt_destino))

        self.rb_pastas.toggled.connect(self._atualizar_estado_grupos)
        self.rb_arquivos.toggled.connect(self._atualizar_estado_grupos)

        self.chk_tamanho.toggled.connect(lambda v: (self.txt_tam_de.setEnabled(v), self.txt_tam_ate.setEnabled(v)))

        self.btn_cal_p_de.clicked.connect(lambda: self._forcar_popup(self.de_p_de))
        self.btn_cal_p_ate.clicked.connect(lambda: self._forcar_popup(self.de_p_ate))
        self.btn_cal_a_de.clicked.connect(lambda: self._forcar_popup(self.de_a_de))
        self.btn_cal_a_ate.clicked.connect(lambda: self._forcar_popup(self.de_a_ate))

        self.btn_copiar.clicked.connect(self._on_copiar)

    # ------------- UI helpers -------------
    def _forcar_popup(self, de: QDateEdit):
        de.setFocus()
        de.setCalendarPopup(False)
        de.setCalendarPopup(True)

    def _selecionar_pasta(self, destino_line_edit: QLineEdit):
     pasta = QFileDialog.getExistingDirectory(self, "Selecione uma pasta")
     if pasta:
        destino_line_edit.setText(self._normalizar_caminho(pasta))


    def _atualizar_estado_grupos(self):
        modo_pastas = self.rb_pastas.isChecked()
        self.grp_filtros_pastas.setEnabled(modo_pastas)
        self.grp_filtros_arquivos.setEnabled(not modo_pastas)
    
    def _normalizar_caminho(self, caminho: str) -> str:
    # Converte para o formato nativo do Windows (usa \) e remove barras finais redundantes
        return os.path.normpath(caminho)

    # ============== Lógica de cópia (dispatcher) ==============
    def _on_copiar(self):
        origem = self.txt_origem.text().strip()
        destino = self.txt_destino.text().strip()

        if not origem:
            QMessageBox.warning(self, "Atenção", "Informe a pasta de ORIGEM.")
            return
        if not destino:
            QMessageBox.warning(self, "Atenção", "Informe a pasta de DESTINO.")
            return

        origem_p = Path(origem)
        destino_p = Path(destino)

        if not origem_p.exists() or not origem_p.is_dir():
            QMessageBox.critical(self, "Erro", "A pasta de ORIGEM não existe ou não é uma pasta.")
            return

        try:
            destino_p.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            QMessageBox.critical(self, "Erro", f"Não foi possível criar/validar a pasta de DESTINO:\n{e}")
            return

        # Coleta filtros conforme modo
        if self.rb_pastas.isChecked():
            nomes = normalizar_lista_nomes(self.txt_nomes_pastas.text())
            data_de = self._qdate_start(self.de_p_de) if self.chk_data_p.isChecked() else None
            data_ate = self._qdate_end(self.de_p_ate) if self.chk_data_p.isChecked() else None
            args = dict(modo="pastas", origem=origem_p, destino=destino_p, nomes=nomes, data_de=data_de, data_ate=data_ate)
        else:
            nomes = normalizar_lista_nomes(self.txt_nomes_arquivos.text())
            data_de = self._qdate_start(self.de_a_de) if self.chk_data_a.isChecked() else None
            data_ate = self._qdate_end(self.de_a_ate) if self.chk_data_a.isChecked() else None
            aplica_tam = self.chk_tamanho.isChecked()
            tam_de = int(self.txt_tam_de.text()) if (aplica_tam and self.txt_tam_de.text()) else None
            tam_ate = int(self.txt_tam_ate.text()) if (aplica_tam and self.txt_tam_ate.text()) else None
            ext = self.cmb_ext.currentText().lower()
            args = dict(modo="arquivos", origem=origem_p, destino=destino_p, nomes=nomes,
                        data_de=data_de, data_ate=data_ate, tam_de=tam_de, tam_ate=tam_ate, ext=ext)

        # Inicia QThread
        self._start_worker(args)

    def _start_worker(self, args: dict):
        # evita clicar duas vezes
        self.btn_copiar.setEnabled(False)
        self.txt_log.clear()
        self.progresso.setValue(0)

        # encerra thread anterior se existir
        if self.worker_thread and self.worker_thread.isRunning():
            self.worker_thread.quit()
            self.worker_thread.wait()

        self.worker_thread = QThread(self)
        self.worker = Worker(args)
        self.worker.moveToThread(self.worker_thread)

        # conexões
        self.worker_thread.started.connect(self.worker.run)
        self.worker.sinal_log.connect(self._on_log)
        self.worker.sinal_progresso.connect(self.progresso.setValue)
        self.worker.sinal_concluido.connect(self._on_concluido)

        # limpeza ao terminar
        self.worker.sinal_concluido.connect(self.worker_thread.quit)
        self.worker_thread.finished.connect(self._cleanup_worker)

        self.worker_thread.start()

    def _cleanup_worker(self):
        self.worker = None
        self.worker_thread = None

    # ------------- Utils -------------
    def _on_log(self, msg: str, erro: bool):
        if erro:
            # evita interpretar caracteres especiais como HTML
            self.txt_log.append(f"[ERRO] {msg}")
        else:
            self.txt_log.append(msg)

    def _on_concluido(self, msg: str):
        self.txt_log.append(msg)
        self.btn_copiar.setEnabled(True)
        self.progresso.setValue(100)

    def _qdate_start(self, qd: QDate) -> datetime:
        return datetime(qd.year(), qd.month(), qd.day(), 0, 0, 0)

    def _qdate_end(self, qd: QDate) -> datetime:
        return datetime(qd.year(), qd.month(), qd.day(), 23, 59, 59)

# ---------------------- excepthook global ----------------------
def _excepthook(tipo, valor, tb):
    # mantém app vivo e mostra erro
    err_txt = "".join(traceback.format_exception(tipo, valor, tb))
    try:
        # Tenta mostrar UI se já existir QApplication
        app = QApplication.instance()
        if app:
            m = QMessageBox()
            m.setIcon(QMessageBox.Icon.Critical)
            m.setWindowTitle("Erro não tratado")
            m.setText("Ocorreu um erro inesperado.")
            m.setDetailedText(err_txt)
            m.exec()
    finally:
        # não chama sys.__excepthook__ para evitar fechar processo
        print(err_txt, file=sys.stderr)

sys.excepthook = _excepthook

# ---------------------- bootstrap ----------------------
def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(APP_QSS)
    w = FileHandlerApp()
    # Escolha um dos dois:
    # w.showMaximized()      # maximizado com bordas do sistema
    w.show()       # tela cheia
    sys.exit(app.exec())

if __name__ == "__main__":
    main()