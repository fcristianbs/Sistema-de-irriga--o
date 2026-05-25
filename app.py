from flask import Flask, request, jsonify, render_template
import database

app = Flask(__name__)

# Inicializa o banco de dados ao carregar o app
database.init_db()

@app.route('/')
def index():
    """Rota principal que serve a interface do dashboard."""
    return render_template('index.html')

@app.route('/api/readings', methods=['POST'])
def save_reading():
    """
    Endpoint para o ESP32 enviar dados.
    Esperado: JSON {"device_id": "sensor_01", "moisture": 45.2}
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"sucesso": False, "mensagem": "JSON inválido ou ausente."}), 400
        
    device_id = data.get('device_id')
    moisture = data.get('moisture')
    
    if device_id is None or moisture is None:
        return jsonify({"sucesso": False, "mensagem": "Campos 'device_id' e 'moisture' são obrigatórios."}), 400
        
    try:
        # Garante que umidade esteja entre 0 e 100
        moisture = max(0.0, min(100.0, float(moisture)))
        database.save_reading(device_id, moisture)
        return jsonify({"sucesso": True, "mensagem": "Leitura registrada com sucesso."}), 201
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao salvar leitura: {str(e)}"}), 500

@app.route('/api/sensors/latest', methods=['GET'])
def get_latest():
    """Retorna o estado mais recente de todos os sensores e calcula a média geral."""
    try:
        sensors = database.get_latest_readings()
        
        # Filtra apenas sensores que já tiveram alguma leitura para calcular a média
        active_moistures = [s['moisture'] for s in sensors if s['moisture'] is not None]
        average = round(sum(active_moistures) / len(active_moistures), 1) if active_moistures else 0.0
        
        return jsonify({
            "sucesso": True,
            "sensors": sensors,
            "average": average
        }), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao buscar sensores: {str(e)}"}), 500

@app.route('/api/readings', methods=['GET'])
def get_readings_history():
    """
    Retorna o histórico de leituras.
    Aceita parâmetros de busca na URL:
    - device_id: Filtra por um sensor específico (opcional)
    - hours: Filtra pelas últimas X horas (padrão: 24)
    """
    device_id = request.args.get('device_id')
    hours = request.args.get('hours', default=24, type=int)
    
    try:
        history = database.get_history(device_id, hours)
        return jsonify({
            "sucesso": True,
            "readings": history
        }), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao buscar histórico: {str(e)}"}), 500

@app.route('/api/sensors/rename', methods=['POST'])
def rename_sensor():
    """Endpoint opcional para o usuário dar um nome amigável para um sensor."""
    data = request.get_json(silent=True)
    if not data or 'device_id' not in data or 'name' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'device_id' e 'name' são obrigatórios."}), 400
        
    device_id = data['device_id']
    name = data['name']
    
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute('UPDATE devices SET name = ? WHERE id = ?', (name, device_id))
        conn.commit()
        
        if cursor.rowcount == 0:
            conn.close()
            return jsonify({"sucesso": False, "mensagem": "Dispositivo não encontrado."}), 404
            
        conn.close()
        return jsonify({"sucesso": True, "mensagem": "Dispositivo renomeado com sucesso."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao renomear dispositivo: {str(e)}"}), 500

@app.route('/api/simulate', methods=['POST'])
def simulate_data():
    """Gera dados de histórico simulados (sensores, leituras, válvulas e vínculos) para testes."""
    import random
    from datetime import datetime, timedelta
    
    devices = [
        {"id": "sensor_jardim", "name": "Jardim Lateral"},
        {"id": "sensor_horta", "name": "Horta Orgânica"},
        {"id": "sensor_vaso", "name": "Vaso de Samambaia"}
    ]
    
    valves = [
        {"id": "valvula_horta", "name": "Válvula Setor Horta", "state": 0},
        {"id": "valvula_jardim", "name": "Válvula Setor Jardim", "state": 1}
    ]
    
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()
        
        # Garante que os dispositivos estão cadastrados
        for d in devices:
            cursor.execute('''
                INSERT INTO devices (id, name, last_seen)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET last_seen = CURRENT_TIMESTAMP
            ''', (d['id'], d['name']))
        
        # Garante que as válvulas estão cadastradas
        for v in valves:
            cursor.execute('''
                INSERT INTO valves (id, name, state, last_seen)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET name = ?, last_seen = CURRENT_TIMESTAMP
            ''', (v['id'], v['name'], v['state'], v['name']))
            
        # Vínculos: valvula_horta -> sensor_horta, sensor_vaso
        # Vínculos: valvula_jardim -> sensor_jardim
        cursor.execute("DELETE FROM valve_sensors")
        cursor.execute("INSERT INTO valve_sensors (valve_id, sensor_id) VALUES (?, ?)", ("valvula_horta", "sensor_horta"))
        cursor.execute("INSERT INTO valve_sensors (valve_id, sensor_id) VALUES (?, ?)", ("valvula_horta", "sensor_vaso"))
        cursor.execute("INSERT INTO valve_sensors (valve_id, sensor_id) VALUES (?, ?)", ("valvula_jardim", "sensor_jardim"))
        
        # Limpa agendamentos anteriores
        cursor.execute("DELETE FROM valve_schedules")
        
        # Cria um agendamento futuro para a valvula_horta (daqui a 5 minutos)
        sched_time = (datetime.utcnow() + timedelta(minutes=5)).strftime('%Y-%m-%d %H:%M:%S')
        cursor.execute('''
            INSERT INTO valve_schedules (valve_id, start_time, duration, executed)
            VALUES (?, ?, ?, 0)
        ''', ("valvula_horta", sched_time, 120)) # Liga por 2 minutos
        
        # Limpa dados antigos da simulação de leituras de sensores
        cursor.execute("DELETE FROM readings WHERE device_id IN ('sensor_jardim', 'sensor_horta', 'sensor_vaso')")
        
        # Gera dados de histórico das últimas 24 horas (uma leitura a cada 30 minutos)
        now = datetime.utcnow()
        for i in range(48):
            time_point = now - timedelta(minutes=30 * i)
            time_str = time_point.strftime('%Y-%m-%d %H:%M:%S')
            
            # Simula comportamentos diferentes para cada sensor:
            moisture_jardim = 50.0 + 15.0 * (i % 6) / 5.0 + random.uniform(-2, 2)
            moisture_horta = 72.0 + 8.0 * (i % 4) / 3.0 + random.uniform(-1, 1)
            moisture_vaso = max(12.0, 68.0 - (i * 1.1) + random.uniform(-2, 2))
            
            moisture_jardim = max(0.0, min(100.0, moisture_jardim))
            moisture_horta = max(0.0, min(100.0, moisture_horta))
            moisture_vaso = max(0.0, min(100.0, moisture_vaso))
            
            cursor.execute('''
                INSERT INTO readings (device_id, moisture, timestamp)
                VALUES (?, ?, ?)
            ''', ('sensor_jardim', moisture_jardim, time_str))
            
            cursor.execute('''
                INSERT INTO readings (device_id, moisture, timestamp)
                VALUES (?, ?, ?)
            ''', ('sensor_horta', moisture_horta, time_str))
            
            cursor.execute('''
                INSERT INTO readings (device_id, moisture, timestamp)
                VALUES (?, ?, ?)
            ''', ('sensor_vaso', moisture_vaso, time_str))
            
        conn.commit()
        conn.close()
        return jsonify({"sucesso": True, "mensagem": "Simulação de sensores e válvulas carregada."}), 201
    except Exception as e:
        if conn:
            conn.close()
        return jsonify({"sucesso": False, "mensagem": f"Erro ao simular dados: {str(e)}"}), 500


# --- ROTAS DA API DE VÁLVULAS ---

@app.route('/api/valves/status', methods=['POST'])
def save_valve_status():
    """
    Chamado pelo ESP32 da válvula para reportar estado atual.
    Esperado: {"valve_id": "valvula_01", "state": 0} (0=fechado, 1=aberto)
    """
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'state' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id' e 'state' são obrigatórios."}), 400
        
    valve_id = data['valve_id']
    state = int(data['state'])
    
    try:
        database.save_valve_status(valve_id, state)
        return jsonify({"sucesso": True, "mensagem": "Status da válvula atualizado."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao atualizar status: {str(e)}"}), 500

@app.route('/api/valves/poll', methods=['GET'])
def poll_valve():
    """
    Chamado pelo ESP32 da válvula para saber se deve abrir/fechar manual ou por agendamento.
    Query: /api/valves/poll?valve_id=valvula_01
    Retorna: {"state": 0/1, "schedule_trigger": {"id": 1, "duration": 120} ou null}
    """
    valve_id = request.args.get('valve_id')
    if not valve_id:
        return jsonify({"sucesso": False, "mensagem": "Parâmetro 'valve_id' é obrigatório."}), 400
        
    try:
        # Busca estado manual atual
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT state FROM valves WHERE id = ?', (valve_id,))
        row = cursor.fetchone()
        
        # Se a válvula não estiver cadastrada, cadastra com valor default fechado
        if not row:
            cursor.execute('INSERT INTO valves (id, name, state, last_seen) VALUES (?, ?, 0, CURRENT_TIMESTAMP)', (valve_id, valve_id))
            conn.commit()
            manual_state = 0
        else:
            manual_state = row['state']
            
        # Busca próximo agendamento pendente
        cursor.execute('''
            SELECT id, start_time, duration 
            FROM valve_schedules 
            WHERE valve_id = ? AND executed = 0 
            ORDER BY start_time ASC LIMIT 1
        ''', (valve_id,))
        sched_row = cursor.fetchone()
        
        schedule_trigger = None
        if sched_row:
            from datetime import datetime
            start_time_str = sched_row['start_time']
            duration = sched_row['duration']
            
            # Compara com a data/hora UTC atual
            start_time = datetime.strptime(start_time_str, '%Y-%m-%d %H:%M:%S')
            if datetime.utcnow() >= start_time:
                # Dispara a irrigação!
                schedule_trigger = {
                    "id": sched_row['id'],
                    "duration": duration
                }
                # Marca o agendamento como executado
                cursor.execute('UPDATE valve_schedules SET executed = 1 WHERE id = ?', (sched_row['id'],))
                # Força o estado manual da válvula para ABERTO (1)
                cursor.execute('UPDATE valves SET state = 1, last_seen = CURRENT_TIMESTAMP WHERE id = ?', (valve_id,))
                conn.commit()
                manual_state = 1
                
        conn.close()
        
        # Atualiza a data de última conexão
        database.save_valve_status(valve_id, manual_state)
        
        return jsonify({
            "sucesso": True,
            "state": manual_state,
            "schedule_trigger": schedule_trigger
        }), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro na consulta da válvula: {str(e)}"}), 500

@app.route('/api/valves/latest', methods=['GET'])
def get_valves():
    """Retorna dados de todas as válvulas cadastrados para exibição no Dashboard."""
    try:
        valves = database.get_valves_latest()
        return jsonify({
            "sucesso": True,
            "valves": valves
        }), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao buscar válvulas: {str(e)}"}), 500

@app.route('/api/valves/toggle', methods=['POST'])
def toggle_valve():
    """Controla manualmente o estado da válvula (acionado no dashboard)."""
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'state' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id' e 'state' são obrigatórios."}), 400
        
    valve_id = data['valve_id']
    state = int(data['state'])
    
    try:
        database.toggle_valve(valve_id, state)
        return jsonify({"sucesso": True, "mensagem": "Estado da válvula alterado."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao chavear válvula: {str(e)}"}), 500

# New routes for water consumption and flow rates
@app.route('/api/water/consumed', methods=['GET'])
def get_consumed_water():
    try:
        total = database.get_total_consumed()
        return jsonify({"sucesso": True, "total_liters": round(total, 2)}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao obter consumo: {str(e)}"}), 500

@app.route('/api/valves/flow', methods=['GET'])
def get_flow_rates():
    try:
        flows = database.get_all_flow_rates()
        return jsonify({"sucesso": True, "flows": flows}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao obter vazões: {str(e)}"}), 500

@app.route('/api/valves/flow', methods=['POST'])
def set_flow_rate_route():
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'flow_rate' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id' e 'flow_rate' são obrigatórios."}), 400
    valve_id = data['valve_id']
    try:
        flow = float(data['flow_rate'])
        database.set_flow_rate(valve_id, flow)
        return jsonify({"sucesso": True, "mensagem": "Vazão atualizada."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao definir vazão: {str(e)}"}), 500

# Existing route for linking sensors
@app.route('/api/valves/link', methods=['POST'])
def link_sensors():
    """Associa sensores de umidade a uma válvula específica."""
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'sensors' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id' e 'sensors' são obrigatórios."}), 400
        
    valve_id = data['valve_id']
    sensor_ids = data['sensors']
    
    try:
        database.link_sensors_to_valve(valve_id, sensor_ids)
        return jsonify({"sucesso": True, "mensagem": "Sensores vinculados com sucesso."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao vincular sensores: {str(e)}"}), 500
    
    try:
        database.link_sensors_to_valve(valve_id, sensor_ids)
        return jsonify({"sucesso": True, "mensagem": "Sensores vinculados com sucesso."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao vincular sensores: {str(e)}"}), 500

@app.route('/api/valves/schedule', methods=['POST'])
def schedule_valve():
    """
    Agenda um acionamento automático de rega para a válvula.
    Payload: {"valve_id": "valvula_01", "start_time": "2026-05-25 18:30:00", "duration": 120} (duração em segundos)
    """
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'start_time' not in data or 'duration' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id', 'start_time' e 'duration' são obrigatórios."}), 400
        
    valve_id = data['valve_id']
    start_time_str = data['start_time']
    duration = int(data['duration'])
    
    try:
        # Validação simples do formato de data
        from datetime import datetime
        # Suporta formatos comuns (ex: '2026-05-25T18:30' do datetime-local do HTML ou 'YYYY-MM-DD HH:MM:SS')
        start_time_str = start_time_str.replace('T', ' ')
        if len(start_time_str) == 16: # Formato YYYY-MM-DD HH:MM
            start_time_str += ":00"
            
        # Converte para datetime para validar
        datetime.strptime(start_time_str, '%Y-%m-%d %H:%M:%S')
        
        database.add_valve_schedule(valve_id, start_time_str, duration)
        return jsonify({"sucesso": True, "mensagem": "Rega agendada com sucesso."}), 201
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao agendar rega: {str(e)}"}), 500

@app.route('/api/valves/schedule/cancel', methods=['POST'])
def cancel_schedule():
    """Cancela o agendamento pendente da válvula."""
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetro 'valve_id' é obrigatório."}), 400
    valve_id = data['valve_id']
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM valve_schedules WHERE valve_id = ? AND executed = 0', (valve_id,))
        conn.commit()
        conn.close()
        return jsonify({"sucesso": True, "mensagem": "Agendamento cancelado com sucesso."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao cancelar agendamento: {str(e)}"}), 500

@app.route('/api/valves/rename', methods=['POST'])
def rename_valve():
    """Renomeia a válvula (atribui um nome amigável)."""
    data = request.get_json(silent=True)
    if not data or 'valve_id' not in data or 'name' not in data:
        return jsonify({"sucesso": False, "mensagem": "Parâmetros 'valve_id' e 'name' são obrigatórios."}), 400
    valve_id = data['valve_id']
    name = data['name']
    try:
        conn = database.get_db_connection()
        cursor = conn.cursor()
        cursor.execute('UPDATE valves SET name = ? WHERE id = ?', (name, valve_id))
        conn.commit()
        conn.close()
        return jsonify({"sucesso": True, "mensagem": "Válvula renomeada com sucesso."}), 200
    except Exception as e:
        return jsonify({"sucesso": False, "mensagem": f"Erro ao renomear válvula: {str(e)}"}), 500

if __name__ == '__main__':
    # Roda em todas as interfaces na porta 5050 por padrão
    app.run(host='0.0.0.0', port=5050, debug=True)




