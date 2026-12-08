"""Teste manual de login real. Lê as credenciais de variáveis de ambiente.

    SIEG_EMAIL=... SIEG_PASSWORD=... python verificacao/login_real.py

Nunca coloque credenciais no código nem imprima a senha.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from py_sieg_web.wrapper import SiegWebError, hub  # noqa: E402


def main() -> int:
    email = os.environ.get("SIEG_EMAIL")
    senha = os.environ.get("SIEG_PASSWORD")
    if not email or not senha:
        print("Defina SIEG_EMAIL e SIEG_PASSWORD no ambiente.")
        return 2
    cliente = hub(email, senha)
    try:
        cliente._autenticar()
    except SiegWebError as erro:
        print(f"FALHA no login: {erro}")
        return 1
    print("Login OK; sessão do Hub validada.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
