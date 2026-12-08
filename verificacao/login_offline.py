"""Testes offline do login (sem rede, sem credenciais reais).

Executar:  python -m unittest discover -s verificacao -p "login_offline.py" -v
"""
import io
import os
import sys
import unittest
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fixtures_login import (  # noqa: E402
    EXPIRADA_JSON, LEGADO_HTML, LOGIN_HTML, LOGIN_HTML_RELATIVO, LOGIN_URL,
    NENHUMA_ACAO_JSON,
)
from py_sieg_web.wrapper import SiegWebError, auth, hub  # noqa: E402


def resp(texto="", status=200, ctype="text/html", url="https://hub.sieg.com/", content=None):
    r = requests.Response()
    r.status_code = status
    r._content = content if content is not None else texto.encode()
    r.headers["content-type"] = ctype
    r.url = url
    return r


def json_resp(texto, status=200):
    return resp(texto, status, "application/json; charset=utf-8")


class FormularioTest(unittest.TestCase):
    def setUp(self):
        self.a = auth("user@example.com", "senha-ficticia")

    def test_extrai_action_e_hidden(self):
        with mock.patch.object(self.a._session, "get", return_value=resp(LOGIN_HTML, url=LOGIN_URL)) as g:
            action, hidden = self.a._obter_formulario_login()
        self.assertTrue(action.startswith("https://login.sieg.com/realms/sieg/login-actions/authenticate?session_code=ABC"))
        self.assertIn("execution=EXE", action)
        self.assertEqual(hidden, {"credentialId": ""})
        self.assertEqual(g.call_args.kwargs["timeout"], auth._TIMEOUT)

    def test_action_relativa_vira_absoluta(self):
        with mock.patch.object(self.a._session, "get", return_value=resp(LOGIN_HTML_RELATIVO, url=LOGIN_URL)):
            action, _ = self.a._obter_formulario_login()
        self.assertTrue(action.startswith("https://login.sieg.com/realms/sieg/login-actions/authenticate"))

    def test_pagina_legada_gera_erro_claro(self):
        with mock.patch.object(self.a._session, "get", return_value=resp(LEGADO_HTML)):
            with self.assertRaises(SiegWebError) as cm:
                self.a._obter_formulario_login()
        self.assertIn("Formulário de login", str(cm.exception))


class AutenticarTest(unittest.TestCase):
    def setUp(self):
        self.a = auth("user@example.com", "senha-ficticia")

    def test_login_ok(self):
        with mock.patch.object(self.a._session, "get", side_effect=[
            resp(LOGIN_HTML, url=LOGIN_URL),          # formulário
            json_resp(NENHUMA_ACAO_JSON),  # sonda da sessão (autenticado)
        ]), mock.patch.object(self.a._session, "post", return_value=resp("<html>ok</html>")) as p:
            self.a._autenticar()
        self.assertIsNotNone(self.a._auth_cookie)
        enviado = p.call_args.kwargs["data"]
        self.assertEqual(enviado["username"], "user@example.com")
        self.assertIn("credentialId", enviado)
        self.assertNotIn("txtEmail", enviado)
        self.assertEqual(p.call_args.kwargs["timeout"], auth._TIMEOUT)
        self.assertTrue(p.call_args.kwargs["allow_redirects"])

    def test_credencial_invalida(self):
        with mock.patch.object(self.a._session, "get", return_value=resp(LOGIN_HTML, url=LOGIN_URL)), \
                mock.patch.object(self.a._session, "post", return_value=resp(LOGIN_HTML)):
            with self.assertRaises(SiegWebError) as cm:
                self.a._autenticar()
        self.assertIn("inválidos", str(cm.exception))
        self.assertIsNone(self.a._auth_cookie)

    def test_sessao_nao_estabelecida(self):
        with mock.patch.object(self.a._session, "get", side_effect=[
            resp(LOGIN_HTML, url=LOGIN_URL), json_resp(EXPIRADA_JSON),
        ]), mock.patch.object(self.a._session, "post", return_value=resp("<html>ok</html>")):
            with self.assertRaises(SiegWebError) as cm:
                self.a._autenticar()
        self.assertIn("sessão", str(cm.exception))


