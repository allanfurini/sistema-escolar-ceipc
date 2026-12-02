
import os
import io
import sqlite3
import secrets
import smtplib
from email.message import EmailMessage
from datetime import datetime
from functools import wraps

from flask import (
    Flask, render_template, request, redirect, url_for, flash, session,
    g, send_file, abort, has_app_context
)
from werkzeug.security import generate_password_hash, check_password_hash


app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "ceipc-secretaria-2026")

STORAGE_DIR = os.environ.get("RENDER_DISK_PATH", "/opt/render/project/src/storage")
if not os.path.isdir(STORAGE_DIR):
    os.makedirs(STORAGE_DIR, exist_ok=True)

DB_NAME = os.path.join(STORAGE_DIR, "escola.db")
PASSING_GRADE = 7.0
STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(STATIC_DIR, exist_ok=True)

DEFAULT_SETTINGS = {
    "school_name": "Centro de Educação Integrado Pedacinho do Céu",
    "school_subtitle": "Sistema Escolar CEIPC",
    "report_title": "Boletim Escolar",
    "city": "Rondonópolis - MT",
    "cnpj": "",
    "coordenacao_label": "Assinatura da Coordenação",
    "direcao_label": "Assinatura da Direção",
}


def get_connection():
    conn = sqlite3.connect(DB_NAME, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    if has_app_context():
        g.setdefault("_db_connections", []).append(conn)
    return conn


@app.teardown_appcontext
def close_db_connections(error=None):
    # Closing also rolls back any unfinished transaction, including failed requests.
    for conn in reversed(g.pop("_db_connections", [])):
        try:
            conn.close()
        except sqlite3.Error:
            app.logger.exception("Falha ao fechar conexão SQLite")


def table_columns(cursor, table_name):
    return {row[1] for row in cursor.execute(f"PRAGMA table_info({table_name})").fetchall()}


def ensure_column(cursor, table_name, column_name, column_type_sql):
    existing = table_columns(cursor, table_name)
    if column_name not in existing:
        cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type_sql}")


