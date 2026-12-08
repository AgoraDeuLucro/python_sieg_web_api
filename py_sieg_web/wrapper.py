import io
import logging
import sys
from datetime import date, datetime
from urllib.parse import urljoin

import openpyxl
import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


class SiegWebError(Exception):
    """Erro do wrapper Sieg Web."""


def _raise_sieg_error(message: str) -> None:
    sys.tracebacklimit = 0
    raise SiegWebError(message)


class auth:
    """Autenticação na plataforma web do Sieg (login OIDC/Keycloak em login.sieg.com)."""

    _HUB_LOGIN_URL = "https://hub.sieg.com/"
    _HUB_PROBE_URL = "https://hub.sieg.com/Handler/HubInfo.ashx"
    _LOGIN_FORM_ID = "kc-form-login"
    _SESSAO_EXPIRADA = "Sessão expirada"
    _DEFAULT_HEADERS = {
        "accept-language": "pt-BR,pt;q=0.7",
    }
    # Timeout (segundos) aplicado a todas as requisições. Pode ser alterado na
    # classe (auth._TIMEOUT = 60) ou na instância (obj._TIMEOUT = 60).
    _TIMEOUT = 40
    # Timeout (segundos) só da sonda de sessão (HubInfo.ashx sem action), que
    # responde em milissegundos; configurável como o _TIMEOUT.
    _PROBE_TIMEOUT = 15

    # Obsoletos: o login antigo (ASP.NET WebForms em auth.sieg.com + cookie
    # COFRE.AUTH) foi substituído pelo Keycloak. Mantidos só por compatibilidade
    # com quem referenciava os nomes; não são mais usados pela lib.
    _AUTH_URL = "https://auth.sieg.com/"
    _COOKIE_NAME = "COFRE.AUTH"

    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self._session = requests.Session()
        self._auth_cookie: str | None = None

    def _obter_formulario_login(self) -> tuple[str, dict]:
        """GET hub.sieg.com/ (segue os redirects até o Keycloak) e extrai o
        formulário de login: URL de ação e campos hidden. Buscar a cada login,
        pois a action traz session_code/tab_id de curta duração."""
        try:
            response = self._session.get(
                self._HUB_LOGIN_URL,
                headers=self._DEFAULT_HEADERS,
                timeout=self._TIMEOUT,
            )
            response.raise_for_status()
        except requests.RequestException:
            _raise_sieg_error("Não foi possível acessar a página de login do Sieg.")

        soup = BeautifulSoup(response.text, "html.parser")
        form = soup.find("form", {"id": self._LOGIN_FORM_ID})
        if form is None or not form.get("action"):
            _raise_sieg_error(
                "Formulário de login do Sieg não encontrado; a página de login pode ter mudado."
            )

        action = urljoin(response.url, form["action"])
        hidden = {
            campo["name"]: campo.get("value", "")
            for campo in form.find_all("input", {"type": "hidden"})
            if campo.get("name")
        }
        return action, hidden

    @classmethod
    def _sessao_expirada(cls, response) -> bool:
        """O Sieg responde HTTP 200 + JSON {"Success": false, "Message": "Sessão expirada..."}."""
        if "json" not in response.headers.get("content-type", "").lower():
            return False
        try:
            corpo = response.json()
        except ValueError:
            return False
        if not isinstance(corpo, dict):
            return False
        mensagem = str(corpo.get("Message") or "")
        return corpo.get("Success") is False and cls._SESSAO_EXPIRADA in mensagem

    def _sessao_valida(self) -> bool:
        """Consulta o HubInfo.ashx sem action para confirmar a sessão.

        - "Sessão expirada" (anônimo) ou formulário do Keycloak: False.
        - Resposta de negócio < 500 (ex.: autenticado responde
          {"Success": false, "Message": "Nenhuma ação válida foi definida."}): True.
        - Timeout/erro de rede: inconclusivo; não derruba o login (retorna True)
          e o request() detecta "Sessão expirada" depois, refazendo o login.
        """
        try:
            response = self._session.get(
                self._HUB_PROBE_URL,
                headers=self._DEFAULT_HEADERS,
                timeout=self._PROBE_TIMEOUT,
            )
        except requests.RequestException as erro:
            logger.warning(
                "Sonda de sessão do Sieg Hub inconclusiva (%s); seguindo com o login.",
                type(erro).__name__,
            )
            return True
        if response.status_code in (401, 403) or self._sessao_expirada(response):
            return False
        # Sem sessão o fluxo cairia de volta no formulário de login do Keycloak.
        if self._LOGIN_FORM_ID in response.text and "html" in response.headers.get("content-type", ""):
            return False
        return response.status_code < 500

    def _autenticar(self) -> None:
        """Obtém o formulário do Keycloak e faz o login (POST username/password)."""
        self._session.cookies.clear()
        action, hidden = self._obter_formulario_login()
        data = {**hidden, "username": self.email, "password": self.password}

        try:
            response = self._session.post(
                action,
                data=data,
                headers=self._DEFAULT_HEADERS,
                timeout=self._TIMEOUT,
                allow_redirects=True,
            )
        except requests.RequestException:
            _raise_sieg_error("Falha na autenticação: erro de rede ao enviar o login ao Sieg.")

        # Credencial inválida: o Keycloak devolve o mesmo formulário de login.
        if self._LOGIN_FORM_ID in response.text:
            _raise_sieg_error("Falha na autenticação. Email ou senha inválidos.")

        if not self._sessao_valida():
            _raise_sieg_error("Login enviado, mas a sessão do Sieg Hub não foi estabelecida.")

        self._auth_cookie = "ok"

    def _garantir_autenticado(self) -> None:
        """Autentica apenas quando ainda não houver sessão válida."""
        if self._auth_cookie is None:
            self._autenticar()

    def request(self, method: str, url: str, params=None, **kwargs):
        """Executa requisição autenticada; se a sessão cair, refaz o login (1x) e repete."""
        self._garantir_autenticado()

        headers = {**self._DEFAULT_HEADERS, **kwargs.pop("headers", {})}
        kwargs.setdefault("timeout", self._TIMEOUT)

        for tentativa in range(2):
            try:
                response = self._session.request(
                    method,
                    url,
                    params=params,
                    headers=headers,
                    **kwargs,
                )
            except requests.RequestException:
                _raise_sieg_error("Erro de rede na requisição ao Sieg Web.")

            if response.ok and not self._sessao_expirada(response):
                return response

            if tentativa == 0:
                self._auth_cookie = None
                self._autenticar()
                continue

        _raise_sieg_error("Erro na requisição ao Sieg Web.")


