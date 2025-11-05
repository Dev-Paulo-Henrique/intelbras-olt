import tkinter as tk
from tkinter import messagebox, font
import socket
import socketserver
import threading
import os
import sys
from datetime import datetime
import subprocess
from PIL import Image, ImageTk
import re # Importa regex para parsing mais flexível

# --- Configurações e Constantes ---
VERSION = "1.1.0 (EzzPro Port - Enhanced)" # Versão atualizada
DEFAULT_PORT = 34
DPROMPT_USER = "ezzpro-olt>" # Prompt padrão
DPROMPT_ENABLE = "ezzpro-olt#" # Prompt modo enable (simulado)
ENDL = "\r\n"

def format_help_text(text_content):
    """Formata o texto do comando 'help' em colunas perfeitamente alinhadas."""
    lines = text_content.strip().split('\n')
    formatted_lines = []
    max_cmd_len = 0
    # Encontra o comando mais longo para alinhar
    for line in lines:
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            max_cmd_len = max(max_cmd_len, len(parts[0]))

    alignment_width = max(28, max_cmd_len + 4) # Ajusta a largura dinamicamente

    for line in lines:
        parts = line.split(maxsplit=1)
        if len(parts) == 2:
            command, description = parts[0], parts[1].strip()
            formatted_lines.append(f"{command:<{alignment_width}}{description}")
        else:
            formatted_lines.append(line)
    return ENDL.join(formatted_lines)

def normalize_line_endings(text_content):
    """Garante que todo o texto de múltiplas linhas seja enviado com as quebras de linha corretas para o Telnet."""
    if not text_content:
        return ""
    lines = text_content.splitlines()
    return ENDL.join(lines) + ENDL

