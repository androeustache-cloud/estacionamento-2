import sqlite3
from datetime import datetime
import math
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)
DB_NAME = "estacionamento.db"

def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # Tabela de Configuração de Vagas e Preços
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS config (
            id INTEGER PRIMARY KEY,
            total_normais INTEGER,
            total_preferenciais INTEGER,
            total_motos INTEGER,
            preco_hora REAL,
            preco_diaria REAL,
            preco_mensal REAL,
            preco_anual REAL
        )
    ''')

    cursor.execute('SELECT COUNT(*) FROM config')
    if cursor.fetchone()[0] == 0:
        cursor.execute('''
            INSERT INTO config (id, total_normais, total_preferenciais, total_motos, preco_hora, preco_diaria, preco_mensal, preco_anual)
            VALUES (1, 30, 10, 15, 10.00, 45.00, 350.00, 3600.00)
        ''')

    # TABELA UNIFICADA COM DATA E HORA DO CADASTRO
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS cadastros (
            placa TEXT PRIMARY KEY,
            marca_modelo TEXT NOT NULL,
            cor TEXT,
            tipo TEXT NOT NULL,
            tamanho TEXT,
            ano INTEGER,
            cliente_nome TEXT,
            cliente_cpf TEXT,
            cliente_telefone TEXT,
            plano TEXT DEFAULT 'Avulso',
            data_cadastro DATETIME NOT NULL
        )
    ''')

    # Tabela de Movimentações (Entradas e Saídas)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS movimentacoes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            placa TEXT NOT NULL,
            tipo_vaga TEXT NOT NULL,
            modalidade TEXT NOT NULL,
            entrada DATETIME NOT NULL,
            saida DATETIME,
            valor_pago REAL DEFAULT 0.0,
            status TEXT DEFAULT 'ESTACIONADO'
        )
    ''')

    conn.commit()
    conn.close()

# --- ROTAS ---

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/dashboard', methods=['GET'])
def dashboard():
    conn = get_db()
    config = dict(conn.execute('SELECT * FROM config WHERE id = 1').fetchone())
    
    ocupadas = conn.execute('''
        SELECT tipo_vaga, COUNT(*) as qtd 
        FROM movimentacoes 
        WHERE status = 'ESTACIONADO' 
        GROUP BY tipo_vaga
    ''').fetchall()
    
    ocupadas_dict = {row['tipo_vaga']: row['qtd'] for row in ocupadas}
    
    vagas = {
        'Normal': {'total': config['total_normais'], 'ocupadas': ocupadas_dict.get('Normal', 0)},
        'Preferencial': {'total': config['total_preferenciais'], 'ocupadas': ocupadas_dict.get('Preferencial', 0)},
        'Moto': {'total': config['total_motos'], 'ocupadas': ocupadas_dict.get('Moto', 0)}
    }

    patio = [dict(row) for row in conn.execute('''
        SELECT m.*, c.marca_modelo, c.cor, c.cliente_nome
        FROM movimentacoes m
        LEFT JOIN cadastros c ON m.placa = c.placa
        WHERE m.status = 'ESTACIONADO'
        ORDER BY m.entrada DESC
    ''').fetchall()]

    conn.close()
    return jsonify({'config': config, 'vagas': vagas, 'patio': patio})

@app.route('/api/config', methods=['POST'])
def update_config():
    data = request.json
    conn = get_db()
    conn.execute('''
        UPDATE config SET 
            total_normais = ?, total_preferenciais = ?, total_motos = ?,
            preco_hora = ?, preco_diaria = ?, preco_mensal = ?, preco_anual = ?
        WHERE id = 1
    ''', (data['total_normais'], data['total_preferenciais'], data['total_motos'],
          data['preco_hora'], data['preco_diaria'], data['preco_mensal'], data['preco_anual']))
    conn.commit()
    conn.close()
    return jsonify({'message': 'Configurações atualizadas!'})

# ROTA UNIFICADA SALVANDO DATA E HORA DO CADASTRO
@app.route('/api/cadastros', methods=['GET', 'POST'])
def cadastros():
    conn = get_db()
    if request.method == 'POST':
        data = request.json
        placa = data['placa'].upper().strip()
        agora = datetime.now().strftime('%d/%m/%Y %H:%M:%S')
        
        conn.execute('''
            INSERT OR REPLACE INTO cadastros 
            (placa, marca_modelo, cor, tipo, tamanho, ano, cliente_nome, cliente_cpf, cliente_telefone, plano, data_cadastro)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            placa, data['marca_modelo'], data['cor'], data['tipo'], 
            data['tamanho'], data['ano'], data['cliente_nome'], 
            data['cliente_cpf'], data['cliente_telefone'], data['plano'], agora
        ))
        conn.commit()
        conn.close()
        return jsonify({'message': 'Cadastro salvo com sucesso!'})
    else:
        lista = [dict(row) for row in conn.execute('SELECT * FROM cadastros ORDER BY data_cadastro DESC').fetchall()]
        conn.close()
        return jsonify(lista)

