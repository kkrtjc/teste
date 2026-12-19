"""
Script Interativo e Seguro para Cadastro de Credenciais Binance Futures Testnet — ETAPA 12.2.
Requisitos:
- Não aceita credenciais em argumentos de linha de comando (evita histórico no shell e ps).
- Utiliza getpass para ocultar a Secret Key durante a digitação.
- Não exibe a Secret Key na tela nem em logs.
- Grava exclusivamente no cofre seguro Windows DPAPI sob o escopo 'testnet'.
- Valida formato básico antes de gravar.
- Exibe apenas a chave mascarada para conferência.
- Não inicia operações nem o robô após o cadastro.
"""
import sys
import getpass
from credentials_vault import SecureCredentialsVault

def setup_credentials():
    print("=" * 80)
    print("CRYPTOTRADE EVO — CADASTRO SEGURO DE CREDENCIAIS TESTNET (WINDOWS DPAPI)")
    print("=" * 80)
    print("Este assistente cadastra API Key e Secret Key exclusivamente para a")
    print("BINANCE FUTURES USDT-M TESTNET dentro do cofre DPAPI do Windows.")
    print("Nenhuma credencial será salva em texto puro ou exibida em logs.\n")

    try:
        api_key = input("Digite ou cole a API Key da Testnet: ").strip()
        if not api_key:
            print("[ERRO] API Key não pode ser vazia.")
            sys.exit(1)

        # Utiliza getpass para ocultar a entrada do Secret
        api_secret = getpass.getpass("Digite ou cole a Secret Key da Testnet (oculta): ").strip()
        if not api_secret:
            print("[ERRO] Secret Key não pode ser vazia.")
            sys.exit(1)

        # Validação básica de tamanho (evita erros comuns de cópia incompleta)
        if len(api_key) < 16 or len(api_secret) < 16:
            print("[ERRO] Formato de credenciais inválido (tamanho insuficiente).")
            sys.exit(1)

        # Salva no cofre DPAPI estritamente para o ambiente testnet
        success = SecureCredentialsVault.save_credentials("testnet", api_key, api_secret)
        if success:
            status = SecureCredentialsVault.get_status_summary()
            masked = status.get("testnet", {}).get("masked_key", "***")
            print("\n✔ CREDENCIAIS DA TESTNET SALVAS COM SUCESSO NO COFRE WINDOWS DPAPI!")
            print(f"✔ Chave configurada: {masked}")
            print("✔ O Secret permanece protegido pelo kernel do sistema operacional.")
            print("✔ Nenhuma ordem foi enviada. O robô permanece parado.")
        else:
            print("\n[ERRO] Falha ao proteger as credenciais via Windows DPAPI.")
            sys.exit(1)

    except KeyboardInterrupt:
        print("\n\nOperação cancelada pelo usuário.")
        sys.exit(1)
    except Exception as e:
        print(f"\n[ERRO] Ocorreu uma falha no cadastro: {type(e).__name__}")
        sys.exit(1)

if __name__ == "__main__":
    setup_credentials()
