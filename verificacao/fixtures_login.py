"""HTML de exemplo do formulário de login atual do Sieg (Keycloak), sem tokens reais."""

LOGIN_URL = (
    "https://login.sieg.com/realms/sieg/protocol/openid-connect/auth"
    "?response_type=code&client_id=sieg"
)

LOGIN_HTML = """<!DOCTYPE html><html><head><title>Acessar o SIEG</title></head><body>
<form id="kc-form-login" class="sieg-form" method="post"
  action="https://login.sieg.com/realms/sieg/login-actions/authenticate?session_code=ABC&amp;execution=EXE&amp;client_id=sieg&amp;tab_id=TAB">
  <input id="username" name="username" type="email" value="" />
  <input id="password" name="password" type="password" />
  <input id="rememberMe" name="rememberMe" type="checkbox" />
  <input type="hidden" id="id-hidden-input" name="credentialId" />
  <button type="submit" id="kc-login" name="login">Entrar</button>
</form></body></html>"""

LOGIN_HTML_RELATIVO = LOGIN_HTML.replace(
    "https://login.sieg.com/realms/sieg/login-actions/authenticate",
    "/realms/sieg/login-actions/authenticate",
)

LEGADO_HTML = (
    '<form><input name="__VIEWSTATE" value="x"/><input name="txtEmail"/></form>'
)

EXPIRADA_JSON = '{"Success":false,"Message":"Sessão expirada. Faça login novamente."}'

NENHUMA_ACAO_JSON = '{"Success":false,"Message":"Nenhuma ação válida foi definida."}'