class TelnetRequestHandler(socketserver.BaseRequestHandler):
    """Gerencia uma única conexão Telnet de um cliente."""
    def setup(self):
        self.server.connections.append(self)
        self.request.settimeout(300) # Timeout de 5 minutos
        self.received_data = ""
        self.logged_in = False # --- REALISMO: Começa deslogado ---
        self.mode = 'user' # Modos: 'user', 'enable' (simulado)
        self.username = ""
        self.password_prompt = False
        self.server.app.update_connection_count()
        print(f"Nova conexão de {self.client_address}")
        try:
            # --- REALISMO: Pede login ---
            login_banner = self.server.resources.get("login-prompt.txt", f"User Access Verification{ENDL}{ENDL}Username: ")
            self.send(normalize_line_endings(login_banner))
        except Exception as e:
            print(f"Erro ao enviar saudação inicial: {e}")

    def handle(self):
        while True:
            try:
                data = self.request.recv(1024)
                if not data: break

                # Tratamento básico de Telnet (ignorar alguns caracteres de controle)
                # Uma implementação real usaria negociação Telnet (IAC WILL/WONT etc.)
                try:
                    raw_text = data.decode('latin-1', 'ignore')
                    # Remove caracteres nulos e outros controles simples
                    cleaned_text = "".join(c for c in raw_text if ord(c) >= 32 or c in ('\r', '\n', '\x08', '\x7f'))
                except UnicodeDecodeError:
                    continue # Ignora dados malformados

                # Tratamento de backspace
                if '\x08' in cleaned_text or '\x7f' in cleaned_text:
                    if len(self.received_data) > 0:
                        self.received_data = self.received_data[:-1]
                        # Envia backspace, espaço, backspace para apagar no cliente
                        self.request.sendall(b'\x08 \x08')
                    continue

                # --- REALISMO: Echo ---
                # O echo deve ser tratado com negociação Telnet, mas simulamos aqui
                if not self.server.app.no_echo.get() and not self.password_prompt:
                    self.request.sendall(cleaned_text.encode('latin-1'))

                self.received_data += cleaned_text

                if '\r' in self.received_data or '\n' in self.received_data:
                    line_input = self.received_data.strip()
                    self.received_data = ""
                    # Envia nova linha para o cliente após Enter
                    if not self.password_prompt: # Não envia nova linha após senha
                         self.send(ENDL)

                    if not self.logged_in:
                        self.handle_login(line_input)
                    else:
                        self.process_command(line_input)

            except (socket.timeout, ConnectionResetError, BrokenPipeError):
                break
            except Exception as e:
                print(f"Erro na conexão com {self.client_address}: {e}")
                break

    def finish(self):
        print(f"Conexão com {self.client_address} fechada.")
        if self in self.server.connections:
            self.server.connections.remove(self)
        self.server.app.update_connection_count()

    def send(self, message):
        try:
            # Garante que a mensagem termine com a quebra de linha correta se não for vazia
            if message and not message.endswith(ENDL):
                 message += ENDL
            self.request.sendall(message.encode('latin-1'))
        except Exception as e:
            print(f"Erro ao enviar dados para {self.client_address}: {e}")

    def get_prompt(self):
        """Retorna o prompt correto baseado no modo."""
        if self.mode == 'enable':
            return DPROMPT_ENABLE
        else:
            return DPROMPT_USER

    def handle_login(self, line_input):
        """Processa as etapas de login."""
        if not self.username: # Esperando username
            self.username = line_input
            self.send("Password: ")
            self.password_prompt = True
        else: # Esperando password
            password = line_input
            self.password_prompt = False
            # --- REALISMO: Verificação simples (usuário/senha fixos) ---
            if self.username == "ezzpro" and password == "admin":
                self.logged_in = True
                print(f"Login bem-sucedido para {self.username} de {self.client_address}")
                login_banner = self.server.resources.get("login.txt")
                if login_banner:
                    self.send(normalize_line_endings(login_banner))
                self.send(self.get_prompt())
            else:
                print(f"Falha no login para {self.username} de {self.client_address}")
                self.send(f"Login incorrect{ENDL}")
                self.username = "" # Reseta para pedir username novamente
                login_banner = self.server.resources.get("login-prompt.txt", f"User Access Verification{ENDL}{ENDL}Username: ")
                self.send(normalize_line_endings(login_banner))


    def process_command(self, command_line):
        """Processa um comando recebido após o login."""
        print(f"Comando recebido de {self.client_address} ({self.username}): [{command_line}]")

        # Ignora linhas vazias
        if not command_line:
            self.send(self.get_prompt())
            return

        # Converte para maiúsculas para facilitar a comparação (opcional)
        # command_upper = command_line.upper()
        parts = command_line.split()
        cmd = parts[0].upper() # Comando principal em maiúsculas

        response = None
        prompt_needed = True

        try:
            # Comandos básicos de saída/ajuda
            if cmd in ["QUIT", "EXIT"]:
                self.send(f"Exiting... bye.")
                self.request.close()
                prompt_needed = False
                return # Sai do processamento

            elif cmd == "HELP":
                help_content = self.server.resources.get("help.txt")
                response = format_help_text(help_content) if help_content else "%% Command 'help' data not found"

            elif cmd == "DATE":
                response = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            # --- REALISMO: Comando ENABLE ---
            elif cmd == "ENABLE":
                if self.mode == 'enable':
                    response = "" # Já está em modo enable
                else:
                    # Simplesmente entra no modo enable (sem senha por enquanto)
                    self.mode = 'enable'
                    response = "" # Sem mensagem de confirmação explícita
                    print(f"{self.client_address} entrou no modo enable.")

            # --- REALISMO: Comandos que exigem modo ENABLE ---
            elif cmd in ["ONU", "BRIDGE", "OLT", "CPE-MGR", "PORT"] and self.mode != 'enable':
                 response = f"%% Please enable first"

            # --- REALISMO: Parsing básico para ONU SHOW GPON <n> ---
            elif cmd == "ONU" and len(parts) > 2 and parts[1].upper() == "SHOW" and parts[2].upper() == "GPON":
                if len(parts) == 4 and parts[3].isdigit():
                    slot = int(parts[3])
                    # Gera saída dinâmica baseada no estado
                    response = self._generate_onu_show_output(slot)
                elif len(parts) == 3: # ONU SHOW GPON (sem slot)
                     response = self.server.resources.get("onu-show.txt", "%% Data for ONU SHOW not found")
                else:
                    response = f"%% Incomplete or invalid command: {' '.join(parts)}"

            # --- REALISMO: Parsing e Estado para ONU SET ---
            # Exemplo: ONU SET GPON 3 ONU 128 ID 2 MEPROF INTELBRAS-110 SERIAL ZNTS43020000
            elif cmd == "ONU" and len(parts) > 1 and parts[1].upper() == "SET" and parts[2].upper() == "GPON":
                try:
                    # Tenta extrair os argumentos esperados
                    gpon_slot = int(parts[3])
                    onu_keyword = parts[4].upper()
                    onu_id = int(parts[5])
                    id_keyword = parts[6].upper()
                    # id_index = int(parts[7]) # 'ID X' não parece padrão, talvez seja o índice da descoberta? Ignorando por ora.
                    meprof_keyword = parts[7].upper()
                    profile_name = parts[8]
                    serial_keyword = parts[9].upper()
                    serial_number = parts[10]

                    if onu_keyword != "ONU" or id_keyword != "ID" or meprof_keyword != "MEPROF" or serial_keyword != "SERIAL":
                        raise ValueError("Invalid keyword sequence")

                    # --- Gerenciamento de Estado ---
                    onu_key = (gpon_slot, onu_id)
                    self.server.configured_onus[onu_key] = {
                        "serial": serial_number,
                        "profile": profile_name,
                        "status": "Enabled", # Estado simulado
                        "discovered_index": "?" # Poderia vir de um comando de descoberta
                    }
                    print(f"ONU ({gpon_slot},{onu_id}) configurada: SN={serial_number}, Profile={profile_name}")
                    response = f"Onu {onu_id} successfully enabled with serial number {serial_number}"

                except (IndexError, ValueError) as e:
                    print(f"Erro ao parsear ONU SET: {e} - Comando: '{command_line}'")
                    # Tenta casar com a atividade específica como fallback
                    if command_line.upper() == "ONU SET GPON 3 ONU 128 ID 2 MEPROF INTELBRAS-110":
                         # Simula sucesso apenas para este comando exato
                         onu_key = (3, 128)
                         self.server.configured_onus[onu_key] = { "serial": "ZNTS43020000", "profile": "INTELBRAS-110", "status": "Enabled", "discovered_index": "2"}
                         response = "Onu 128 successfully enabled with serial number ZNTS43020000"
                    else:
                         response = f"%% Invalid arguments or format for ONU SET: {e}"

            # --- Comandos baseados em arquivos (mantidos por simplicidade) ---
            elif ' '.join(parts).upper() in self.server.simple_responses:
                 key = ' '.join(parts).upper()
                 file_content = self.server.resources.get(self.server.simple_responses[key])
                 response = file_content if file_content else f"%% Data for command '{key}' not found"

            # Fallback para outros comandos simples (ex: DATE já tratado)
            elif cmd == "":
                response = "" # Só envia o prompt de volta

            # Se nenhum comando foi reconhecido
            else:
                response = f"%% Invalid command: '{command_line}'"

        except Exception as e:
            print(f"Erro ao processar comando '{command_line}': {e}")
            response = f"%% Internal error processing command."

        # Envia a resposta e o próximo prompt
        if response is not None:
             self.send(normalize_line_endings(response))

        if prompt_needed:
             self.send(self.get_prompt())

    def _generate_onu_show_output(self, slot):
        """Gera a saída para 'ONU SHOW GPON <slot>' baseado no estado."""
        output_lines = []
        header = f"ONU Information for GPON {slot}:{ENDL}"
        output_lines.append(header)
        output_lines.append("-" * len(header.strip()))

        found_onus = []
        for (onu_slot, onu_id), data in self.server.configured_onus.items():
            if onu_slot == slot:
                found_onus.append((onu_id, data))

        if not found_onus:
            output_lines.append("No configured ONUs found for this slot.")
        else:
            # Formato de exemplo (ajuste conforme necessário)
            output_lines.append(f"{'ONU ID':<8}{'Serial Number':<20}{'Profile':<20}{'Status':<10}")
            output_lines.append("-" * 60)
            # Ordena por ID da ONU
            found_onus.sort(key=lambda item: item[0])
            for onu_id, data in found_onus:
                 output_lines.append(f"{onu_id:<8}{data.get('serial', 'N/A'):<20}{data.get('profile', 'N/A'):<20}{data.get('status', 'Unknown'):<10}")

        output_lines.append("-" * len(header.strip()))
        return ENDL.join(output_lines)


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """Servidor TCP que usa threads para lidar com múltiplas conexões."""
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, app):
        super().__init__(server_address, RequestHandlerClass)
        self.app = app
        self.connections = []
        self.resources = {}
        # --- REALISMO: Dicionário para estado das ONUs configuradas ---
        # Chave: (slot, onu_id), Valor: { "serial": "...", "profile": "...", ... }
        self.configured_onus = {}
        self.load_resources()

        # Mapeamento simplificado de comandos para arquivos (mantido)
        self.simple_responses = {
             "BRIDGE SHOW": "bridge-show.txt", "OLT SHOW PORT": "olt-show-port.txt",
             "ONU INVENTORY": "onu-inventory.txt", "CPE-MGR SHOW": "cpe-mgr-show.txt",
             "PORT DESCRIPTION SHOW": "port-description-show.txt",
             "PORT SHOW GPON 1": "port-show-gpon-1.txt", # Exemplo, poderia ser dinâmico
             "CARD STATS": "card-stats.txt", "SHELFCTRL MONITOR": "shelfctrl-monitor.txt",
             "INTERFACE SHOW": "interface-show.txt"
         }

    def load_resources(self):
        """Carrega arquivos .txt da pasta 'resource'."""
        resource_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resource")
        if not os.path.isdir(resource_dir):
            messagebox.showwarning("Aviso", f"A pasta de recursos '{resource_dir}' não foi encontrada.")
            return
        print(f"Carregando recursos de: {resource_dir}")
        for filename in os.listdir(resource_dir):
            if filename.endswith(".txt"):
                try:
                    with open(os.path.join(resource_dir, filename), 'r', encoding='latin-1') as f:
                        self.resources[filename] = f.read()
                        print(f" - Recurso '{filename}' carregado.")
                except Exception as e:
                    print(f"Falha ao carregar o recurso {filename}: {e}")

    def send_to_all(self, message):
        """Envia uma mensagem broadcast para todos os clientes conectados."""
        print(f"Enviando para todos: {message.strip()}")
        full_message = ENDL + message + ENDL
        disconnected_clients = []
        for conn in self.connections:
            try:
                # Envia a mensagem antes do prompt
                conn.request.sendall(full_message.encode('latin-1'))
                # Envia o prompt correto depois da mensagem
                conn.send(conn.get_prompt())
            except Exception as e:
                print(f"Não foi possível enviar para {conn.client_address}: {e}")
                disconnected_clients.append(conn)

        # Limpa conexões que falharam ao enviar
        for client in disconnected_clients:
             if client in self.connections:
                 self.connections.remove(client)
        self.app.update_connection_count() # Atualiza contagem se alguém desconectou

