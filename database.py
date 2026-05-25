import sqlite3
import os
from datetime import datetime, timedelta

DB_NAME = 'irrigation.db'

def get_db_connection():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Inicializa as tabelas no banco de dados se não existirem, incluindo novas colunas e tabelas de vazão/consumo."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Enable foreign keys support in SQLite
    cursor.execute('PRAGMA foreign_keys = ON')

    # Tabela de dispositivos (sensores)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS devices (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # Tabela de histórico de leituras de umidade
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            device_id TEXT NOT NULL,
            moisture REAL NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (device_id) REFERENCES devices (id) ON DELETE CASCADE
        )
    ''')

    # Tabela de válvulas (atuadores) - adiciona coluna consumed se ainda não existir
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS valves (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            state INTEGER DEFAULT 0,
            last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            consumed REAL DEFAULT 0
        )
    ''')

    # Tabela de vínculos entre válvulas e sensores (Muitos para Muitos)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS valve_sensors (
            valve_id TEXT,
            sensor_id TEXT,
            PRIMARY KEY (valve_id, sensor_id),
            FOREIGN KEY (valve_id) REFERENCES valves (id) ON DELETE CASCADE,
            FOREIGN KEY (sensor_id) REFERENCES devices (id) ON DELETE CASCADE
        )
    ''')

    # Tabela de agendamento de acionamento das válvulas
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS valve_schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            valve_id TEXT,
            start_time TIMESTAMP NOT NULL,
            duration INTEGER NOT NULL,
            executed INTEGER DEFAULT 0,
            FOREIGN KEY (valve_id) REFERENCES valves (id) ON DELETE CASCADE
        )
    ''')

    # Nova tabela para armazenar a vazão (litros por minuto) de cada válvula
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS valve_flow (
            valve_id TEXT PRIMARY KEY,
            flow_rate REAL NOT NULL DEFAULT 1.0,
            FOREIGN KEY (valve_id) REFERENCES valves (id) ON DELETE CASCADE
        )
    ''')

    conn.commit()
    conn.close()

def save_reading(device_id, moisture):
    """Salva uma nova leitura e garante que o dispositivo esteja registrado."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Garante que o dispositivo existe na tabela 'devices'
    cursor.execute('''
        INSERT INTO devices (id, name, last_seen)
        VALUES (?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET last_seen = CURRENT_TIMESTAMP
    ''', (device_id, device_id))

    # Insere a leitura na tabela 'readings'
    cursor.execute('''
        INSERT INTO readings (device_id, moisture, timestamp)
        VALUES (?, ?, CURRENT_TIMESTAMP)
    ''', (device_id, moisture))

    conn.commit()
    conn.close()

def get_latest_readings():
    """Retorna a última leitura de umidade de cada sensor cadastrado."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # Query para buscar a última leitura de cada sensor
    query = '''
        SELECT d.id, d.name, d.last_seen, r.moisture, r.timestamp
        FROM devices d
        LEFT JOIN (
            SELECT device_id, moisture, timestamp
            FROM readings
            WHERE id IN (SELECT MAX(id) FROM readings GROUP BY device_id)
        ) r ON d.id = r.device_id
        ORDER BY d.id ASC
    '''
    cursor.execute(query)
    rows = cursor.fetchall()
    conn.close()

    # Converte rows para uma lista de dicionários
    result = []
    for row in rows:
        result.append({
            'id': row['id'],
            'name': row['name'],
            'last_seen': row['last_seen'],
            'moisture': row['moisture'] if row['moisture'] is not None else 0.0,
            'timestamp': row['timestamp']
        })
    return result

def get_history(device_id=None, hours=24):
    """
    Retorna o histórico de leituras. 
    Se device_id for fornecido, filtra por ele.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    time_limit = (datetime.utcnow() - timedelta(hours=hours)).strftime('%Y-%m-%d %H:%M:%S')

    if device_id:
        query = '''
            SELECT device_id, moisture, timestamp
            FROM readings
            WHERE device_id = ? AND timestamp >= ?
            ORDER BY timestamp ASC
        '''
        cursor.execute(query, (device_id, time_limit))
    else:
        query = '''
            SELECT device_id, moisture, timestamp
            FROM readings
            WHERE timestamp >= ?
            ORDER BY timestamp ASC
        '''
        cursor.execute(query, (time_limit,))
    
    rows = cursor.fetchall()
    conn.close()
    
    result = []
    for row in rows:
        result.append({
            'device_id': row['device_id'],
            'moisture': row['moisture'],
            'timestamp': row['timestamp']
        })
    return result

# --- FUNÇÕES DE AUXÍLIO PARA VÁLVULAS ---

def save_valve_status(valve_id, state):
    """Atualiza o estado e a data/hora em que a válvula foi vista pela última vez (usada pelo ESP32)."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        INSERT INTO valves (id, name, state, last_seen)
        VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(id) DO UPDATE SET state = ?, last_seen = CURRENT_TIMESTAMP
    ''', (valve_id, valve_id, state, state))
    
    conn.commit()
    conn.close()