def init_db():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS turmas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL,
        serie TEXT NOT NULL,
        turno TEXT NOT NULL,
        ano_letivo TEXT NOT NULL,
        ativa INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS alunos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL,
        data_nascimento TEXT,
        codigo_aluno TEXT,
        observacoes TEXT,
        nome_mae TEXT,
        nome_pai TEXT,
        telefone_responsavel TEXT,
        cpf_aluno TEXT,
        rg_aluno TEXT,
        cpf_mae TEXT,
        rg_mae TEXT,
        cpf_pai TEXT,
        rg_pai TEXT,
        email_responsavel TEXT,
        ativo INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS matriculas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        ativa INTEGER DEFAULT 1,
        data_inicio TEXT DEFAULT CURRENT_TIMESTAMP,
        data_fim TEXT,
        observacoes TEXT,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id),
        FOREIGN KEY (turma_id) REFERENCES turmas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS disciplinas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nome TEXT NOT NULL UNIQUE,
        ativa INTEGER DEFAULT 1
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS turma_disciplinas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        turma_id INTEGER NOT NULL,
        disciplina_id INTEGER NOT NULL,
        UNIQUE(turma_id, disciplina_id),
        FOREIGN KEY (turma_id) REFERENCES turmas(id),
        FOREIGN KEY (disciplina_id) REFERENCES disciplinas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        disciplina_id INTEGER NOT NULL,
        bimestre INTEGER NOT NULL,
        nota REAL NOT NULL,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id),
        FOREIGN KEY (turma_id) REFERENCES turmas(id),
        FOREIGN KEY (disciplina_id) REFERENCES disciplinas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS boletim_itens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        disciplina_id INTEGER NOT NULL,

        b1_n1 REAL, b1_n2 REAL, b1_n3 REAL, b1_n4 REAL, b1_faltas INTEGER,
        b2_n1 REAL, b2_n2 REAL, b2_n3 REAL, b2_n4 REAL, b2_faltas INTEGER,
        b3_n1 REAL, b3_n2 REAL, b3_n3 REAL, b3_n4 REAL, b3_faltas INTEGER,
        b4_n1 REAL, b4_n2 REAL, b4_n3 REAL, b4_n4 REAL, b4_faltas INTEGER,

        UNIQUE(aluno_id, turma_id, disciplina_id),
        FOREIGN KEY (aluno_id) REFERENCES alunos(id),
        FOREIGN KEY (turma_id) REFERENCES turmas(id),
        FOREIGN KEY (disciplina_id) REFERENCES disciplinas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS school_settings (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        school_name TEXT,
        school_subtitle TEXT,
        report_title TEXT,
        city TEXT,
        cnpj TEXT,
        coordenacao_label TEXT,
        direcao_label TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ocorrencias (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        titulo TEXT NOT NULL,
        descricao TEXT NOT NULL,
        data_ocorrencia TEXT DEFAULT CURRENT_TIMESTAMP,
        criado_por TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_externo (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        ano_letivo TEXT,
        escola TEXT,
        municipio TEXT,
        uf TEXT,
        serie TEXT,
        turma TEXT,
        turno TEXT,
        disciplina TEXT NOT NULL,
        nota_final TEXT,
        carga_horaria TEXT,
        faltas TEXT,
        resultado TEXT,
        observacoes TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_documentos (
        aluno_id INTEGER PRIMARY KEY,
        unidade_escolar TEXT,
        cnpj TEXT,
        endereco TEXT,
        numero TEXT,
        bairro TEXT,
        municipio TEXT,
        uf TEXT,
        mantenedora TEXT,
        codigo_matricula TEXT,
        nacionalidade TEXT,
        turno_atual TEXT,
        observacoes_legais TEXT,
        observacoes_gerais TEXT,
        certificado_texto TEXT,
        local_emissao TEXT,
        data_emissao TEXT,
        carimbo_texto TEXT,
        updated_by TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_rendimentos_editaveis (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        ano TEXT,
        serie TEXT,
        escola TEXT,
        municipio TEXT,
        uf TEXT,
        disciplina TEXT,
        nota_conceito TEXT,
        carga_horaria TEXT,
        faltas TEXT,
        resultado TEXT,
        ordem INTEGER DEFAULT 0,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_registros_editaveis (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        ciclo_serie TEXT,
        ano TEXT,
        unidade_escolar TEXT,
        municipio TEXT,
        uf TEXT,
        observacao TEXT,
        ordem INTEGER DEFAULT 0,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_educacao_fisica (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        ano_letivo TEXT,
        serie TEXT,
        aulas_dadas TEXT,
        frequencia TEXT,
        ordem INTEGER DEFAULT 0,
        FOREIGN KEY (aluno_id) REFERENCES alunos(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_periodo_notas (
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        disciplina_id INTEGER NOT NULL,
        b1 REAL, b2 REAL, b3 REAL, b4 REAL,
        updated_by TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (aluno_id, turma_id, disciplina_id)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_periodo_total (
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        carga_horaria TEXT,
        updated_by TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (aluno_id, turma_id)
    )
    """)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS historico_cargas_horarias (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        aluno_id INTEGER NOT NULL,
        turma_id INTEGER NOT NULL,
        disciplina_id INTEGER NOT NULL,
        carga_horaria TEXT,
        updated_by TEXT,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(aluno_id, turma_id, disciplina_id),
        FOREIGN KEY (aluno_id) REFERENCES alunos(id),
        FOREIGN KEY (turma_id) REFERENCES turmas(id),
        FOREIGN KEY (disciplina_id) REFERENCES disciplinas(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        nome TEXT NOT NULL,
        email TEXT,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'secretaria',
        ativo INTEGER DEFAULT 1,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS password_reset_tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        token TEXT NOT NULL UNIQUE,
        usado INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS audit_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        username TEXT,
        action TEXT NOT NULL,
        table_name TEXT,
        record_id INTEGER,
        details TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Migrações seguras (sem apagar dados)
    for column_name, column_type in [
        ("nome_mae", "TEXT"),
        ("nome_pai", "TEXT"),
        ("telefone_responsavel", "TEXT"),
        ("cpf_aluno", "TEXT"),
        ("rg_aluno", "TEXT"),
        ("cpf_mae", "TEXT"),
        ("rg_mae", "TEXT"),
        ("cpf_pai", "TEXT"),
        ("rg_pai", "TEXT"),
        ("email_responsavel", "TEXT"),
        ("foto_path", "TEXT"),
        ("ativo", "INTEGER DEFAULT 1"),
        ("created_at", "TEXT"),
    ]:
        ensure_column(cursor, "alunos", column_name, column_type)

    for column_name, column_type in [
        ("ativa", "INTEGER DEFAULT 1"),
        ("data_inicio", "TEXT"),
        ("data_fim", "TEXT"),
        ("observacoes", "TEXT"),
    ]:
        ensure_column(cursor, "matriculas", column_name, column_type)

    for column_name, column_type in [
        ("ativa", "INTEGER DEFAULT 1"),
        ("created_at", "TEXT"),
    ]:
        ensure_column(cursor, "turmas", column_name, column_type)

    for column_name, column_type in [
        ("ativa", "INTEGER DEFAULT 1"),
    ]:
        ensure_column(cursor, "disciplinas", column_name, column_type)

    for column_name, column_type in [
        ("email", "TEXT"),
    ]:
        ensure_column(cursor, "users", column_name, column_type)

    for column_name, column_type in [
        ("carga_horaria_anual", "TEXT"),
    ]:
        ensure_column(cursor, "historico_documentos", column_name, column_type)

    # Corrige registros antigos sem valor nas novas colunas
    cursor.execute("UPDATE alunos SET ativo = 1 WHERE ativo IS NULL")
    cursor.execute("UPDATE turmas SET ativa = 1 WHERE ativa IS NULL")
    cursor.execute("UPDATE disciplinas SET ativa = 1 WHERE ativa IS NULL")
    cursor.execute("UPDATE matriculas SET ativa = 1 WHERE ativa IS NULL")
    cursor.execute("UPDATE matriculas SET data_inicio = COALESCE(data_inicio, CURRENT_TIMESTAMP)")
    cursor.execute("UPDATE alunos SET created_at = COALESCE(created_at, CURRENT_TIMESTAMP)")
    cursor.execute("UPDATE turmas SET created_at = COALESCE(created_at, CURRENT_TIMESTAMP)")

    existing_settings = cursor.execute("SELECT id FROM school_settings WHERE id = 1").fetchone()
    if not existing_settings:
        cursor.execute(
            """
            INSERT INTO school_settings (id, school_name, school_subtitle, report_title, city, cnpj, coordenacao_label, direcao_label)
            VALUES (1, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                DEFAULT_SETTINGS["school_name"],
                DEFAULT_SETTINGS["school_subtitle"],
                DEFAULT_SETTINGS["report_title"],
                DEFAULT_SETTINGS["city"],
                DEFAULT_SETTINGS["cnpj"],
                DEFAULT_SETTINGS["coordenacao_label"],
                DEFAULT_SETTINGS["direcao_label"],
            ),
        )

    # Cria admin inicial se não existir ninguém
    existing_user = cursor.execute("SELECT id FROM users LIMIT 1").fetchone()
    if not existing_user:
        cursor.execute(
            """
            INSERT INTO users (username, nome, password_hash, role)
            VALUES (?, ?, ?, ?)
            """,
            ("admin", "Administrador", generate_password_hash("admin123"), "admin")
        )

    conn.commit()
    conn.close()


def log_action(action, table_name=None, record_id=None, details=None):
    conn = None
    try:
        conn = get_connection()
        user_id = session.get("user_id")
        username = session.get("username")
        conn.execute(
            """
            INSERT INTO audit_logs (user_id, username, action, table_name, record_id, details)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, username, action, table_name, record_id, details)
        )
        conn.commit()
    except Exception:
        app.logger.exception("Falha ao gravar registro de auditoria")
    finally:
        if conn is not None:
            conn.close()


def get_school_settings(conn=None):
    should_close = False
    if conn is None:
        conn = get_connection()
        should_close = True
    row = conn.execute("SELECT * FROM school_settings WHERE id = 1").fetchone()
    if should_close:
        conn.close()
    if not row:
        return DEFAULT_SETTINGS.copy()
    data = dict(row)
    for key, default in DEFAULT_SETTINGS.items():
        if not data.get(key):
            data[key] = default
    return data


def save_logo_file(file_storage):
    if not file_storage or not file_storage.filename:
        return False
    destination = os.path.join(STATIC_DIR, "logo-escola.png")
    file_storage.save(destination)
    return True


def save_aluno_photo(file_storage, aluno_id):
    if not file_storage or not file_storage.filename:
        return None
    ext = os.path.splitext(file_storage.filename)[1].lower()
    if ext not in [".png", ".jpg", ".jpeg", ".webp"]:
        ext = ".png"
    upload_dir = os.path.join(STORAGE_DIR, "uploads", "alunos")
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"aluno_{aluno_id}{ext}"
    path = os.path.join(upload_dir, filename)
    file_storage.save(path)
    return f"alunos/{filename}"


def send_password_reset_email(user, token):
    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    smtp_from = os.environ.get("SMTP_FROM", smtp_user or "")
    if not smtp_host or not smtp_user or not smtp_password or not smtp_from or not user["email"]:
        return False
    link = url_for("redefinir_senha", token=token, _external=True)
    msg = EmailMessage()
    msg["Subject"] = "Recuperação de senha - Sistema Escolar CEIPC"
    msg["From"] = smtp_from
    msg["To"] = user["email"]
    msg.set_content(f"Olá, {user['nome']}.\n\nClique no link abaixo para redefinir sua senha:\n{link}\n\nSe você não pediu isso, ignore este e-mail.")
    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.starttls()
        server.login(smtp_user, smtp_password)
        server.send_message(msg)
    return True


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    safe_base = os.path.abspath(os.path.join(STORAGE_DIR, "uploads"))
    full_path = os.path.abspath(os.path.join(safe_base, filename))
    if not full_path.startswith(safe_base) or not os.path.exists(full_path):
        abort(404)
    return send_file(full_path)


def current_timestamp():
    return datetime.now().strftime("%d/%m/%Y %H:%M:%S")


def media_notas(*values):
    nums = [float(v) for v in values if v not in (None, "", "None")]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 1)


def media_anual(medias):
    nums = [float(v) for v in medias if v not in (None, "", "None")]
    if not nums:
        return None
    return round(sum(nums) / len(nums), 1)


def resultado_por_media(media):
    if media is None:
        return ""
    return "APROVADO" if media >= PASSING_GRADE else "RECUPERAÇÃO"


def nota_css_class(media):
    if media is None:
        return ""
    return "media-ok" if media >= PASSING_GRADE else "media-bad"


def serie_indice(valor):
    """Converte descrições como 1º Ano, 1ª série, 6/7 em uma coluna de 1 a 9."""
    import re
    texto = (valor or "").strip().lower()
    if not texto:
        return None
    numeros = re.findall(r"\d+", texto)
    if not numeros:
        return None
    numero = int(numeros[0])
    return numero if 1 <= numero <= 9 else None


def montar_matriz_historico(aluno, linhas, rendimentos_editaveis, historico_externo):
    """Monta disciplinas nas linhas e séries nas colunas sem alterar os dados originais."""
    matriz = {}

    def adicionar(disciplina, serie, nota="", ch="", faltas="", resultado="", prioridade=0):
        disciplina = (disciplina or "").strip()
        idx = serie_indice(serie)
        if not disciplina or not idx:
            return
        chave = disciplina.casefold()
        linha = matriz.setdefault(chave, {"disciplina": disciplina, "series": {}})
        atual = linha["series"].get(idx)
        if atual is None or prioridade >= atual.get("prioridade", -1):
            linha["series"][idx] = {
                "nota": "" if nota is None else str(nota),
                "ch": "" if ch is None else str(ch),
                "faltas": "" if faltas is None else str(faltas),
                "resultado": "" if resultado is None else str(resultado),
                "prioridade": prioridade,
            }

    # Registros antigos simplificados têm prioridade menor.
    for item in historico_externo:
        adicionar(item["disciplina"], item["serie"], item["nota_final"], item["carga_horaria"], item["faltas"], item["resultado"], 1)

    # Linhas editáveis têm prioridade sobre importações antigas.
    for item in rendimentos_editaveis:
        adicionar(item["disciplina"], item["serie"], item["nota_conceito"], item["carga_horaria"], item["faltas"], item["resultado"], 2)

    # O diário atual tem prioridade máxima para a série atual, sem apagar anos anteriores.
    serie_atual = aluno["turma_serie"] if aluno else ""
    for item in linhas:
        b1 = media_notas(item["b1_n1"], item["b1_n2"], item["b1_n3"], item["b1_n4"])
        b2 = media_notas(item["b2_n1"], item["b2_n2"], item["b2_n3"], item["b2_n4"])
        b3 = media_notas(item["b3_n1"], item["b3_n2"], item["b3_n3"], item["b3_n4"])
        b4 = media_notas(item["b4_n1"], item["b4_n2"], item["b4_n3"], item["b4_n4"])
        if any(v is None for v in (b1, b2, b3, b4)):
            continue
        anual = media_anual([b1, b2, b3, b4])
        faltas = sum((item[f"b{i}_faltas"] or 0) for i in range(1, 5))
        adicionar(
            item["disciplina_nome"], item["serie_historico"] if "serie_historico" in item.keys() else serie_atual, format_nota(anual),
            item["carga_horaria_historico"] or "", faltas if faltas else "",
            resultado_por_media(anual), 3
        )

    return sorted(matriz.values(), key=lambda x: x["disciplina"].casefold())


def format_nota(value):
    if value in (None, ""):
        return ""
    return f"{float(value):.1f}".replace(".", ",")


def aluno_com_turma(conn, aluno_id):
    return conn.execute(
        """
        SELECT alunos.*,
               turmas.id AS turma_id,
               turmas.nome AS turma_nome,
               turmas.serie AS turma_serie,
               turmas.turno AS turma_turno,
               turmas.ano_letivo
        FROM alunos
        LEFT JOIN matriculas
            ON matriculas.aluno_id = alunos.id
           AND matriculas.ativa = 1
        LEFT JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE alunos.id = ?
        """,
        (aluno_id,),
    ).fetchone()


def turma_atual_do_aluno(conn, aluno_id):
    return conn.execute(
        """
        SELECT turma_id, id
        FROM matriculas
        WHERE aluno_id = ? AND ativa = 1
        ORDER BY id DESC LIMIT 1
        """,
        (aluno_id,)
    ).fetchone()


def atualizar_turma_aluno(conn, aluno_id, nova_turma_id, observacao="Alteração manual de turma"):
    atual = turma_atual_do_aluno(conn, aluno_id)
    if not nova_turma_id:
        if atual:
            conn.execute(
                "UPDATE matriculas SET ativa = 0, data_fim = CURRENT_TIMESTAMP, observacoes = ? WHERE id = ?",
                ("Matrícula desativada", atual["id"])
            )
        return

    nova_turma_id = int(nova_turma_id)
    if atual and int(atual["turma_id"]) == nova_turma_id:
        return

    if atual:
        conn.execute(
            "UPDATE matriculas SET ativa = 0, data_fim = CURRENT_TIMESTAMP, observacoes = ? WHERE id = ?",
            (observacao, atual["id"])
        )

    conn.execute(
        """
        INSERT INTO matriculas (aluno_id, turma_id, ativa, data_inicio, observacoes)
        VALUES (?, ?, 1, CURRENT_TIMESTAMP, ?)
        """,
        (aluno_id, nova_turma_id, observacao)
    )


@app.before_request
def load_logged_user():
    user_id = session.get("user_id")
    g.user = None
    if user_id:
        conn = get_connection()
        g.user = conn.execute(
            "SELECT * FROM users WHERE id = ? AND ativo = 1",
            (user_id,)
        ).fetchone()
        conn.close()


@app.context_processor
def inject_global_vars():
    logo_exists = os.path.exists(os.path.join(app.static_folder, "logo-escola.png"))
    settings = get_school_settings()
    default_admin_active = False
    conn = get_connection()
    row = conn.execute("SELECT ativo FROM users WHERE username = 'admin' LIMIT 1").fetchone()
    conn.close()
    if row and int(row["ativo"] or 0) == 1:
        default_admin_active = True
    return dict(
        media_notas=media_notas,
        media_anual=media_anual,
        resultado_por_media=resultado_por_media,
        nota_css_class=nota_css_class,
        format_nota=format_nota,
        PASSING_GRADE=PASSING_GRADE,
        logo_exists=logo_exists,
        current_year=datetime.now().year,
        now_label=current_timestamp(),
        school_settings=settings,
        default_admin_active=default_admin_active,
    )


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        return view(**kwargs)
    return wrapped_view


def admin_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if g.user is None:
            return redirect(url_for("login", next=request.path))
        if g.user["role"] != "admin":
            flash("Acesso restrito ao administrador.")
            return redirect(url_for("index"))
        return view(**kwargs)
    return wrapped_view


@app.route("/recuperar-senha", methods=["GET", "POST"])
def recuperar_senha():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        conn = get_connection()
        user = conn.execute("SELECT * FROM users WHERE email = ? AND ativo = 1", (email,)).fetchone()
        if user:
            token = secrets.token_urlsafe(32)
            conn.execute("INSERT INTO password_reset_tokens (user_id, token) VALUES (?, ?)", (user["id"], token))
            conn.commit()
            enviado = send_password_reset_email(user, token)
            if enviado:
                flash("Enviamos um link de recuperação para o e-mail cadastrado.")
            else:
                flash("A recuperação por e-mail precisa de SMTP configurado no Render. Peça a um administrador para trocar sua senha.")
        else:
            flash("Se existir usuário ativo com esse e-mail, as instruções serão enviadas.")
        conn.close()
        return redirect(url_for("login"))
    return render_template("recuperar_senha.html")


@app.route("/redefinir-senha/<token>", methods=["GET", "POST"])
def redefinir_senha(token):
    conn = get_connection()
    row = conn.execute("""
        SELECT password_reset_tokens.*, users.username, users.nome
        FROM password_reset_tokens
        INNER JOIN users ON users.id = password_reset_tokens.user_id
        WHERE token = ? AND usado = 0 AND users.ativo = 1
    """, (token,)).fetchone()
    if not row:
        conn.close()
        flash("Link de recuperação inválido ou já utilizado.")
        return redirect(url_for("login"))
    if request.method == "POST":
        senha = request.form.get("senha", "")
        senha2 = request.form.get("senha2", "")
        if len(senha) < 6 or senha != senha2:
            flash("A senha deve ter pelo menos 6 caracteres e as duas senhas devem ser iguais.")
        else:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(senha), row["user_id"]))
            conn.execute("UPDATE password_reset_tokens SET usado = 1 WHERE id = ?", (row["id"],))
            conn.commit()
            conn.close()
            flash("Senha redefinida com sucesso. Faça login com a nova senha.")
            return redirect(url_for("login"))
    conn.close()
    return render_template("redefinir_senha.html", token=token, usuario=row)


@app.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ? AND ativo = 1",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["role"] = user["role"]
            log_action("LOGIN", "users", user["id"], f"Usuário {username} entrou no sistema")
            flash("Login realizado com sucesso.")
            next_url = request.args.get("next") or url_for("index")
            return redirect(next_url)

        flash("Usuário ou senha inválidos.")

    return render_template("login.html")


@app.route("/logout")
def logout():
    if session.get("username"):
        log_action("LOGOUT", "users", session.get("user_id"), f"Usuário {session.get('username')} saiu do sistema")
    session.clear()
    flash("Sessão encerrada.")
    return redirect(url_for("login"))


@app.route("/")
@login_required
def index():
    conn = get_connection()

    total_alunos = conn.execute("SELECT COUNT(*) AS total FROM alunos WHERE ativo = 1").fetchone()["total"]
    total_turmas = conn.execute("SELECT COUNT(*) AS total FROM turmas WHERE ativa = 1").fetchone()["total"]
    total_disciplinas = conn.execute("SELECT COUNT(*) AS total FROM disciplinas WHERE ativa = 1").fetchone()["total"]
    total_boletins = conn.execute("SELECT COUNT(*) AS total FROM boletim_itens").fetchone()["total"]
    total_usuarios = conn.execute("SELECT COUNT(*) AS total FROM users WHERE ativo = 1").fetchone()["total"]
    total_ocorrencias = conn.execute("SELECT COUNT(*) AS total FROM ocorrencias").fetchone()["total"]

    conn.close()

    return render_template(
        "index.html",
        total_alunos=total_alunos,
        total_turmas=total_turmas,
        total_disciplinas=total_disciplinas,
        total_boletins=total_boletins,
        total_usuarios=total_usuarios,
        total_ocorrencias=total_ocorrencias,
    )


@app.route("/turmas", methods=["GET", "POST"])
@login_required
def turmas():
    conn = get_connection()

    if request.method == "POST":
        nome = request.form["nome"].strip()
        serie = request.form["serie"].strip()
        turno = request.form["turno"].strip()
        ano_letivo = request.form["ano_letivo"].strip()

        if nome and serie and turno and ano_letivo:
            cursor = conn.execute(
                "INSERT INTO turmas (nome, serie, turno, ano_letivo) VALUES (?, ?, ?, ?)",
                (nome, serie, turno, ano_letivo),
            )
            conn.commit()
            log_action("CRIAR_TURMA", "turmas", cursor.lastrowid, f"{nome} / {serie} / {ano_letivo}")
            flash("Turma cadastrada com sucesso.")
            conn.close()
            return redirect(url_for("turmas"))

    lista_turmas = conn.execute(
        "SELECT * FROM turmas WHERE ativa = 1 ORDER BY ano_letivo DESC, serie ASC, nome ASC"
    ).fetchall()
    conn.close()
    return render_template("turmas.html", turmas=lista_turmas)


@app.route("/turmas/<int:turma_id>/editar", methods=["GET", "POST"])
@login_required
def editar_turma(turma_id):
    conn = get_connection()
    turma = conn.execute("SELECT * FROM turmas WHERE id = ? AND ativa = 1", (turma_id,)).fetchone()
    if not turma:
        conn.close()
        flash("Turma não encontrada.")
        return redirect(url_for("turmas"))
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        serie = request.form.get("serie", "").strip()
        turno = request.form.get("turno", "").strip()
        ano_letivo = request.form.get("ano_letivo", "").strip()
        if nome and serie and turno and ano_letivo:
            conn.execute("UPDATE turmas SET nome = ?, serie = ?, turno = ?, ano_letivo = ? WHERE id = ?",
                         (nome, serie, turno, ano_letivo, turma_id))
            conn.commit()
            conn.close()
            log_action("EDITAR_TURMA", "turmas", turma_id, f"{nome} / {serie} / {ano_letivo}")
            flash("Turma atualizada com sucesso.")
            return redirect(url_for("turmas"))
        flash("Preencha todos os campos da turma.")
    conn.close()
    return render_template("turma_editar.html", turma=turma)


@app.route("/turmas/<int:turma_id>/excluir", methods=["POST"])
@admin_required
def excluir_turma(turma_id):
    confirmacao = request.form.get("confirmacao", "").strip().upper()
    if confirmacao != "EXCLUIR":
        flash("Para excluir/desativar a turma, digite EXCLUIR no campo de confirmação.")
        return redirect(url_for("turmas"))
    conn = get_connection()
    turma = conn.execute("SELECT * FROM turmas WHERE id = ?", (turma_id,)).fetchone()
    if not turma:
        conn.close()
        flash("Turma não encontrada.")
        return redirect(url_for("turmas"))
    conn.execute("UPDATE turmas SET ativa = 0 WHERE id = ?", (turma_id,))
    conn.commit()
    conn.close()
    log_action("EXCLUIR_TURMA", "turmas", turma_id, f"Turma {turma['nome']} desativada")
    flash("Turma desativada com sucesso. Os históricos dos alunos não foram apagados.")
    return redirect(url_for("turmas"))


@app.route("/turmas/<int:turma_id>/disciplinas", methods=["GET", "POST"])
@login_required
def turma_disciplinas(turma_id):
    conn = get_connection()
    turma = conn.execute("SELECT * FROM turmas WHERE id = ? AND ativa = 1", (turma_id,)).fetchone()
    if not turma:
        conn.close()
        flash("Turma não encontrada.")
        return redirect(url_for("turmas"))

    if request.method == "POST":
        selecionadas = request.form.getlist("disciplinas")
        conn.execute("DELETE FROM turma_disciplinas WHERE turma_id = ?", (turma_id,))
        for disciplina_id in selecionadas:
            conn.execute(
                "INSERT OR IGNORE INTO turma_disciplinas (turma_id, disciplina_id) VALUES (?, ?)",
                (turma_id, disciplina_id),
            )
        conn.commit()
        log_action("VINCULAR_DISCIPLINAS_TURMA", "turma_disciplinas", turma_id, f"Turma {turma['nome']} atualizada")
        flash("Disciplinas da turma atualizadas com sucesso.")
        conn.close()
        return redirect(url_for("turma_disciplinas", turma_id=turma_id))

    disciplinas = conn.execute(
        "SELECT * FROM disciplinas WHERE ativa = 1 ORDER BY nome ASC"
    ).fetchall()
    selecionadas = {
        row["disciplina_id"]
        for row in conn.execute(
            "SELECT disciplina_id FROM turma_disciplinas WHERE turma_id = ?", (turma_id,)
        ).fetchall()
    }
    conn.close()
    return render_template(
        "turma_disciplinas.html",
        turma=turma,
        disciplinas=disciplinas,
        selecionadas=selecionadas,
    )


@app.route("/alunos", methods=["GET", "POST"])
@login_required
def alunos():
    conn = get_connection()

    if request.method == "POST":
        payload = {
            "nome": request.form.get("nome", "").strip(),
            "data_nascimento": request.form.get("data_nascimento", "").strip(),
            "codigo_aluno": request.form.get("codigo_aluno", "").strip(),
            "observacoes": request.form.get("observacoes", "").strip(),
            "nome_mae": request.form.get("nome_mae", "").strip(),
            "nome_pai": request.form.get("nome_pai", "").strip(),
            "telefone_responsavel": request.form.get("telefone_responsavel", "").strip(),
            "email_responsavel": request.form.get("email_responsavel", "").strip(),
            "cpf_aluno": request.form.get("cpf_aluno", "").strip(),
            "rg_aluno": request.form.get("rg_aluno", "").strip(),
            "cpf_mae": request.form.get("cpf_mae", "").strip(),
            "rg_mae": request.form.get("rg_mae", "").strip(),
            "cpf_pai": request.form.get("cpf_pai", "").strip(),
            "rg_pai": request.form.get("rg_pai", "").strip(),
        }
        turma_id = request.form.get("turma_id", "").strip()

        if payload["nome"]:
            cursor = conn.execute(
                """
                INSERT INTO alunos
                (nome, data_nascimento, codigo_aluno, observacoes,
                 nome_mae, nome_pai, telefone_responsavel, email_responsavel,
                 cpf_aluno, rg_aluno, cpf_mae, rg_mae, cpf_pai, rg_pai)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["nome"], payload["data_nascimento"], payload["codigo_aluno"], payload["observacoes"],
                    payload["nome_mae"], payload["nome_pai"], payload["telefone_responsavel"], payload["email_responsavel"],
                    payload["cpf_aluno"], payload["rg_aluno"], payload["cpf_mae"], payload["rg_mae"],
                    payload["cpf_pai"], payload["rg_pai"],
                ),
            )
            aluno_id = cursor.lastrowid
            foto_path = save_aluno_photo(request.files.get("foto_aluno"), aluno_id)
            if foto_path:
                conn.execute("UPDATE alunos SET foto_path = ? WHERE id = ?", (foto_path, aluno_id))
            if turma_id:
                atualizar_turma_aluno(conn, aluno_id, turma_id, "Vínculo inicial do aluno")
            conn.commit()
            log_action("CRIAR_ALUNO", "alunos", aluno_id, payload["nome"])
            flash("Aluno cadastrado com sucesso.")
            conn.close()
            return redirect(url_for("alunos"))

        flash("Nome do aluno é obrigatório.")

    lista_turmas = conn.execute(
        "SELECT * FROM turmas WHERE ativa = 1 ORDER BY ano_letivo DESC, serie ASC, nome ASC"
    ).fetchall()

    lista_alunos = conn.execute(
        """
        SELECT alunos.*,
               turmas.nome AS turma_nome,
               turmas.serie AS turma_serie,
               turmas.ano_letivo AS turma_ano
        FROM alunos
        LEFT JOIN matriculas
            ON matriculas.aluno_id = alunos.id
           AND matriculas.ativa = 1
        LEFT JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE alunos.ativo = 1
        ORDER BY alunos.nome ASC
        """
    ).fetchall()

    conn.close()
    return render_template("alunos.html", alunos=lista_alunos, turmas=lista_turmas)


@app.route("/alunos/<int:aluno_id>/editar", methods=["GET", "POST"])
@login_required
def editar_aluno(aluno_id):
    conn = get_connection()
    aluno = aluno_com_turma(conn, aluno_id)
    if not aluno or not aluno["ativo"]:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("alunos"))

    if request.method == "POST":
        payload = {
            "nome": request.form.get("nome", "").strip(),
            "data_nascimento": request.form.get("data_nascimento", "").strip(),
            "codigo_aluno": request.form.get("codigo_aluno", "").strip(),
            "observacoes": request.form.get("observacoes", "").strip(),
            "nome_mae": request.form.get("nome_mae", "").strip(),
            "nome_pai": request.form.get("nome_pai", "").strip(),
            "telefone_responsavel": request.form.get("telefone_responsavel", "").strip(),
            "email_responsavel": request.form.get("email_responsavel", "").strip(),
            "cpf_aluno": request.form.get("cpf_aluno", "").strip(),
            "rg_aluno": request.form.get("rg_aluno", "").strip(),
            "cpf_mae": request.form.get("cpf_mae", "").strip(),
            "rg_mae": request.form.get("rg_mae", "").strip(),
            "cpf_pai": request.form.get("cpf_pai", "").strip(),
            "rg_pai": request.form.get("rg_pai", "").strip(),
        }
        nova_turma_id = request.form.get("turma_id", "").strip()

        conn.execute(
            """
            UPDATE alunos
            SET nome = ?, data_nascimento = ?, codigo_aluno = ?, observacoes = ?,
                nome_mae = ?, nome_pai = ?, telefone_responsavel = ?, email_responsavel = ?,
                cpf_aluno = ?, rg_aluno = ?, cpf_mae = ?, rg_mae = ?, cpf_pai = ?, rg_pai = ?
            WHERE id = ?
            """,
            (
                payload["nome"], payload["data_nascimento"], payload["codigo_aluno"], payload["observacoes"],
                payload["nome_mae"], payload["nome_pai"], payload["telefone_responsavel"], payload["email_responsavel"],
                payload["cpf_aluno"], payload["rg_aluno"], payload["cpf_mae"], payload["rg_mae"],
                payload["cpf_pai"], payload["rg_pai"], aluno_id
            )
        )

        foto_path = save_aluno_photo(request.files.get("foto_aluno"), aluno_id)
        if foto_path:
            conn.execute("UPDATE alunos SET foto_path = ? WHERE id = ?", (foto_path, aluno_id))
        atualizar_turma_aluno(conn, aluno_id, nova_turma_id, "Alteração de turma no cadastro do aluno")
        conn.commit()
        log_action("EDITAR_ALUNO", "alunos", aluno_id, f"Cadastro atualizado: {payload['nome']}")
        flash("Cadastro do aluno atualizado com sucesso.")
        conn.close()
        return redirect(url_for("alunos"))

    turmas = conn.execute(
        "SELECT * FROM turmas WHERE ativa = 1 ORDER BY ano_letivo DESC, serie ASC, nome ASC"
    ).fetchall()
    historico_turmas = conn.execute(
        """
        SELECT matriculas.*, turmas.nome AS turma_nome, turmas.serie, turmas.turno, turmas.ano_letivo
        FROM matriculas
        INNER JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE matriculas.aluno_id = ?
        ORDER BY matriculas.id DESC
        """,
        (aluno_id,)
    ).fetchall()
    conn.close()
    return render_template("aluno_editar.html", aluno=aluno, turmas=turmas, historico_turmas=historico_turmas)


@app.route("/alunos/<int:aluno_id>/excluir", methods=["GET", "POST"])
@login_required
def excluir_aluno(aluno_id):
    conn = get_connection()
    aluno = aluno_com_turma(conn, aluno_id)
    if not aluno or not aluno["ativo"]:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("alunos"))

    if request.method == "POST":
        confirmation_text = request.form.get("confirmation_text", "").strip().upper()
        confirmation_name = request.form.get("confirmation_name", "").strip()
        if confirmation_text != "EXCLUIR" or confirmation_name != aluno["nome"]:
            flash('Confirmação inválida. Digite EXCLUIR e o nome completo do aluno.')
        else:
            conn.execute("UPDATE alunos SET ativo = 0 WHERE id = ?", (aluno_id,))
            conn.execute(
                "UPDATE matriculas SET ativa = 0, data_fim = CURRENT_TIMESTAMP, observacoes = ? WHERE aluno_id = ? AND ativa = 1",
                ("Exclusão lógica do cadastro", aluno_id)
            )
            conn.commit()
            log_action("EXCLUIR_ALUNO", "alunos", aluno_id, f"Exclusão lógica do aluno {aluno['nome']}")
            flash("Aluno excluído com segurança.")
            conn.close()
            return redirect(url_for("alunos"))

    conn.close()
    return render_template("aluno_excluir.html", aluno=aluno)


@app.route("/disciplinas", methods=["GET", "POST"])
@login_required
def disciplinas():
    conn = get_connection()

    if request.method == "POST":
        nome = request.form["nome"].strip()
        if nome:
            try:
                cursor = conn.execute("INSERT INTO disciplinas (nome) VALUES (?)", (nome,))
                conn.commit()
                log_action("CRIAR_DISCIPLINA", "disciplinas", cursor.lastrowid, nome)
                flash("Disciplina cadastrada com sucesso.")
            except sqlite3.IntegrityError:
                flash("Essa disciplina já existe.")
            conn.close()
            return redirect(url_for("disciplinas"))

    lista_disciplinas = conn.execute(
        "SELECT * FROM disciplinas WHERE ativa = 1 ORDER BY nome ASC"
    ).fetchall()
    conn.close()
    return render_template("disciplinas.html", disciplinas=lista_disciplinas)


@app.route("/notas", methods=["GET", "POST"])
@login_required
def notas():
    conn = get_connection()

    if request.method == "POST":
        aluno_id = request.form["aluno_id"]
        turma_id = request.form["turma_id"]
        disciplina_id = request.form["disciplina_id"]
        bimestre = request.form["bimestre"]
        nota = request.form["nota"]

        conn.execute(
            """
            INSERT INTO notas (aluno_id, turma_id, disciplina_id, bimestre, nota)
            VALUES (?, ?, ?, ?, ?)
            """,
            (aluno_id, turma_id, disciplina_id, bimestre, nota),
        )
        conn.commit()
        log_action("LANCAR_NOTA_SIMPLES", "notas", None, f"Aluno {aluno_id}, disciplina {disciplina_id}, bimestre {bimestre}")
        conn.close()
        flash("Nota lançada com sucesso.")
        return redirect(url_for("notas"))

    lista_alunos = conn.execute(
        """
        SELECT alunos.id, alunos.nome, turmas.nome AS turma_nome
        FROM alunos
        LEFT JOIN matriculas
            ON matriculas.aluno_id = alunos.id
           AND matriculas.ativa = 1
        LEFT JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE alunos.ativo = 1
        ORDER BY alunos.nome ASC
        """
    ).fetchall()

    lista_turmas = conn.execute("SELECT * FROM turmas WHERE ativa = 1 ORDER BY nome ASC").fetchall()
    lista_disciplinas = conn.execute("SELECT * FROM disciplinas WHERE ativa = 1 ORDER BY nome ASC").fetchall()

    conn.close()
    return render_template(
        "notas.html",
        alunos=lista_alunos,
        turmas=lista_turmas,
        disciplinas=lista_disciplinas,
    )


@app.route("/notas/listar")
@login_required
def listar_notas():
    conn = get_connection()

    turma_id = request.args.get("turma_id", "").strip()
    query = """
        SELECT
            notas.id,
            alunos.nome AS aluno_nome,
            turmas.nome AS turma_nome,
            disciplinas.nome AS disciplina_nome,
            notas.bimestre,
            notas.nota
        FROM notas
        INNER JOIN alunos ON alunos.id = notas.aluno_id
        INNER JOIN turmas ON turmas.id = notas.turma_id
        INNER JOIN disciplinas ON disciplinas.id = notas.disciplina_id
    """
    params = []
    if turma_id:
        query += " WHERE turmas.id = ? "
        params.append(turma_id)
    query += " ORDER BY turmas.nome ASC, alunos.nome ASC, disciplinas.nome ASC, notas.bimestre ASC "
    lista_notas = conn.execute(query, params).fetchall()
    lista_turmas = conn.execute("SELECT * FROM turmas WHERE ativa = 1 ORDER BY nome ASC").fetchall()
    conn.close()
    return render_template("listar_notas.html", notas=lista_notas, turmas=lista_turmas, turma_id=turma_id)


@app.route("/diario", methods=["GET", "POST"])
@login_required
def diario():
    conn = get_connection()
    turma_id = request.values.get("turma_id", "").strip()
    aluno_id = request.values.get("aluno_id", "").strip()

    if request.method == "POST" and turma_id and aluno_id:
        try:
            # Acquire the write reservation before reading or updating diary rows.
            conn.execute("BEGIN IMMEDIATE")
            disciplinas_da_turma = conn.execute(
                """
                SELECT disciplinas.*
                FROM turma_disciplinas
                INNER JOIN disciplinas ON disciplinas.id = turma_disciplinas.disciplina_id
                WHERE turma_disciplinas.turma_id = ?
                ORDER BY disciplinas.nome ASC
                """,
                (turma_id,),
            ).fetchall()

            campos = [
                "b1_n1", "b1_n2", "b1_n3", "b1_n4", "b1_faltas",
                "b2_n1", "b2_n2", "b2_n3", "b2_n4", "b2_faltas",
                "b3_n1", "b3_n2", "b3_n3", "b3_n4", "b3_faltas",
                "b4_n1", "b4_n2", "b4_n3", "b4_n4", "b4_faltas",
            ]

            for disciplina in disciplinas_da_turma:
                disciplina_id = disciplina["id"]
                existe = conn.execute(
                    "SELECT id FROM boletim_itens WHERE aluno_id = ? AND turma_id = ? AND disciplina_id = ?",
                    (aluno_id, turma_id, disciplina_id),
                ).fetchone()

                valores = {}
                for campo in campos:
                    bruto = request.form.get(f"{disciplina_id}_{campo}", "").strip()
                    if bruto == "":
                        valores[campo] = None
                    else:
                        valores[campo] = int(bruto) if "faltas" in campo else float(bruto.replace(",", "."))

                if existe:
                    set_clause = ", ".join([f"{campo} = ?" for campo in campos])
                    parametros = [valores[campo] for campo in campos] + [existe["id"]]
                    conn.execute(f"UPDATE boletim_itens SET {set_clause} WHERE id = ?", parametros)
                else:
                    colunas = ", ".join(["aluno_id", "turma_id", "disciplina_id"] + campos)
                    placeholders = ", ".join(["?" for _ in range(3 + len(campos))])
                    parametros = [aluno_id, turma_id, disciplina_id] + [valores[campo] for campo in campos]
                    conn.execute(
                        f"INSERT INTO boletim_itens ({colunas}) VALUES ({placeholders})",
                        parametros,
                    )

            conn.commit()
        except (sqlite3.OperationalError, ValueError) as exc:
            conn.rollback()
            if isinstance(exc, sqlite3.OperationalError):
                if not any(word in str(exc).lower() for word in ("locked", "busy")):
                    raise
                app.logger.warning("Diário ocupado; nenhuma alteração gravada")
                flash("Banco de dados temporariamente ocupado. Nenhuma alteração foi salva. Os valores digitados foram mantidos; tente salvar novamente.")
            else:
                flash("Existe um valor inválido no diário. Nenhuma alteração foi salva; confira os campos e tente novamente.")
        else:
            conn.close()
            log_action("SALVAR_DIARIO", "boletim_itens", int(aluno_id), f"Diário salvo do aluno {aluno_id}")
            flash("Diário do aluno salvo com sucesso.")
            return redirect(url_for("diario", turma_id=turma_id, aluno_id=aluno_id))

    turmas = conn.execute(
        "SELECT * FROM turmas WHERE ativa = 1 ORDER BY ano_letivo DESC, serie ASC, nome ASC"
    ).fetchall()
    alunos = []
    aluno = None
    disciplinas_linhas = []

    if turma_id:
        alunos = conn.execute(
            """
            SELECT alunos.*
            FROM matriculas
            INNER JOIN alunos ON alunos.id = matriculas.aluno_id
            WHERE matriculas.turma_id = ?
              AND matriculas.ativa = 1
              AND alunos.ativo = 1
            ORDER BY alunos.nome ASC
            """,
            (turma_id,),
        ).fetchall()

    if turma_id and aluno_id:
        aluno = aluno_com_turma(conn, aluno_id)
        disciplinas_da_turma = conn.execute(
            """
            SELECT disciplinas.*
            FROM turma_disciplinas
            INNER JOIN disciplinas ON disciplinas.id = turma_disciplinas.disciplina_id
            WHERE turma_disciplinas.turma_id = ?
            ORDER BY disciplinas.nome ASC
            """,
            (turma_id,),
        ).fetchall()

        for disciplina in disciplinas_da_turma:
            item = conn.execute(
                "SELECT * FROM boletim_itens WHERE aluno_id = ? AND turma_id = ? AND disciplina_id = ?",
                (aluno_id, turma_id, disciplina["id"]),
            ).fetchone()
            if request.method == "POST":
                draft = dict(item) if item else {}
                for bimestre in range(1, 5):
                    for suffix in ("n1", "n2", "n3", "n4", "faltas"):
                        campo = f"b{bimestre}_{suffix}"
                        bruto = request.form.get(f"{disciplina['id']}_{campo}", "").strip()
                        try:
                            draft[campo] = (int(bruto) if suffix == "faltas" else float(bruto.replace(",", "."))) if bruto else None
                        except ValueError:
                            # Invalid number inputs are blanked; other valid entries remain.
                            draft[campo] = None
                item = draft
            disciplinas_linhas.append({"disciplina": disciplina, "item": item})

    conn.close()
    return render_template(
        "diario.html",
        turmas=turmas,
        alunos=alunos,
        turma_id=turma_id,
        aluno_id=aluno_id,
        aluno=aluno,
        disciplinas_linhas=disciplinas_linhas,
    )


@app.route("/boletim/<int:aluno_id>")
@login_required
def boletim(aluno_id):
    conn = get_connection()
    aluno = aluno_com_turma(conn, aluno_id)
    if not aluno:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("alunos"))

    linhas = conn.execute(
        """
        SELECT boletim_itens.*, disciplinas.nome AS disciplina_nome,
               historico_cargas_horarias.carga_horaria AS carga_horaria_historico
        FROM boletim_itens
        INNER JOIN disciplinas ON disciplinas.id = boletim_itens.disciplina_id
        LEFT JOIN historico_cargas_horarias
          ON historico_cargas_horarias.aluno_id = boletim_itens.aluno_id
         AND historico_cargas_horarias.turma_id = boletim_itens.turma_id
         AND historico_cargas_horarias.disciplina_id = boletim_itens.disciplina_id
        WHERE boletim_itens.aluno_id = ? AND boletim_itens.turma_id = ?
        ORDER BY disciplinas.nome ASC
        """,
        (aluno_id, aluno["turma_id"]),
    ).fetchall()

    historico_matriculas = conn.execute(
        """
        SELECT matriculas.*, turmas.nome AS turma_nome, turmas.serie, turmas.turno, turmas.ano_letivo
        FROM matriculas
        INNER JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE matriculas.aluno_id = ?
        ORDER BY turmas.ano_letivo DESC, matriculas.id DESC
        """,
        (aluno_id,)
    ).fetchall()
    conn.close()
    return render_template("boletim.html", aluno=aluno, linhas=linhas, historico_matriculas=historico_matriculas)


def periodo_historico(conn, aluno_id):
    # A matrícula mais recente permanece disponível mesmo após transferência.
    periodo = conn.execute("""
        SELECT m.id AS matricula_id, m.turma_id, m.ativa, m.data_inicio, m.data_fim,
               t.ano_letivo, t.serie, t.nome AS turma_nome, t.turno
        FROM matriculas m JOIN turmas t ON t.id = m.turma_id
        WHERE m.aluno_id = ?
        ORDER BY t.ano_letivo DESC, m.ativa DESC, m.id DESC LIMIT 1
    """, (aluno_id,)).fetchone()
    if not periodo:
        return None, [], ""
    turma_id = periodo["turma_id"]
    rows = conn.execute("""
        SELECT d.id AS disciplina_id, d.nome AS disciplina_nome,
               b.*, n.b1 AS manual1, n.b2 AS manual2, n.b3 AS manual3, n.b4 AS manual4,
               h.carga_horaria
        FROM disciplinas d
        LEFT JOIN boletim_itens b ON b.disciplina_id = d.id AND b.aluno_id = ? AND b.turma_id = ?
        LEFT JOIN historico_periodo_notas n ON n.disciplina_id = d.id AND n.aluno_id = ? AND n.turma_id = ?
        LEFT JOIN historico_cargas_horarias h ON h.disciplina_id = d.id AND h.aluno_id = ? AND h.turma_id = ?
        WHERE d.id IN (SELECT disciplina_id FROM turma_disciplinas WHERE turma_id = ?)
           OR b.id IS NOT NULL OR n.disciplina_id IS NOT NULL OR h.disciplina_id IS NOT NULL
        ORDER BY d.nome
    """, (aluno_id, turma_id, aluno_id, turma_id, aluno_id, turma_id, turma_id)).fetchall()
    itens = []
    for row in rows:
        diario = [media_notas(*(row[f"b{i}_n{j}"] for j in range(1, 5))) for i in range(1, 5)]
        manual = [row[f"manual{i}"] for i in range(1, 5)]
        efetivas = [m if m is not None else d for m, d in zip(manual, diario)]
        itens.append(dict(disciplina_id=row["disciplina_id"], disciplina_nome=row["disciplina_nome"],
                          diario=[format_nota(v) for v in diario],
                          manual=[format_nota(v) for v in manual],
                          medias=[format_nota(v) for v in efetivas],
                          carga_horaria=row["carga_horaria"] or ""))
    total = conn.execute("SELECT carga_horaria FROM historico_periodo_total WHERE aluno_id=? AND turma_id=?",
                         (aluno_id, turma_id)).fetchone()
    return periodo, itens, (total["carga_horaria"] or "") if total else ""


@app.route("/historico-transferencia/<int:aluno_id>/periodo", methods=["POST"])
@login_required
def historico_periodo_salvar(aluno_id):
    conn = get_connection()
    periodo, itens, _ = periodo_historico(conn, aluno_id)
    if not periodo or str(periodo["turma_id"]) != request.form.get("periodo_turma_id"):
        flash("A matrícula de referência mudou ou não existe. Revise o período.")
        return redirect(url_for("historico_transferencia_editar", aluno_id=aluno_id))
    turma_id = periodo["turma_id"]
    dados = []
    try:
        for item in itens:
            did = item["disciplina_id"]
            notas = []
            for i in range(1, 5):
                valor = request.form.get(f"periodo_{did}_b{i}", "").strip().replace(",", ".")
                nota = float(valor) if valor else None
                if nota is not None and not (0 <= nota <= 10):
                    raise ValueError("nota fora da faixa")
                notas.append(nota)
            carga = request.form.get(f"periodo_{did}_ch", "").strip()
            dados.append((did, notas, carga))
        total = request.form.get("periodo_total", "").strip()
    except ValueError:
        flash("Informe notas numéricas entre 0 e 10 ou deixe o campo vazio para usar o diário.")
        return redirect(url_for("historico_transferencia_editar", aluno_id=aluno_id, _anchor="ano-em-curso"))
    for did, notas, carga in dados:
        conn.execute("""
            INSERT INTO historico_periodo_notas (aluno_id,turma_id,disciplina_id,b1,b2,b3,b4,updated_by)
            VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(aluno_id,turma_id,disciplina_id) DO UPDATE SET
            b1=excluded.b1,b2=excluded.b2,b3=excluded.b3,b4=excluded.b4,
            updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP
        """, (aluno_id,turma_id,did,*notas,session.get("username")))
        conn.execute("""
            INSERT INTO historico_cargas_horarias (aluno_id,turma_id,disciplina_id,carga_horaria,updated_by)
            VALUES (?,?,?,?,?) ON CONFLICT(aluno_id,turma_id,disciplina_id) DO UPDATE SET
            carga_horaria=excluded.carga_horaria,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP
        """, (aluno_id,turma_id,did,carga,session.get("username")))
    conn.execute("""
        INSERT INTO historico_periodo_total (aluno_id,turma_id,carga_horaria,updated_by)
        VALUES (?,?,?,?) ON CONFLICT(aluno_id,turma_id) DO UPDATE SET
        carga_horaria=excluded.carga_horaria,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP
    """, (aluno_id,turma_id,total,session.get("username")))
    conn.commit()
    log_action("EDITAR_HISTORICO_PERIODO", "historico_periodo_notas", aluno_id, "Notas bimestrais e carga horária de transferência")
    flash("Ano de referência salvo. O diário original não foi alterado.")
    return redirect(url_for("historico_transferencia", aluno_id=aluno_id))


@app.route("/historico-transferencia/<int:aluno_id>")
@login_required
def historico_transferencia(aluno_id):
    conn = get_connection()
    aluno = aluno_com_turma(conn, aluno_id)
    if not aluno:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("alunos"))

    periodo, current_rows, periodo_total = periodo_historico(conn, aluno_id)
    # O ano de referência tem apenas médias bimestrais; os anteriores completos
    # continuam na matriz anual, usando a série da matrícula correspondente.
    linhas = conn.execute("""
        SELECT b.*, d.nome AS disciplina_nome, h.carga_horaria AS carga_horaria_historico,
               t.serie AS serie_historico
        FROM boletim_itens b JOIN disciplinas d ON d.id=b.disciplina_id
        JOIN turmas t ON t.id=b.turma_id
        LEFT JOIN historico_cargas_horarias h ON h.aluno_id=b.aluno_id
          AND h.turma_id=b.turma_id AND h.disciplina_id=b.disciplina_id
        WHERE b.aluno_id=? AND t.ano_letivo < ?
        ORDER BY t.ano_letivo, b.turma_id, d.nome
    """, (aluno_id, periodo["ano_letivo"])).fetchall() if periodo else []

    historico_matriculas = conn.execute(
        """
        SELECT matriculas.*, turmas.nome AS turma_nome, turmas.serie, turmas.turno, turmas.ano_letivo
        FROM matriculas
        INNER JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE matriculas.aluno_id = ?
        ORDER BY turmas.ano_letivo ASC, matriculas.id ASC
        """,
        (aluno_id,)
    ).fetchall()

    historico_externo = conn.execute(
        """
        SELECT * FROM historico_externo
        WHERE aluno_id = ?
        ORDER BY ano_letivo ASC, serie ASC, disciplina ASC, id ASC
        """,
        (aluno_id,)
    ).fetchall()
    documento = conn.execute("SELECT * FROM historico_documentos WHERE aluno_id = ?", (aluno_id,)).fetchone()
    rendimentos_editaveis = conn.execute(
        "SELECT * FROM historico_rendimentos_editaveis WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)
    ).fetchall()
    registros_editaveis = conn.execute(
        "SELECT * FROM historico_registros_editaveis WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)
    ).fetchall()
    educacao_fisica = conn.execute(
        "SELECT * FROM historico_educacao_fisica WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)
    ).fetchall()
    matriz_historico = montar_matriz_historico(aluno, linhas, rendimentos_editaveis, historico_externo)
    series_historico = [{"indice": i, "label": f"{i}º Ano"} for i in range(1, 10)]

    # Registros complementares são independentes das notas.
    registros_complementares = list(registros_editaveis)
    if not registros_complementares:
        vistos = set()
        for hist in historico_matriculas:
            chave = (hist["serie"], hist["ano_letivo"])
            if chave in vistos:
                continue
            vistos.add(chave)
            registros_complementares.append({
                "ciclo_serie": hist["serie"], "ano": hist["ano_letivo"],
                "unidade_escolar": documento["unidade_escolar"] if documento and documento["unidade_escolar"] else get_school_settings(conn)["school_name"],
                "municipio": documento["municipio"] if documento and documento["municipio"] else "Rondonópolis",
                "uf": documento["uf"] if documento and documento["uf"] else "MT",
                "observacao": hist["observacoes"] or ""
            })
        for item in historico_externo:
            chave = (item["serie"], item["ano_letivo"])
            if chave in vistos:
                continue
            vistos.add(chave)
            registros_complementares.append({
                "ciclo_serie": item["serie"], "ano": item["ano_letivo"],
                "unidade_escolar": item["escola"], "municipio": item["municipio"],
                "uf": item["uf"], "observacao": item["observacoes"] or ""
            })

    conn.close()
    return render_template(
        "historico_transferencia.html",
        aluno=aluno, linhas=linhas, historico_matriculas=historico_matriculas,
        historico_externo=historico_externo, documento=documento,
        rendimentos_editaveis=rendimentos_editaveis, registros_editaveis=registros_editaveis,
        registros_complementares=registros_complementares, educacao_fisica=educacao_fisica,
        matriz_historico=matriz_historico, series_historico=series_historico,
        periodo=periodo, current_rows=current_rows, periodo_total=periodo_total,
    )


@app.route("/historico-transferencia/<int:aluno_id>/editar", methods=["GET", "POST"])
@login_required
def historico_transferencia_editar(aluno_id):
    conn = get_connection()
    aluno = aluno_com_turma(conn, aluno_id)
    if not aluno:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("alunos"))

    if request.method == "POST":
        campos = {
            "unidade_escolar": request.form.get("unidade_escolar", "").strip(),
            "cnpj": request.form.get("cnpj", "").strip(),
            "endereco": request.form.get("endereco", "").strip(),
            "numero": request.form.get("numero", "").strip(),
            "bairro": request.form.get("bairro", "").strip(),
            "municipio": request.form.get("municipio", "").strip(),
            "uf": request.form.get("uf", "").strip(),
            "mantenedora": request.form.get("mantenedora", "").strip(),
            "codigo_matricula": request.form.get("codigo_matricula", "").strip(),
            "nacionalidade": request.form.get("nacionalidade", "").strip(),
            "turno_atual": request.form.get("turno_atual", "").strip(),
            "observacoes_legais": request.form.get("observacoes_legais", "").strip(),
            "observacoes_gerais": request.form.get("observacoes_gerais", "").strip(),
            "certificado_texto": request.form.get("certificado_texto", "").strip(),
            "local_emissao": request.form.get("local_emissao", "").strip(),
            "data_emissao": request.form.get("data_emissao", "").strip(),
            "carimbo_texto": request.form.get("carimbo_texto", "").strip(),
            "carga_horaria_anual": request.form.get("carga_horaria_anual", "").strip(),
        }
        # 20 valores vinculados: aluno_id + 18 campos + usuário responsável.
        conn.execute(
            """
            INSERT INTO historico_documentos
            (aluno_id, unidade_escolar, cnpj, endereco, numero, bairro, municipio, uf, mantenedora,
             codigo_matricula, nacionalidade, turno_atual, observacoes_legais, observacoes_gerais,
             certificado_texto, local_emissao, data_emissao, carimbo_texto, carga_horaria_anual, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(aluno_id) DO UPDATE SET
              unidade_escolar=excluded.unidade_escolar, cnpj=excluded.cnpj, endereco=excluded.endereco,
              numero=excluded.numero, bairro=excluded.bairro, municipio=excluded.municipio, uf=excluded.uf,
              mantenedora=excluded.mantenedora, codigo_matricula=excluded.codigo_matricula,
              nacionalidade=excluded.nacionalidade, turno_atual=excluded.turno_atual,
              observacoes_legais=excluded.observacoes_legais, observacoes_gerais=excluded.observacoes_gerais,
              certificado_texto=excluded.certificado_texto, local_emissao=excluded.local_emissao,
              data_emissao=excluded.data_emissao, carimbo_texto=excluded.carimbo_texto,
              carga_horaria_anual=excluded.carga_horaria_anual, updated_by=excluded.updated_by, updated_at=CURRENT_TIMESTAMP
            """,
            (aluno_id, *campos.values(), session.get("username"))
        )

        conn.execute("DELETE FROM historico_rendimentos_editaveis WHERE aluno_id = ?", (aluno_id,))

        # Nova grade oficial: matérias nas linhas e séries nas colunas.
        matrix_disciplinas = request.form.getlist("matrix_disciplina[]")
        if matrix_disciplinas:
            ordem = 0
            for row_i, disciplina in enumerate(matrix_disciplinas):
                disciplina = disciplina.strip()
                if not disciplina:
                    continue
                for serie_i in range(1, 10):
                    notas = request.form.getlist(f"matrix_nota_{serie_i}[]")
                    cargas = request.form.getlist(f"matrix_ch_{serie_i}[]")
                    nota = notas[row_i].strip() if row_i < len(notas) else ""
                    carga = cargas[row_i].strip() if row_i < len(cargas) else ""
                    if not nota and not carga:
                        continue
                    reg_anos = request.form.getlist("reg_ano[]")
                    reg_escolas = request.form.getlist("reg_escola[]")
                    reg_municipios = request.form.getlist("reg_municipio[]")
                    reg_ufs = request.form.getlist("reg_uf[]")
                    idx_reg = serie_i - 1
                    ano = reg_anos[idx_reg].strip() if idx_reg < len(reg_anos) else ""
                    escola = reg_escolas[idx_reg].strip() if idx_reg < len(reg_escolas) else ""
                    municipio = reg_municipios[idx_reg].strip() if idx_reg < len(reg_municipios) else ""
                    uf = reg_ufs[idx_reg].strip() if idx_reg < len(reg_ufs) else ""
                    conn.execute(
                        """INSERT INTO historico_rendimentos_editaveis
                        (aluno_id, ano, serie, escola, municipio, uf, disciplina, nota_conceito, carga_horaria, faltas, resultado, ordem)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?)""",
                        (aluno_id, ano, f"{serie_i}º Ano", escola, municipio, uf, disciplina, nota, carga, ordem)
                    )
                    ordem += 1
        else:
            # Compatibilidade com formulários de versões anteriores.
            anos = request.form.getlist("rend_ano[]")
            series = request.form.getlist("rend_serie[]")
            escolas = request.form.getlist("rend_escola[]")
            municipios = request.form.getlist("rend_municipio[]")
            ufs = request.form.getlist("rend_uf[]")
            disciplinas = request.form.getlist("rend_disciplina[]")
            notas = request.form.getlist("rend_nota[]")
            cargas = request.form.getlist("rend_ch[]")
            faltas = request.form.getlist("rend_faltas[]")
            resultados = request.form.getlist("rend_resultado[]")
            total = max(map(len, [anos, series, escolas, municipios, ufs, disciplinas, notas, cargas, faltas, resultados]), default=0)
            for i in range(total):
                vals = [lst[i].strip() if i < len(lst) else "" for lst in [anos, series, escolas, municipios, ufs, disciplinas, notas, cargas, faltas, resultados]]
                if any(vals):
                    conn.execute(
                        """INSERT INTO historico_rendimentos_editaveis
                        (aluno_id, ano, serie, escola, municipio, uf, disciplina, nota_conceito, carga_horaria, faltas, resultado, ordem)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (aluno_id, *vals, i)
                    )

        conn.execute("DELETE FROM historico_registros_editaveis WHERE aluno_id = ?", (aluno_id,))
        ciclos = request.form.getlist("reg_ciclo[]")
        reg_anos = request.form.getlist("reg_ano[]")
        reg_escolas = request.form.getlist("reg_escola[]")
        reg_municipios = request.form.getlist("reg_municipio[]")
        reg_ufs = request.form.getlist("reg_uf[]")
        reg_obs = request.form.getlist("reg_obs[]")
        total_reg = max(map(len, [ciclos, reg_anos, reg_escolas, reg_municipios, reg_ufs, reg_obs]), default=0)
        for i in range(total_reg):
            vals = [lst[i].strip() if i < len(lst) else "" for lst in [ciclos, reg_anos, reg_escolas, reg_municipios, reg_ufs, reg_obs]]
            if any(vals):
                conn.execute(
                    """INSERT INTO historico_registros_editaveis
                    (aluno_id, ciclo_serie, ano, unidade_escolar, municipio, uf, observacao, ordem)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""", (aluno_id, *vals, i)
                )

        # A seção específica de Educação Física foi retirada do documento.
        # Os registros antigos permanecem preservados no banco e não são apagados.

        # Atualiza somente a carga horária dos componentes atuais, sem tocar em notas ou anos anteriores.
        current_disciplina_ids = request.form.getlist("current_disciplina_id[]")
        current_chs = request.form.getlist("current_ch[]")
        turma_atual_id = aluno["turma_id"]
        if turma_atual_id:
            for i, disciplina_id in enumerate(current_disciplina_ids):
                disciplina_id = disciplina_id.strip()
                carga = current_chs[i].strip() if i < len(current_chs) else ""
                if disciplina_id:
                    conn.execute(
                        """
                        INSERT INTO historico_cargas_horarias
                        (aluno_id, turma_id, disciplina_id, carga_horaria, updated_by, updated_at)
                        VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                        ON CONFLICT(aluno_id, turma_id, disciplina_id) DO UPDATE SET
                          carga_horaria=excluded.carga_horaria, updated_by=excluded.updated_by, updated_at=CURRENT_TIMESTAMP
                        """,
                        (aluno_id, turma_atual_id, disciplina_id, carga, session.get("username"))
                    )

        conn.commit()
        conn.close()
        log_action("EDITAR_HISTORICO_COMPLETO", "historico_documentos", aluno_id, f"Histórico completo de {aluno['nome']}")
        flash("Histórico salvo. Nenhuma nota ou cadastro original foi alterado.")
        return redirect(url_for("historico_transferencia", aluno_id=aluno_id))

    documento = conn.execute("SELECT * FROM historico_documentos WHERE aluno_id = ?", (aluno_id,)).fetchone()
    rendimentos = conn.execute("SELECT * FROM historico_rendimentos_editaveis WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)).fetchall()
    registros = conn.execute("SELECT * FROM historico_registros_editaveis WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)).fetchall()
    educacao_fisica = conn.execute("SELECT * FROM historico_educacao_fisica WHERE aluno_id = ? ORDER BY ordem, id", (aluno_id,)).fetchall()
    periodo, current_rows, periodo_total = periodo_historico(conn, aluno_id)
    # Matriz editável dos anos anteriores. O ano atual continua protegido pelo diário.
    matriz_manual = {}
    disciplinas_manuais = set()
    for item in rendimentos:
        idx = serie_indice(item["serie"])
        if not idx or not item["disciplina"]:
            continue
        disciplinas_manuais.add(item["disciplina"])
        matriz_manual[(item["disciplina"].casefold(), idx)] = {"nota": item["nota_conceito"] or "", "ch": item["carga_horaria"] or ""}

    registros_por_serie = {}
    for item in registros:
        idx = serie_indice(item["ciclo_serie"])
        if idx:
            registros_por_serie[idx] = item

    conn.close()
    return render_template(
        "historico_editar.html", aluno=aluno, documento=documento, rendimentos=rendimentos,
        registros=registros, educacao_fisica=educacao_fisica, current_rows=current_rows,
        periodo=periodo, periodo_total=periodo_total,
        disciplinas_manuais=sorted(disciplinas_manuais, key=str.casefold), matriz_manual=matriz_manual,
        registros_por_serie=registros_por_serie, series_historico=[{"indice": i, "label": f"{i}º Ano"} for i in range(1, 10)]
    )


@app.route("/buscar")
@login_required
def buscar():
    conn = get_connection()
    termo = request.args.get("q", "").strip()
    resultados = []
    if termo:
        like = f"%{termo}%"
        resultados = conn.execute(
            """
            SELECT alunos.id, alunos.nome, alunos.codigo_aluno, alunos.foto_path, alunos.nome_mae, alunos.nome_pai,
                   alunos.telefone_responsavel, alunos.cpf_aluno, alunos.rg_aluno,
                   alunos.cpf_mae, alunos.rg_mae, alunos.cpf_pai, alunos.rg_pai,
                   turmas.nome AS turma_nome, turmas.serie AS turma_serie, turmas.ano_letivo,
                   (SELECT COUNT(*) FROM ocorrencias WHERE ocorrencias.aluno_id = alunos.id) AS ocorrencias_count
            FROM alunos
            LEFT JOIN matriculas ON matriculas.aluno_id = alunos.id AND matriculas.ativa = 1
            LEFT JOIN turmas ON turmas.id = matriculas.turma_id
            WHERE alunos.ativo = 1 AND (
                   alunos.nome LIKE ?
                OR alunos.codigo_aluno LIKE ?
                OR alunos.nome_mae LIKE ?
                OR alunos.nome_pai LIKE ?
                OR alunos.telefone_responsavel LIKE ?
                OR alunos.cpf_aluno LIKE ?
                OR alunos.rg_aluno LIKE ?
                OR alunos.cpf_mae LIKE ?
                OR alunos.rg_mae LIKE ?
                OR alunos.cpf_pai LIKE ?
                OR alunos.rg_pai LIKE ?
                OR turmas.nome LIKE ?
                OR turmas.serie LIKE ?
            )
            ORDER BY alunos.nome ASC
            """,
            (like, like, like, like, like, like, like, like, like, like, like, like, like),
        ).fetchall()
    conn.close()
    return render_template("buscar.html", termo=termo, resultados=resultados)


@app.route("/admin/usuarios", methods=["GET", "POST"])
@admin_required
def admin_usuarios():
    conn = get_connection()
    if request.method == "POST":
        nome = request.form.get("nome", "").strip()
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        email = request.form.get("email", "").strip()
        role = request.form.get("role", "secretaria").strip()

        if nome and username and password:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO users (nome, username, email, password_hash, role)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (nome, username, email, generate_password_hash(password), role)
                )
                conn.commit()
                log_action("CRIAR_USUARIO", "users", cursor.lastrowid, f"Usuário {username} criado")
                flash("Usuário criado com sucesso.")
                conn.close()
                return redirect(url_for("admin_usuarios"))
            except sqlite3.IntegrityError:
                flash("Esse login já existe.")
        else:
            flash("Preencha nome, login e senha.")

    usuarios = conn.execute(
        "SELECT id, nome, username, email, role, ativo, created_at FROM users ORDER BY nome ASC"
    ).fetchall()
    logs = conn.execute(
        "SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100"
    ).fetchall()
    conn.close()
    return render_template("admin_usuarios.html", usuarios=usuarios, logs=logs)


@app.route("/admin/usuarios/<int:user_id>/editar", methods=["POST"])
@admin_required
def admin_usuario_editar(user_id):
    conn = get_connection()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        flash("Usuário não encontrado.")
        return redirect(url_for("admin_usuarios"))

    nome = request.form.get("nome", "").strip()
    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip()
    role = request.form.get("role", "secretaria").strip()
    ativo = 1 if request.form.get("ativo") == "1" else 0
    nova_senha = request.form.get("password", "")

    if not nome or not username:
        flash("Nome e login são obrigatórios.")
        conn.close()
        return redirect(url_for("admin_usuarios"))

    outro = conn.execute("SELECT id FROM users WHERE username = ? AND id <> ?", (username, user_id)).fetchone()
    if outro:
        flash("Já existe outro usuário com esse login.")
        conn.close()
        return redirect(url_for("admin_usuarios"))

    if nova_senha:
        conn.execute("UPDATE users SET nome = ?, username = ?, email = ?, role = ?, ativo = ?, password_hash = ? WHERE id = ?",
                     (nome, username, email, role, ativo, generate_password_hash(nova_senha), user_id))
    else:
        conn.execute("UPDATE users SET nome = ?, username = ?, email = ?, role = ?, ativo = ? WHERE id = ?",
                     (nome, username, email, role, ativo, user_id))
    conn.commit()
    conn.close()
    log_action("EDITAR_USUARIO", "users", user_id, f"Usuário {username} atualizado")
    flash("Usuário atualizado com sucesso.")
    return redirect(url_for("admin_usuarios"))


@app.route("/admin/usuarios/<int:user_id>/excluir", methods=["POST"])
@admin_required
def admin_usuario_excluir(user_id):
    conn = get_connection()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not user:
        conn.close()
        flash("Usuário não encontrado.")
        return redirect(url_for("admin_usuarios"))
    if user["id"] == session.get("user_id"):
        conn.close()
        flash("Você não pode excluir o usuário que está logado.")
        return redirect(url_for("admin_usuarios"))
    conn.execute("UPDATE users SET ativo = 0 WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    log_action("EXCLUIR_USUARIO", "users", user_id, f"Usuário {user['username']} desativado")
    flash("Usuário desativado com sucesso.")
    return redirect(url_for("admin_usuarios"))


@app.route("/admin/configuracoes", methods=["GET", "POST"])
@admin_required
def admin_configuracoes():
    conn = get_connection()
    if request.method == "POST":
        data = {
            "school_name": request.form.get("school_name", "").strip(),
            "school_subtitle": request.form.get("school_subtitle", "").strip(),
            "report_title": request.form.get("report_title", "").strip(),
            "city": request.form.get("city", "").strip(),
            "cnpj": request.form.get("cnpj", "").strip(),
            "coordenacao_label": request.form.get("coordenacao_label", "").strip(),
            "direcao_label": request.form.get("direcao_label", "").strip(),
        }
        conn.execute(
            """
            UPDATE school_settings
            SET school_name = ?, school_subtitle = ?, report_title = ?, city = ?, cnpj = ?,
                coordenacao_label = ?, direcao_label = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = 1
            """,
            (data["school_name"], data["school_subtitle"], data["report_title"], data["city"], data["cnpj"], data["coordenacao_label"], data["direcao_label"])
        )
        if save_logo_file(request.files.get("logo_file")):
            flash("Logo enviada com sucesso.")
        conn.commit()
        conn.close()
        log_action("ATUALIZAR_CONFIGURACOES", "school_settings", 1, "Configurações da escola atualizadas")
        flash("Configurações da escola atualizadas.")
        return redirect(url_for("admin_configuracoes"))

    settings = get_school_settings(conn)
    conn.close()
    return render_template("admin_configuracoes.html", settings=settings)


@app.route("/ocorrencias", methods=["GET", "POST"])
@login_required
def ocorrencias():
    conn = get_connection()
    aluno_id = request.values.get("aluno_id", "").strip()
    termo = request.values.get("termo", "").strip()

    if request.method == "POST":
        aluno_id = request.form.get("aluno_id", "").strip()
        titulo = request.form.get("titulo", "").strip()
        descricao = request.form.get("descricao", "").strip()
        data_ocorrencia = request.form.get("data_ocorrencia", "").strip()
        if aluno_id and titulo and descricao:
            cursor = conn.execute(
                "INSERT INTO ocorrencias (aluno_id, titulo, descricao, data_ocorrencia, criado_por) VALUES (?, ?, ?, COALESCE(NULLIF(?, ''), CURRENT_TIMESTAMP), ?)",
                (aluno_id, titulo, descricao, data_ocorrencia, session.get("username"))
            )
            conn.commit()
            log_action("CRIAR_OCORRENCIA", "ocorrencias", cursor.lastrowid, f"Ocorrência do aluno {aluno_id}")
            flash("Ocorrência registrada com sucesso.")
            conn.close()
            return redirect(url_for("ocorrencias", aluno_id=aluno_id))
        else:
            flash("Preencha aluno, título e descrição.")

    alunos = conn.execute("SELECT id, nome FROM alunos WHERE ativo = 1 ORDER BY nome ASC").fetchall()
    query = """
        SELECT ocorrencias.*, alunos.nome AS aluno_nome, alunos.codigo_aluno
        FROM ocorrencias
        INNER JOIN alunos ON alunos.id = ocorrencias.aluno_id
        WHERE 1=1
    """
    params = []
    if aluno_id:
        query += " AND ocorrencias.aluno_id = ?"
        params.append(aluno_id)
    if termo:
        query += " AND (alunos.nome LIKE ? OR ocorrencias.titulo LIKE ? OR ocorrencias.descricao LIKE ?)"
        like = f"%{termo}%"
        params.extend([like, like, like])
    query += " ORDER BY ocorrencias.data_ocorrencia DESC, ocorrencias.id DESC"
    lista = conn.execute(query, params).fetchall()
    conn.close()
    return render_template("ocorrencias.html", alunos=alunos, ocorrencias=lista, aluno_id=aluno_id, termo=termo)


@app.route("/ocorrencias/<int:ocorrencia_id>/imprimir")
@login_required
def ocorrencia_imprimir(ocorrencia_id):
    conn = get_connection()
    item = conn.execute(
        """
        SELECT ocorrencias.*, alunos.nome AS aluno_nome, alunos.codigo_aluno, alunos.nome_mae, alunos.nome_pai,
               turmas.nome AS turma_nome, turmas.serie AS turma_serie, turmas.turno AS turma_turno, turmas.ano_letivo
        FROM ocorrencias
        INNER JOIN alunos ON alunos.id = ocorrencias.aluno_id
        LEFT JOIN matriculas ON matriculas.aluno_id = alunos.id AND matriculas.ativa = 1
        LEFT JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE ocorrencias.id = ?
        """,
        (ocorrencia_id,)
    ).fetchone()
    conn.close()
    if not item:
        abort(404)
    return render_template("ocorrencia_imprimir.html", item=item)


@app.route("/boletins/turma/<int:turma_id>")
@login_required
def boletins_turma(turma_id):
    conn = get_connection()
    turma = conn.execute("SELECT * FROM turmas WHERE id = ? AND ativa = 1", (turma_id,)).fetchone()
    if not turma:
        conn.close()
        flash("Turma não encontrada.")
        return redirect(url_for("turmas"))

    alunos = conn.execute(
        """
        SELECT alunos.*, turmas.nome AS turma_nome, turmas.serie AS turma_serie, turmas.turno AS turma_turno, turmas.ano_letivo
        FROM matriculas
        INNER JOIN alunos ON alunos.id = matriculas.aluno_id
        INNER JOIN turmas ON turmas.id = matriculas.turma_id
        WHERE matriculas.turma_id = ? AND matriculas.ativa = 1 AND alunos.ativo = 1
        ORDER BY alunos.nome ASC
        """,
        (turma_id,)
    ).fetchall()

    boletins = []
    for aluno in alunos:
        linhas = conn.execute(
            """
            SELECT boletim_itens.*, disciplinas.nome AS disciplina_nome
            FROM boletim_itens
            INNER JOIN disciplinas ON disciplinas.id = boletim_itens.disciplina_id
            WHERE boletim_itens.aluno_id = ? AND boletim_itens.turma_id = ?
            ORDER BY disciplinas.nome ASC
            """,
            (aluno["id"], turma_id),
        ).fetchall()
        boletins.append({"aluno": aluno, "linhas": linhas})

    conn.close()
    return render_template("boletins_turma.html", turma=turma, boletins=boletins)


@app.route("/alunos/<int:aluno_id>/historico-manual", methods=["GET", "POST"])
@login_required
def historico_manual(aluno_id):
    conn = get_connection()
    aluno = conn.execute("SELECT * FROM alunos WHERE id = ? AND ativo = 1", (aluno_id,)).fetchone()
    if not aluno:
        conn.close()
        flash("Aluno não encontrado.")
        return redirect(url_for("buscar"))
    if request.method == "POST":
        data = {k: request.form.get(k, "").strip() for k in [
            "ano_letivo", "escola", "municipio", "uf", "serie", "turma", "turno",
            "disciplina", "nota_final", "carga_horaria", "faltas", "resultado", "observacoes"
        ]}
        if data["disciplina"]:
            cur = conn.execute("""
                INSERT INTO historico_externo
                (aluno_id, ano_letivo, escola, municipio, uf, serie, turma, turno, disciplina, nota_final, carga_horaria, faltas, resultado, observacoes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (aluno_id, data["ano_letivo"], data["escola"], data["municipio"], data["uf"], data["serie"], data["turma"], data["turno"], data["disciplina"], data["nota_final"], data["carga_horaria"], data["faltas"], data["resultado"], data["observacoes"]))
            conn.commit()
            log_action("CRIAR_HISTORICO_MANUAL", "historico_externo", cur.lastrowid, f"Histórico manual do aluno {aluno_id}")
            flash("Linha de histórico manual salva.")
            return redirect(url_for("historico_manual", aluno_id=aluno_id))
        flash("Informe ao menos a disciplina/componente curricular.")
    linhas = conn.execute("SELECT * FROM historico_externo WHERE aluno_id = ? ORDER BY ano_letivo ASC, id ASC", (aluno_id,)).fetchall()
    conn.close()
    return render_template("historico_manual.html", aluno=aluno, linhas=linhas)


@app.route("/historico-manual/<int:item_id>/excluir", methods=["POST"])
@login_required
def historico_manual_excluir(item_id):
    conn = get_connection()
    item = conn.execute("SELECT * FROM historico_externo WHERE id = ?", (item_id,)).fetchone()
    if item:
        conn.execute("DELETE FROM historico_externo WHERE id = ?", (item_id,))
        conn.commit()
        log_action("EXCLUIR_HISTORICO_MANUAL", "historico_externo", item_id, f"Aluno {item['aluno_id']}")
        aluno_id = item["aluno_id"]
    else:
        aluno_id = 0
    conn.close()
    flash("Linha removida do histórico manual.")
    return redirect(url_for("historico_manual", aluno_id=aluno_id)) if aluno_id else redirect(url_for("buscar"))


@app.route("/backup/exportar")
@admin_required
def backup_exportar():
    if not os.path.exists(DB_NAME):
        flash("Banco de dados não encontrado para exportação.")
        return redirect(url_for("index"))
    log_action("EXPORTAR_BACKUP", "backup", None, "Backup manual exportado")
    return send_file(
        DB_NAME,
        as_attachment=True,
        download_name=f"ceipc-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.db"
    )


@app.route("/ajuda-migracao")
@login_required
def ajuda_migracao():
    return render_template("ajuda_migracao.html")


if __name__ == "__main__":
    init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