class SondaSessaoTest(unittest.TestCase):
    def setUp(self):
        self.a = auth("user@example.com", "senha-ficticia")

    def test_sem_action_e_timeout_proprio(self):
        with mock.patch.object(self.a._session, "get", return_value=json_resp(NENHUMA_ACAO_JSON)) as g:
            self.assertTrue(self.a._sessao_valida())
        self.assertNotIn("params", g.call_args.kwargs)
        self.assertEqual(g.call_args.kwargs["timeout"], auth._PROBE_TIMEOUT)
        self.assertLess(auth._PROBE_TIMEOUT, auth._TIMEOUT)

    def test_probe_timeout_configuravel(self):
        self.a._PROBE_TIMEOUT = 3
        with mock.patch.object(self.a._session, "get", return_value=json_resp(NENHUMA_ACAO_JSON)) as g:
            self.a._sessao_valida()
        self.assertEqual(g.call_args.kwargs["timeout"], 3)

    def test_sessao_expirada_e_falsa(self):
        with mock.patch.object(self.a._session, "get", return_value=json_resp(EXPIRADA_JSON)):
            self.assertFalse(self.a._sessao_valida())

    def test_form_keycloak_e_falso(self):
        with mock.patch.object(self.a._session, "get", return_value=resp(LOGIN_HTML, url=LOGIN_URL)):
            self.assertFalse(self.a._sessao_valida())

    def test_erro_500_e_falso(self):
        with mock.patch.object(self.a._session, "get", return_value=resp("erro", status=500)):
            self.assertFalse(self.a._sessao_valida())

    def test_timeout_e_inconclusivo_com_warning(self):
        with mock.patch.object(self.a._session, "get", side_effect=requests.ReadTimeout()):
            with self.assertLogs("py_sieg_web.wrapper", level="WARNING") as logs:
                self.assertTrue(self.a._sessao_valida())
        self.assertIn("inconclusiva", logs.output[0])

    def test_erro_de_rede_e_inconclusivo(self):
        with mock.patch.object(self.a._session, "get", side_effect=requests.ConnectionError()):
            with self.assertLogs("py_sieg_web.wrapper", level="WARNING"):
                self.assertTrue(self.a._sessao_valida())

    def test_login_segue_quando_sonda_estoura_timeout(self):
        with mock.patch.object(self.a._session, "get", side_effect=[
            resp(LOGIN_HTML, url=LOGIN_URL), requests.ReadTimeout(),
        ]), mock.patch.object(self.a._session, "post", return_value=resp("<html>ok</html>")):
            with self.assertLogs("py_sieg_web.wrapper", level="WARNING"):
                self.a._autenticar()
        self.assertIsNotNone(self.a._auth_cookie)


class RequestTest(unittest.TestCase):
    def setUp(self):
        self.a = auth("user@example.com", "senha-ficticia")
        self.a._auth_cookie = "ok"

    def test_sessao_expirada_refaz_login_e_repete(self):
        with mock.patch.object(self.a._session, "request", side_effect=[
            json_resp(EXPIRADA_JSON), resp(ctype="application/octet-stream", content=b"xlsx"),
        ]) as rq, mock.patch.object(auth, "_autenticar", autospec=True) as aut:
            r = self.a.request("GET", "https://hub.sieg.com/Handler/HubInfo.ashx", params={"a": 1})
        self.assertEqual(rq.call_count, 2)
        aut.assert_called_once()
        self.assertEqual(r.content, b"xlsx")
        self.assertEqual(rq.call_args.kwargs["timeout"], auth._TIMEOUT)

    def test_expirada_duas_vezes_levanta_erro(self):
        with mock.patch.object(self.a._session, "request", return_value=json_resp(EXPIRADA_JSON)), \
                mock.patch.object(auth, "_autenticar", autospec=True) as aut:
            with self.assertRaises(SiegWebError):
                self.a.request("GET", "https://hub.sieg.com/x")
        aut.assert_called_once()

    def test_resposta_normal_nao_reloga(self):
        with mock.patch.object(self.a._session, "request", return_value=resp(ctype="application/octet-stream", content=b"ok")), \
                mock.patch.object(auth, "_autenticar", autospec=True) as aut:
            self.a.request("GET", "https://hub.sieg.com/x")
        aut.assert_not_called()

    def test_timeout_configuravel(self):
        self.a._TIMEOUT = 7
        with mock.patch.object(self.a._session, "request", return_value=resp(content=b"ok")) as rq:
            self.a.request("GET", "https://hub.sieg.com/x")
        self.assertEqual(rq.call_args.kwargs["timeout"], 7)

    def test_erro_de_rede_vira_siegwebererror(self):
        with mock.patch.object(self.a._session, "request", side_effect=requests.ConnectTimeout()):
            with self.assertRaises(SiegWebError):
                self.a.request("GET", "https://hub.sieg.com/x")


class ApiPublicaTest(unittest.TestCase):
    def test_hub_continua_herdando_auth(self):
        h = hub("a@b.com", "x")
        self.assertIsInstance(h, auth)
        self.assertTrue(callable(h.exportar_xmls))


if __name__ == "__main__":
    unittest.main()