@app.route('/api/entrada', methods=['POST'])
def registrar_entrada():
    data = request.json
    placa = data['placa'].upper().strip()
    tipo_vaga = data['tipo_vaga']
    modalidade = data['modalidade']
    
    conn = get_db()
    ativo = conn.execute("SELECT id FROM movimentacoes WHERE placa = ? AND status = 'ESTACIONADO'", (placa,)).fetchone()
    if ativo:
        conn.close()
        return jsonify({'error': 'Este veículo já está no pátio!'}), 400

    agora = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    agora_cad = datetime.now().strftime('%d/%m/%Y %H:%M:%S')

    # Se a placa não existir na tabela unificada, cria um registro avulso com data/hora atual
    reg = conn.execute("SELECT placa FROM cadastros WHERE placa = ?", (placa,)).fetchone()
    if not reg:
        conn.execute('''
            INSERT INTO cadastros (placa, marca_modelo, tipo, cliente_nome, plano, data_cadastro) 
            VALUES (?, 'Não especificado', ?, 'Cliente Avulso', ?, ?)
        ''', (placa, 'Moto' if tipo_vaga == 'Moto' else 'Carro', modalidade, agora_cad))

    conn.execute('''
        INSERT INTO movimentacoes (placa, tipo_vaga, modalidade, entrada, status)
        VALUES (?, ?, ?, ?, 'ESTACIONADO')
    ''', (placa, tipo_vaga, modalidade, agora))
    conn.commit()
    conn.close()
    return jsonify({'message': f'Entrada registrada para {placa}!'})

@app.route('/api/saida/<int:mov_id>', methods=['POST'])
def registrar_saida(mov_id):
    conn = get_db()
    mov = conn.execute("SELECT * FROM movimentacoes WHERE id = ?", (mov_id,)).fetchone()
    config = conn.execute("SELECT * FROM config WHERE id = 1").fetchone()
    
    entrada = datetime.strptime(mov['entrada'], '%Y-%m-%d %H:%M:%S')
    saida = datetime.now()
    
    diferenca_segundos = (saida - entrada).total_seconds()
    horas = max(1, math.ceil(diferenca_segundos / 3600))
    
    mod = mov['modalidade']
    if mod == 'Hora':
        valor = horas * config['preco_hora']
    elif mod == 'Diária':
        dias = max(1, math.ceil(horas / 24))
        valor = dias * config['preco_diaria']
    elif mod == 'Mensal':
        valor = config['preco_mensal']
    elif mod == 'Anual':
        valor = config['preco_anual']
    else:
        valor = 0.0

    saida_str = saida.strftime('%Y-%m-%d %H:%M:%S')
    conn.execute('''
        UPDATE movimentacoes 
        SET saida = ?, valor_pago = ?, status = 'FINALIZADO' 
        WHERE id = ?
    ''', (saida_str, valor, mov_id))
    
    conn.commit()
    conn.close()
    return jsonify({'message': 'Saída registrada!', 'valor': valor, 'horas': horas})

@app.route('/api/relatorios', methods=['GET'])
def relatorios():
    conn = get_db()
    historico = [dict(row) for row in conn.execute('''
        SELECT m.*, c.marca_modelo, c.cliente_nome 
        FROM movimentacoes m
        LEFT JOIN cadastros c ON m.placa = c.placa
        WHERE m.status = 'FINALIZADO'
        ORDER BY m.saida DESC LIMIT 50
    ''').fetchall()]
    
    faturamento = conn.execute("SELECT SUM(valor_pago) as total FROM movimentacoes WHERE status = 'FINALIZADO'").fetchone()['total'] or 0.0
    total_atendimentos = conn.execute("SELECT COUNT(*) as qtd FROM movimentacoes WHERE status = 'FINALIZADO'").fetchone()['qtd']
    
    conn.close()
    return jsonify({
        'historico': historico,
        'faturamento_total': faturamento,
        'total_atendimentos': total_atendimentos
    })

if __name__ == '__main__':
    init_db()
    app.run(debug=True)