import time
import random
import requests
from datetime import datetime

# Configurações do Servidor API
BASE_URL = "http://127.0.0.1:5050"  # Altere para o IP do servidor se necessário

# Definições dos novos dispositivos simulados
SENSOR_ID = "sensor_frutiferas"
SENSOR_NAME = "Pomar de Frutíferas"

VALVE_ID = "valvula_pomar"
VALVE_NAME = "Válvula Setor Pomar"

def inicializar_dispositivos():
    """Registra os novos nomes amigáveis na API aproveitando as rotas existentes."""
    print("[SIMULADOR] Inicializando e registrando novos dispositivos...")
    
    # Registra/Renomeia o sensor enviando uma leitura inicial para criá-lo no DB
    requests.post(f"{BASE_URL}/api/readings", json={"device_id": SENSOR_ID, "moisture": 60.0})
    requests.post(f"{BASE_URL}/api/sensors/rename", json={"device_id": SENSOR_ID, "name": SENSOR_NAME})
    
    # Registra/Renomeia a válvula fazendo o primeiro poll para criá-la no DB
    requests.get(f"{BASE_URL}/api/valves/poll", params={"valve_id": VALVE_ID})
    requests.post(f"{BASE_URL}/api/valves/rename", json={"valve_id": VALVE_ID, "name": VALVE_NAME})
    
    # Vincula o novo sensor à nova válvula
    requests.post(f"{BASE_URL}/api/valves/link", json={"valve_id": VALVE_ID, "sensors": [SENSOR_ID]})
    print("[SIMULADOR] Dispositivos configurados e vinculados com sucesso!\n")

def rodar_simulacao():
    # Estado inicial do ambiente simulado
    umidade_atual = 65.0  # Porcentagem inicial de umidade do solo
    valvula_aberta = False
    
    loop_contador = 0

    while True:
        loop_contador += 1
        print(f"--- Ciclo de Atualização {datetime.now().strftime('%H:%M:%S')} ---")
        
        # 1. SIMULAÇÃO DA DINÂMICA DA UMIDADE DO SOLO
        if valvula_aberta:
            # Se a válvula está aberta, a umidade sobe devido à irrigação
            umidade_atual += random.uniform(4.0, 8.0)
            if umidade_atual > 85.0:
                umidade_atual = 85.0  # Limite de saturação do solo na simulação
            print(f"[AMBIENTE] Irrigação Ativa: Solo umedecendo... (Status: {umidade_atual:.1f}%)")
        else:
            # Se fechada, o solo seca naturalmente com o tempo
            umidade_atual -= random.uniform(0.5, 1.5)
            if umidade_atual < 15.0:
                umidade_atual = 15.0  # Limite mínimo de secura
            print(f"[AMBIENTE] Solo secando... (Status: {umidade_atual:.1f}%)")

        # 2. ESP32 SENSOR: Envia leitura a cada ciclo
        payload_sensor = {
            "device_id": SENSOR_ID,
            "moisture": round(umidade_atual, 1)
        }
        try:
            res_sensor = requests.post(f"{BASE_URL}/api/readings", json=payload_sensor)
            if res_sensor.status_code == 201:
                print(f"[ESP32-SENSOR] Telemetria enviada com sucesso: {payload_sensor['moisture']}%")
            else:
                print(f"[ESP32-SENSOR] Falha ao enviar telemetria: {res_sensor.text}")
        except Exception as e:
            print(f"[ESP32-SENSOR] Erro de conexão com a API: {e}")

        # 3. ESP32 VÁLVULA: Consulta se deve alterar o estado (Long polling / Schedule)
        try:
            res_poll = requests.get(f"{BASE_URL}/api/valves/poll", params={"valve_id": VALVE_ID})
            if res_poll.status_code == 200:
                dados_api = res_poll.get_json() if hasattr(res_poll, 'get_json') else res_poll.json()
                
                # Estado ordenado pelo servidor (Manual ou por Schedule disparado)
                estado_ordenado = bool(dados_api.get("state", 0))
                trigger_agendado = dados_api.get("schedule_trigger")

                if trigger_agendado:
                    print(f"[ESP32-VÁLVULA] Agendamento ID {trigger_agendado['id']} disparado! Duração: {trigger_agendado['duration']}s")

                # Verifica se houve mudança física no atuador
                if estado_ordenado != valvula_aberta:
                    valvula_aberta = estado_ordenado
                    estado_str = "ABERTA" if valvula_aberta else "FECHADA"
                    print(f"[ESP32-VÁLVULA] Alterando estado físico da solenoide para: {estado_str}!")
                    
                    # Reporta de volta confirmando a transição de estado físico
                    payload_status = {"valve_id": VALVE_ID, "state": int(valvula_aberta)}
                    requests.post(f"{BASE_URL}/api/valves/status", json=payload_status)
                
                print(f"[ESP32-VÁLVULA] Verificação OK. Válvula operando em modo: {'ABERTO' if valvula_aberta else 'FECHADO'}")
            else:
                print(f"[ESP32-VÁLVULA] Falha no polling: {res_poll.text}")
        except Exception as e:
            print(f"[ESP32-VÁLVULA] Erro de conexão no polling: {e}")

        print("-" * 40 + "\n")
        
        # Intervalo entre as transmissões do hardware simulado (ex: 5 segundos)
        time.sleep(5)

if __name__ == "__main__":
    # Executa a rotina
    try:
        inicializar_dispositivos()
        rodar_simulacao()
    except KeyboardInterrupt:
        print("\n[SIMULADOR] Encerrado pelo usuário.")