class App(tk.Tk):
    """Classe principal da aplicação GUI com Tkinter."""
    def __init__(self):
        super().__init__()
        self.server = None
        self.server_thread = None
        self.no_echo = tk.BooleanVar(value=True) # Mantém opção de desabilitar echo
        # Remove as variáveis de atividade, a lógica agora é mais dinâmica
        # self.atividade1 = tk.BooleanVar(value=False)
        # self.atividade2 = tk.BooleanVar(value=False)
        # self.atividade3 = tk.BooleanVar(value=False)
        self.logo_image = None
        self.setup_ui()
        self.start_server()
        self.protocol("WM_DELETE_WINDOW", self.on_closing)

    def setup_ui(self):
        COLOR_PRIMARY = "#a964ff"
        COLOR_SECONDARY = "#000349"
        COLOR_LIGHT_BG = "#f1f1f1"

        self.title("Simulador OLT EzzPro")
        self.geometry("450x380") # Reduzido um pouco a altura
        self.resizable(False, False)
        self.configure(bg=COLOR_SECONDARY)

        try:
            icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
            if os.path.exists(icon_path): self.iconbitmap(icon_path)
            else: print("AVISO: Ficheiro 'icon.ico' não encontrado.")
        except Exception as e: print(f"Erro ao carregar o ícone: {e}")

        font_titulo = font.Font(family="Segoe UI", size=24, weight="bold")
        font_normal = font.Font(family="Segoe UI", size=9)
        font_server = font.Font(family="Segoe UI", size=9, weight="bold")

        try:
            logo_pil = Image.open("logo.png")
            w, h = logo_pil.size
            new_h = int(h * (250 / w))
            logo_pil = logo_pil.resize((250, new_h))
            self.logo_image = ImageTk.PhotoImage(logo_pil)
            logo_label = tk.Label(self, image=self.logo_image, bg=COLOR_SECONDARY)
            logo_label.place(x=100, y=10)
        except Exception as e:
            tk.Label(self, text="EzzPro", font=font_titulo, fg=COLOR_LIGHT_BG, bg=COLOR_SECONDARY).place(x=150, y=20)
            print(f"AVISO: Ficheiro 'logo.png' não encontrado ou erro ao carregar: {e}")

        tk.Label(self, text="Simulador de OLT", font=font_titulo, fg=COLOR_LIGHT_BG, bg=COLOR_SECONDARY).place(x=75, y=90)

        # --- Controles ---
        cb_no_echo = tk.Checkbutton(self, text="Não enviar ECHO (Telnet)", variable=self.no_echo, bg=COLOR_SECONDARY, fg=COLOR_LIGHT_BG, selectcolor=COLOR_SECONDARY, activebackground=COLOR_SECONDARY, activeforeground=COLOR_LIGHT_BG)
        cb_no_echo.place(x=20, y=150)

        self.lbl_server_status = tk.Label(self, text="Server Inactive", font=font_server, bg=COLOR_SECONDARY, fg=COLOR_PRIMARY)
        self.lbl_server_status.place(x=180, y=170)

        self.lbl_connections_text = tk.Label(self, text="Conexões:", font=font_normal, bg=COLOR_SECONDARY, fg=COLOR_LIGHT_BG)
        self.lbl_connections_text.place(x=340, y=150)
        self.lbl_connections = tk.Label(self, text="0", font=font_normal, bg=COLOR_SECONDARY, fg=COLOR_LIGHT_BG)
        self.lbl_connections.place(x=400, y=150)

        btn_style = {"bg": COLOR_PRIMARY, "fg": COLOR_LIGHT_BG, "relief": "flat", "font": font_normal, "activebackground": "#8a4ddb", "activeforeground": COLOR_LIGHT_BG}

        tk.Button(self, text="Abrir Terminal CLI", command=self.open_terminal, **btn_style).place(x=160, y=200, width=130, height=30)
        tk.Button(self, text="Reiniciar Servidor", command=self.restart_server, **btn_style).place(x=160, y=240, width=130, height=30)
        # Remove botões de atividade
        # tk.Button(self, text="Atividade 1", command=self.trigger_atividade1, **btn_style).place(x=30, y=300, width=120, height=30)
        # tk.Button(self, text="Atividade 2", command=self.trigger_atividade2, **btn_style).place(x=165, y=300, width=120, height=30)
        # tk.Button(self, text="Atividade 3", command=self.trigger_atividade3, **btn_style).place(x=300, y=300, width=120, height=30)

        # --- Rodapé ---
        tk.Label(self, text=f"Versão {VERSION.split(' ')[0]}", font=font_normal, bg=COLOR_SECONDARY, fg="#7f8c8d").place(x=10, y=350)
        tk.Label(self, text="EzzPro © 2025", font=font_normal, bg=COLOR_SECONDARY, fg="#7f8c8d").place(x=350, y=350)

    def start_server(self):
        """Inicia o servidor Telnet em uma thread separada."""
        try:
            print("Tentando iniciar o servidor...")
            self.server = ThreadedTCPServer(("0.0.0.0", DEFAULT_PORT), TelnetRequestHandler, self)
            self.server_thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.server_thread.start()
            self.lbl_server_status.config(text=f"Server Active\nPORT: {DEFAULT_PORT}")
            print(f"Servidor iniciado com sucesso em 0.0.0.0:{DEFAULT_PORT}")
            self.update_connection_count() # Zera a contagem inicial
        except OSError as e:
             if e.errno == 10048: # Address already in use
                 messagebox.showerror("Erro de Servidor", f"A porta {DEFAULT_PORT} já está em uso.\nVerifique se outro simulador está rodando.")
             else:
                  messagebox.showerror("Erro de Servidor", f"Não foi possível iniciar o servidor na porta {DEFAULT_PORT}.\n\n{e}")
             self.lbl_server_status.config(text="Server Failed")
             self.server = None # Garante que o servidor é None se falhar
        except Exception as e:
            messagebox.showerror("Erro de Servidor", f"Não foi possível iniciar o servidor na porta {DEFAULT_PORT}.\n\n{e}")
            self.lbl_server_status.config(text="Server Failed")
            self.server = None

    def shutdown_server(self, notify=True):
        """Desliga o servidor Telnet."""
        if self.server:
            print("Desligando o servidor...")
            if notify:
                 self.server.send_to_all("!!! Servidor sendo desligado pelo administrador !!!")
            self.server.shutdown() # Pára de aceitar novas conexões
            self.server.server_close() # Libera a porta
            # Espera a thread do servidor terminar (opcional, mas bom)
            if self.server_thread and self.server_thread.is_alive():
                self.server_thread.join(timeout=1.0)
            self.server = None
            self.server_thread = None
            self.lbl_server_status.config(text="Server Inactive")
            print("Servidor desligado.")
            self.update_connection_count()

    def restart_server(self):
        """Reinicia o servidor Telnet."""
        print("Reiniciando o servidor...")
        self.shutdown_server(notify=False) # Desliga sem notificar
        self.after(500, self.start_server) # Espera um pouco e religa

    def update_connection_count(self):
        """Atualiza o label que mostra o número de conexões ativas."""
        def update_label():
            count = len(self.server.connections) if self.server else 0
            self.lbl_connections.config(text=f"{count}")
        # 'after(0, ...)' agenda a execução para o próximo ciclo da GUI
        self.after(0, update_label)

    def on_closing(self):
        """Chamado quando o usuário tenta fechar a janela."""
        if messagebox.askokcancel("Sair", "Deseja realmente fechar o simulador?"):
            self.shutdown_server()
            self.destroy() # Fecha a janela da GUI

    def open_terminal(self):
        """Tenta abrir um cliente Telnet local conectado ao simulador."""
        putty_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "putty.exe")
        try:
            if sys.platform == "win32":
                if os.path.exists(putty_path):
                        subprocess.Popen([putty_path, "-telnet", "-P", str(DEFAULT_PORT), "127.0.0.1"])
                else:
                    # Tenta usar o cliente telnet built-in do Windows
                    # Nota: Pode precisar ser habilitado no 'Windows Features'
                    subprocess.Popen(f"start telnet 127.0.0.1 {DEFAULT_PORT}", shell=True)
            else: # Linux/macOS
                    subprocess.Popen(["xterm", "-e", f"telnet 127.0.0.1 {DEFAULT_PORT}"])
        except FileNotFoundError:
             messagebox.showerror("Erro", "Cliente Telnet não encontrado.\nVerifique se 'telnet' está instalado e no PATH,\nou coloque 'putty.exe' na pasta do simulador.")
        except Exception as e:
            messagebox.showerror("Erro", f"Não foi possível abrir o cliente Telnet.\n\n{e}")

    # Remove funções de atividade, pois a lógica agora está no handler
    # def trigger_atividade1(self): ...
    # def trigger_atividade2(self): ...
    # def trigger_atividade3(self): ...

if __name__ == "__main__":
    app = App()
    app.mainloop()