def toggle_valve(valve_id, state):
    """Altera manualmente o estado da válvula a partir do painel web."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        UPDATE valves 
        SET state = ?, last_seen = CURRENT_TIMESTAMP 
        WHERE id = ?
    ''', (state, valve_id))
    
    conn.commit()
    conn.close()

def link_sensors_to_valve(valve_id, sensor_ids):
    """Vincula uma lista de sensores de umidade a uma válvula específica."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Remove vínculos anteriores
    cursor.execute('DELETE FROM valve_sensors WHERE valve_id = ?', (valve_id,))
    
    # Cria novos vínculos
    for s_id in sensor_ids:
        cursor.execute('INSERT OR IGNORE INTO valve_sensors (valve_id, sensor_id) VALUES (?, ?)', (valve_id, s_id))
        
    conn.commit()
    conn.close()

def add_valve_schedule(valve_id, start_time, duration):
    """Cria uma programação de irrigação para a válvula."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Limpa agendamentos anteriores não executados da mesma válvula para evitar conflito
    cursor.execute('DELETE FROM valve_schedules WHERE valve_id = ? AND executed = 0', (valve_id,))
    
    cursor.execute('''
        INSERT INTO valve_schedules (valve_id, start_time, duration, executed)
        VALUES (?, ?, ?, 0)
    ''', (valve_id, start_time, duration))
    
    conn.commit()
    conn.close()

def get_active_schedule(valve_id):
    """Busca o próximo agendamento pendente da válvula."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        SELECT id, start_time, duration 
        FROM valve_schedules 
        WHERE valve_id = ? AND executed = 0
        ORDER BY start_time ASC LIMIT 1
    ''', (valve_id,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return {
            "id": row["id"],
            "start_time": row["start_time"],
            "duration": row["duration"]
        }
    return None

def mark_schedule_executed(schedule_id):
    """Marca o agendamento como executado (concluído)."""
    # Calcula consumo de água baseado na vazão da válvula
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT valve_id, duration FROM valve_schedules WHERE id = ?', (schedule_id,))
    row = cursor.fetchone()
    if row:
        valve_id = row['valve_id']
        duration = row['duration']
        flow_rate = get_flow_rate(valve_id)
        liters = (duration / 60) * flow_rate
        add_consumption(valve_id, liters)
    
    cursor.execute('UPDATE valve_schedules SET executed = 1 WHERE id = ?', (schedule_id,))
    conn.commit()
    conn.close()

def get_valves_latest():
    """Retorna os dados mais recentes de todas as válvulas, incluindo vínculos e agendamentos ativos."""
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('SELECT id, name, state, last_seen, consumed FROM valves ORDER BY id ASC')
    rows = cursor.fetchall()
    
    result = []
    for row in rows:
        valve_id = row['id']
        
        # Busca sensores vinculados a esta válvula
        cursor.execute('SELECT sensor_id FROM valve_sensors WHERE valve_id = ?', (valve_id,))
        sensors = [r['sensor_id'] for r in cursor.fetchall()]
        
        # Busca o próximo agendamento
        cursor.execute('''
            SELECT id, start_time, duration 
            FROM valve_schedules 
            WHERE valve_id = ? AND executed = 0 
            ORDER BY start_time ASC LIMIT 1
        ''', (valve_id,))
        sched_row = cursor.fetchone()
        schedule = {
            "id": sched_row["id"],
            "start_time": sched_row["start_time"],
            "duration": sched_row["duration"]
        } if sched_row else None
        
        result.append({
            'id': valve_id,
            'name': row['name'],
            'state': row['state'],
            'last_seen': row['last_seen'],
            'sensors': sensors,
            'schedule': schedule,
            'consumed': row['consumed']
        })
        
    conn.close()
    return result

# --- NOVAS FUNÇÕES DE VAZÃO E CONSUMO ---

def get_flow_rate(valve_id):
    """Retorna a vazão (L/min) configurada para a válvula. Valor padrão 1.0 caso não exista."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT flow_rate FROM valve_flow WHERE valve_id = ?', (valve_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return row['flow_rate']
    return 1.0

def set_flow_rate(valve_id, flow_rate):
    """Define a vazão (L/min) para a válvula, inserindo ou atualizando a tabela valve_flow."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('INSERT INTO valve_flow (valve_id, flow_rate) VALUES (?, ?) ON CONFLICT(valve_id) DO UPDATE SET flow_rate = excluded.flow_rate', (valve_id, flow_rate))
    conn.commit()
    conn.close()

def add_consumption(valve_id, liters):
    """Acrescenta o volume consumido (em litros) ao campo consumed da válvula."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('UPDATE valves SET consumed = COALESCE(consumed,0) + ? WHERE id = ?', (liters, valve_id))
    conn.commit()
    conn.close()

def get_total_consumed():
    """Retorna a soma de litros consumidos por todas as válvulas."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT COALESCE(SUM(consumed),0) as total FROM valves')
    total = cursor.fetchone()['total']
    conn.close()
    return total

def get_all_flow_rates():
    """Retorna lista de dicionários {valve_id, flow_rate} para todas as válvulas."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT valve_id, flow_rate FROM valve_flow')
    rows = cursor.fetchall()
    conn.close()
    return [{'valve_id': r['valve_id'], 'flow_rate': r['flow_rate']} for r in rows]