class hub(auth):
    """Operações do Hub Sieg Web."""

    _BASE_URL = "https://hub.sieg.com/Handler/HubInfo.ashx"

    @staticmethod
    def _fmt_date(value: str | date | datetime) -> str:
        """Converte data para o formato DD/MM/YYYY esperado pelo Sieg."""
        if isinstance(value, datetime):
            return value.strftime("%d/%m/%Y")
        if isinstance(value, date):
            return value.strftime("%d/%m/%Y")
        return str(value)

    @staticmethod
    def _serializar_valor(valor):
        """Converte valores do Excel para tipos JSON-serializáveis."""
        if isinstance(valor, datetime):
            if (
                valor.hour == 0
                and valor.minute == 0
                and valor.second == 0
                and valor.microsecond == 0
            ):
                return valor.strftime("%Y-%m-%d")
            return valor.strftime("%Y-%m-%d %H:%M:%S")
        if isinstance(valor, date):
            return valor.strftime("%Y-%m-%d")
        return valor

    @staticmethod
    def _xlsx_para_json(content: bytes) -> list[dict]:
        """Lê bytes de um arquivo .xlsx e retorna lista de dicts."""
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        worksheet = workbook.active
        rows = list(worksheet.iter_rows(values_only=True))
        workbook.close()

        if not rows:
            return []

        headers = [
            str(header) if header is not None else f"col_{index}"
            for index, header in enumerate(rows[0])
        ]

        return [
            {header: hub._serializar_valor(valor) for header, valor in zip(headers, row)}
            for row in rows[1:]
        ]

    def exportar_xmls(
        self,
        dashboard_id: str,
        cnpj: str,
        date_start: str | date | datetime,
        date_end: str | date | datetime,
        cnpj_emit: str = "",
        cnpj_dest: str = "",
        cnpj_rem: str = "",
        cnpj_tom: str = "",
        xml_type: int = 99,
        number_xml: int = 0,
    ) -> list[dict]:
        """
        Exporta XMLs do Hub Sieg e retorna o relatório Excel como JSON.

        Args:
            dashboard_id: ID do dashboard (ex.: "15490-32946452000157").
            cnpj: CNPJ do certificado (ex.: "32946452000157").
            date_start: Data inicial de emissão (DD/MM/YYYY ou date/datetime).
            date_end: Data final de emissão (DD/MM/YYYY ou date/datetime).
            cnpj_emit: Filtro opcional de CNPJ emitente.
            cnpj_dest: Filtro opcional de CNPJ destinatário.
            cnpj_rem: Filtro opcional de CNPJ remetente.
            cnpj_tom: Filtro opcional de CNPJ tomador.
            xml_type: Tipo de XML (padrão: 99).
            number_xml: Número do XML (padrão: 0).

        Returns:
            list[dict]: Linhas da planilha como dicionários.
        """
        params = {
            "action": "exportXmlDownloadExcel",
            "dashboardId": dashboard_id,
            "dateStartEmissionStr": self._fmt_date(date_start),
            "dateEndEmissionStr": self._fmt_date(date_end),
            "xmlKey": "",
            "xmlType": xml_type,
            "typeDownload": "",
            "cnpjEmit": cnpj_emit,
            "cnpjDest": cnpj_dest,
            "cnpjRem": cnpj_rem,
            "cnpjTom": cnpj_tom,
            "numberXml": number_xml,
            "dateDownloadInitStr": "",
            "dateDownloadFimStr": "",
            "certificateId": dashboard_id,
            "cnpjCertificate": cnpj,
        }

        response = self.request("GET", self._BASE_URL, params=params)
        return self._xlsx_para_json(response.content)
